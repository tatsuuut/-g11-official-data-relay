"""Bounded warm orchestration against real authenticated compact receipts.

The existing compact fixture verifies the retained parent, source/models,
encrypted complete checkpoint and synthetic Site readback. Native collection
is tested separately; these tests stop at the subprocess boundary and exercise
the actual cross-process budget reader in a fresh Python interpreter.
"""
from copy import deepcopy
import ast
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import types
import unittest
import uuid
from unittest.mock import patch
from urllib.parse import urlparse

import encrypt_runtime_state_v1 as checkpoint
import rescue_live_warm_v1 as warm
import test_rescue_compact_checkpoint_v1 as fixture
from extract_runtime_state_v1 import extract_complete_state
from test_missing_morning_parent_fixture import OFFICIAL_PATH, OFFICIAL_SHA256


def native_ledger(path):
    """Compile the exact retained ledger and its complete local dependency closure."""
    raw=Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=OFFICIAL_SHA256:
        raise ValueError("TEST_REQUIRES_RETAINED_D82_OFFICIAL_BYTES")
    tree=ast.parse(raw,filename=str(path));definitions={}
    for node in tree.body:
        if isinstance(node,(ast.FunctionDef,ast.ClassDef)):definitions[node.name]=node
        elif isinstance(node,ast.Assign):
            for name in node.targets:
                if isinstance(name,ast.Name):definitions[name.id]=node
    required={"DailyRequestLedger","RECEIPT_SCHEMA"};pending=list(required)
    while pending:
        for node in ast.walk(definitions[pending.pop()]):
            if (isinstance(node,ast.Name) and isinstance(node.ctx,ast.Load)
                    and node.id in definitions and node.id not in required):
                required.add(node.id);pending.append(node.id)
    selected={id(definitions[name]) for name in required}
    body=[ast.ImportFrom(module="__future__",names=[ast.alias(name="annotations")],level=0)]
    body.extend(node for node in tree.body if id(node) in selected)
    module=types.ModuleType("_exact_warm_failure_ledger")
    module.__dict__.update(Path=Path,date=date,datetime=datetime,timedelta=timedelta,timezone=timezone,
        contextmanager=contextmanager,parsedate_to_datetime=parsedate_to_datetime,hashlib=hashlib,
        json=json,math=math,os=os,re=re,stat=stat,uuid=uuid,urlparse=urlparse)
    exec(compile(ast.fix_missing_locations(ast.Module(body=body,type_ignores=[])),str(path),"exec"),module.__dict__)
    return module


@unittest.skipUnless(fixture.NATIVE, "exact external retained modules are required")
class AuthenticatedWarmTests(unittest.TestCase):
    def setUp(self):
        self.base=fixture.NativeCompactTests(methodName="runTest")
        self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.state,self.out,self.source=self.base.state,self.base.out,self.base.source
        self.base._native_result(fixture.KEYS[0],remaining=6)
        self.base._roundtrip("pre")
        self.base._publish(fixture.KEYS[0]);self.base._roundtrip("post")
        self.cert=self.base.fixture.cert
        self.args=dict(state=self.state,out=self.out)
        self.first_audit=(self.state/"rescue/predeadline-audit.json").read_bytes()
        self.first_result=(self.out/"result.json").read_bytes()
        self.first=warm.read(self.state/"rescue/predeadline-audit.json")
        self.enterContext(patch.dict(os.environ,{"G11_RESCUE_CAPTURE_STAGE":"critical",
            "G11_WARM_CAPTURE_REMAINING":"","G11_WARM_FIRST_PUBLIC_READBACK":""}))

    def select(self):
        value=warm.select(fixture.DAY,**self.args)
        self.assertEqual({"enabled":True,"remaining":6},value)
        return warm.read(self.out/warm.CONTEXT)

    def env(self):
        return {"G11_RESCUE_CAPTURE_STAGE":"warm","G11_WARM_CAPTURE_REMAINING":"6",
                "G11_WARM_FIRST_PUBLIC_READBACK":fixture.RUN,"GITHUB_RUN_ID":fixture.RUN}

    def budget(self):
        return warm.request_budget(self.state,fixture.DAY,fixture.RUN,self.cert,self.out)

    def complete_child(self, command, *, cwd, env, check, timeout):
        self.assertEqual(cwd,self.source.resolve())
        self.assertTrue(check);self.assertEqual(240,timeout)
        self.assertEqual("",env["G11_PRIVATE_REPO_TOKEN"])
        self.assertNotIn("synthetic-checkpoint-test-secret",command)
        self.assertEqual("warm",env["G11_RESCUE_CAPTURE_STAGE"])
        self.assertEqual("6",env["G11_WARM_CAPTURE_REMAINING"])
        self.assertEqual(fixture.RUN,env["G11_WARM_FIRST_PUBLIC_READBACK"])
        self.assertEqual("true",env["G11_URGENT_WARM_HANDOFF"])
        self.assertTrue(command[1].endswith("daily_predeadline_authority_recovery_v1.py"))
        self.assertEqual("predeadline",command[2])
        self.assertEqual(str(self.state.resolve()),command[command.index("--state-root")+1])
        self.assertEqual(fixture.RUN,command[command.index("--public-run-id")+1])
        with patch.dict(os.environ,env):self.assertEqual(6,self.budget())
        claim=warm.read(self.out/"rescue-warm-started.json")
        self.assertEqual(warm.read(self.out/warm.CONTEXT)["context_sha256"],claim["context_sha256"])
        result=deepcopy(self.first)
        result.update(CAPTURE_STAGE="warm",CAPTURE_BUDGET=6,
                      STARTED_AT_JST=self.base.fixture.now.isoformat())
        result["ACQUISITION"]={"ACQUIRED":["beforeinfo-"+fixture.KEYS[1],"odds3t-"+fixture.KEYS[1]],
                               "MISSED":[],"REJECTED":[],"TASK_DEFERRED":[],"RETRYABLE_FAILURES":[],
                               "UNAVAILABLE":[],"SKIPPED":[],"DEFERRED":None}
        checkpoint.atomic_json(self.state/"rescue/predeadline-audit.json",result)
        return subprocess.CompletedProcess(command,0)

    def test_real_post_receipt_context_reopens_budget_in_fresh_interpreter_without_secret(self):
        context=self.select()
        self.assertEqual(6,context["remaining"])
        code=("import json,sys;from pathlib import Path;import rescue_live_warm_v1 as w;"
              "s=Path(sys.argv[1]);o=Path(sys.argv[2]);c=w.read(s/'rescue/boundary.json');"
              "print(w.request_budget(s,sys.argv[3],sys.argv[4],c,o))")
        env={**os.environ,**self.env(),"G11_PRIVATE_REPO_TOKEN":"",
             "PYTHONPATH":str(Path(warm.__file__).resolve().parent)}
        process=self.base.fixture.real_subprocess_run([sys.executable,"-S","-c",code,
            str(self.state),str(self.out),fixture.DAY,fixture.RUN],cwd=self.source,env=env,
            text=True,capture_output=True,check=True)
        self.assertEqual("6",process.stdout.strip())
        self.assertEqual(self.first_audit,(self.state/"rescue/predeadline-audit.json").read_bytes())
        with self.assertRaisesRegex(ValueError,"SECOND_WARM_PASS_FORBIDDEN"):self.select()

    def test_missing_or_changed_post_proof_cannot_create_a_warm_context(self):
        path=self.out/"rescue-post-proof.json";original=path.read_bytes();path.unlink()
        with self.assertRaises((ValueError,RuntimeError,OSError)):warm.select(fixture.DAY,**self.args)
        self.assertFalse((self.out/warm.CONTEXT).exists())
        path.write_bytes(original+b"tamper")
        with self.assertRaises((ValueError,RuntimeError,OSError)):warm.select(fixture.DAY,**self.args)
        self.assertFalse((self.out/warm.CONTEXT).exists())

    def test_current_audit_proof_cipher_and_context_are_all_bound_at_native_entry(self):
        self.select()
        with patch.dict(os.environ,self.env()):
            self.assertEqual(6,self.budget())
            for path in (self.state/"rescue/predeadline-audit.json",self.out/"rescue-post-proof.json",
                         self.out/"rescue-post-delta.tgz.gpg",self.out/warm.CONTEXT):
                original=path.read_bytes()
                if path.name==warm.CONTEXT:
                    value=json.loads(original);value["remaining"]=7;path.write_text(json.dumps(value))
                else:path.write_bytes(original+b" ")
                try:
                    with self.assertRaises((ValueError,RuntimeError)):self.budget()
                finally:path.write_bytes(original)
            with patch.dict(os.environ,{"GITHUB_RUN_ID":str(int(fixture.RUN)+1)}):
                with self.assertRaisesRegex(ValueError,"CURRENT_VERIFIED_FIRST_PASS"):self.budget()
            with patch.dict(os.environ,{"G11_WARM_CAPTURE_REMAINING":"7"}):
                with self.assertRaisesRegex(ValueError,"CURRENT_VERIFIED_FIRST_PASS"):self.budget()

    def test_run_passes_only_remaining_slots_and_restores_parent_environment(self):
        self.select();old={key:os.environ.get(key) for key in self.env()}
        with patch.object(subprocess,"run",side_effect=self.complete_child) as child:
            warm.run(fixture.DAY,source=self.source,**self.args)
        self.assertEqual(1,child.call_count)
        self.assertEqual(old,{key:os.environ.get(key) for key in self.env()})
        result=warm.read(self.out/"result.json")
        self.assertEqual("warm",result["CAPTURE_STAGE"]);self.assertEqual(6,result["CAPTURE_BUDGET"])
        with patch.object(subprocess,"run") as child:
            with self.assertRaises((ValueError,FileExistsError)):
                warm.run(fixture.DAY,source=self.source,**self.args)
        child.assert_not_called()

    def test_partial_failed_capture_consumes_one_use_claim_and_cannot_retry_remainder(self):
        self.select();before=dict(os.environ)
        with patch.object(subprocess,"run",side_effect=subprocess.CalledProcessError(1,["native-fixture"])) as child:
            with self.assertRaises(subprocess.CalledProcessError):
                warm.run(fixture.DAY,source=self.source,**self.args)
        self.assertEqual(1,child.call_count)
        self.assertEqual(before,dict(os.environ))
        self.assertTrue((self.out/"rescue-warm-started.json").is_file())
        self.assertEqual(self.first_audit,(self.state/"rescue/predeadline-audit.json").read_bytes())
        self.assertEqual(self.first_result,(self.out/"result.json").read_bytes())
        with patch.object(subprocess,"run") as child:
            with self.assertRaises(FileExistsError):warm.run(fixture.DAY,source=self.source,**self.args)
        child.assert_not_called()

    def test_real_partial_request_hold_survives_full_failure_checkpoint_without_publication(self):
        self.select()
        ledger_module=native_ledger(self.source/OFFICIAL_PATH)
        ledger_root=self.state/"rescue/store/ledger"
        ledger=ledger_module.DailyRequestLedger(ledger_root)
        before=ledger.state()
        original_morning=checkpoint.snapshot_state(self.state/"rescue/store/snapshots/morning")
        original_live=checkpoint.snapshot_state(self.state/"rescue/store/snapshots/predeadline")
        accepted=deepcopy(self.base.accepted)
        sid="beforeinfo-"+fixture.KEYS[1]
        url="https://www.boatrace.jp/owpc/pc/race/beforeinfo?hd=20261205&jcd=01&rno=2"
        response=b"SYNTHETIC SUCCESSFUL OFFICIAL RESPONSE BEFORE A FAILED WARM PASS\n"
        def partial(command,**kwargs):
            at=self.base.fixture.now
            request=ledger.begin(sid,url,at)
            ledger.finish(request,"HTTP_200",at+timedelta(seconds=1),http_status=200)
            receipt={"SCHEMA":ledger_module.RECEIPT_SCHEMA,"SOURCE_ID":sid,"HOST":"www.boatrace.jp",
                "URL":url,"FINAL_URL":url,"STATUS":"HTTP_200_BYTE_EXACT_READBACK",
                "CAPTURED_AT_JST":(at+timedelta(seconds=1)).isoformat(),
                "SIZE_BYTES":len(response),"SHA256":hashlib.sha256(response).hexdigest()}
            target=self.state/"rescue/store/responses"/sid;target.mkdir()
            (target/"response.bin").write_bytes(response);checkpoint.atomic_json(target/"receipt.json",receipt)
            second=ledger.begin("odds3t-"+fixture.KEYS[1],url.replace("beforeinfo","odds3t"),at+timedelta(seconds=15))
            ledger.finish(second,"HTTP_403",at+timedelta(seconds=16),http_status=403)
            self.base.fixture.now=at+timedelta(seconds=17)
            raise subprocess.CalledProcessError(1,command)
        with patch.object(subprocess,"run",side_effect=partial) as child:
            with self.assertRaises(subprocess.CalledProcessError):
                warm.run(fixture.DAY,source=self.source,**self.args)
            with patch.object(fixture.hot,"fetch_stored_rescue",side_effect=AssertionError("salvage must not publish or re-fetch Site")):
                warm.salvage(fixture.DAY,cipher=self.base.cipher,**self.args)
        self.assertEqual(1,child.call_count)
        after=ledger.state()
        self.assertEqual(before["REQUEST_COUNT"]+2,after["REQUEST_COUNT"])
        held="odds3t-"+fixture.KEYS[1]
        self.assertGreater(after["SOURCE_PAUSE_UNTIL"][held],self.base.fixture.now)
        self.assertEqual(1,after["TECHNICAL_COUNTS"][held])
        with self.assertRaisesRegex(ledger_module.AcquisitionDeferred,"SOURCE_CONTENT_PAUSED"):
            ledger.begin(held,url.replace("beforeinfo","odds3t"),self.base.fixture.now)
        self.assertEqual(self.first_audit,(self.state/"rescue/predeadline-audit.json").read_bytes())
        self.assertEqual(self.first_result,(self.out/"result.json").read_bytes())
        self.assertEqual(accepted,self.base.accepted)
        self.assertTrue((self.out/"rescue-warm-started.json").exists())
        encrypted=self.base.root/"failed-warm-full.tgz.gpg"
        with checkpoint.secret_pipe((os.environ["G11_PRIVATE_REPO_TOKEN"]+"\n").encode()) as fd:
            checkpoint.encrypt(self.state,encrypted,passphrase_fd=fd)
        expected_sha=checkpoint.file_sha(encrypted)
        remote=self.base.root/"failed-warm-remote.gpg"
        shutil.copyfile(encrypted,remote);encrypted.unlink();shutil.copyfile(remote,encrypted)
        self.assertEqual(expected_sha,checkpoint.file_sha(encrypted))
        archive=self.base.root/"failed-warm-full.tgz"
        fixture.compact._decrypt(encrypted,archive)
        restored=self.base.root/"failed-warm-restored"
        extract_complete_state(archive,restored,inventory_path=self.base.root/"failed-warm-inventory.json")
        self.assertEqual(checkpoint.snapshot_state(self.state),checkpoint.snapshot_state(restored))
        self.assertEqual(response,(restored/"rescue/store/responses"/sid/"response.bin").read_bytes())
        restored_ledger=ledger_module.DailyRequestLedger(restored/"rescue/store/ledger")
        self.assertEqual(after,restored_ledger.state())
        with self.assertRaisesRegex(ledger_module.AcquisitionDeferred,"SOURCE_CONTENT_PAUSED"):
            restored_ledger.begin(held,url.replace("beforeinfo","odds3t"),self.base.fixture.now)
        self.assertEqual(original_morning,checkpoint.snapshot_state(restored/"rescue/store/snapshots/morning"))
        self.assertEqual(original_live,checkpoint.snapshot_state(restored/"rescue/store/snapshots/predeadline"))
        receipts=self.state/"rescue/live-write-receipts.json"
        original=receipts.read_bytes();checkpoint.atomic_json(receipts,{})
        try:
            with patch.object(subprocess,"run") as no_process:
                with self.assertRaisesRegex(ValueError,"SALVAGE_PRIOR_LIVE_RECEIPT|PRIOR_LIVE_RECEIPT|SALVAGE"):
                    warm.salvage(fixture.DAY,cipher=self.base.cipher,**self.args)
            no_process.assert_not_called()
        finally:receipts.write_bytes(original)

    def test_wrong_stage_budget_or_reused_source_never_promotes_warm_result(self):
        self.select()
        for field,value in (("CAPTURE_STAGE","critical"),("CAPTURE_BUDGET",8),("REUSED",True)):
            def invalid(command,**kwargs):
                self.complete_child(command,**kwargs)
                path=self.state/"rescue/predeadline-audit.json";result=warm.read(path)
                if field=="REUSED":result["ACQUISITION"]["ACQUIRED"]=[self.first["ACQUISITION"]["ACQUIRED"][0]]
                else:result[field]=value
                checkpoint.atomic_json(path,result)
            with patch.object(subprocess,"run",side_effect=invalid):
                with self.assertRaisesRegex(ValueError,"ACTUAL_WARM_RESULT|TOTAL_SOURCE_BUDGET"):
                    warm.run(fixture.DAY,source=self.source,**self.args)
            self.assertEqual(self.first_result,(self.out/"result.json").read_bytes())
            # Each subcase is an independent synthetic worker; production never removes its claim.
            (self.out/"rescue-warm-started.json").unlink()
            (self.state/"rescue/predeadline-audit.json").write_bytes(self.first_audit)


class WarmBudgetAndActionTests(unittest.TestCase):
    def test_budget_counts_late_saved_source_once_and_rejects_reset_or_overlap(self):
        a="beforeinfo-20261205-01-01";b="odds3t-20261205-01-01"
        self.assertEqual(0,warm.remaining_budget({"ACQUISITION":{"ACQUIRED":[]}}))
        self.assertEqual(6,warm.remaining_budget({"ACQUISITION":{"ACQUIRED":[a],"LATE_CAPTURED":[b],
            "MISSED":[b],"WARM_REMAINING":6}}))
        for value in ({"ACQUIRED":[],"WARM_REMAINING":8},
                      {"ACQUIRED":[a],"WARM_REMAINING":8},
                      {"ACQUIRED":[a],"LATE_CAPTURED":[a],"MISSED":[a],"WARM_REMAINING":6}):
            with self.assertRaises(ValueError):warm.remaining_budget({"ACQUISITION":value})

    def test_action_gates_publication_on_preproof_and_reports_failed_warm_after_continuation(self):
        import yaml
        root=Path(warm.__file__).resolve().parents[1]
        action=yaml.safe_load((root/".github/actions/g11-rescue-warm/action.yml").read_text())
        steps={s["id"]:s for s in action["runs"]["steps"] if "id" in s}
        self.assertEqual("",steps["capture"]["env"]["G11_PRIVATE_REPO_TOKEN"])
        self.assertEqual("steps.pre.outputs.ready == 'true'",steps["publish"]["if"])
        self.assertEqual("steps.publish.outcome == 'success'",steps["post"]["if"])
        for name in ("pre","post"):
            self.assertEqual("warm",steps[name]["with"]["capture-stage"])
        workflow=yaml.safe_load((root/".github/workflows/g11-free-runner.yml").read_text())
        runtime=workflow["jobs"]["run-private-runtime"]["steps"]
        failure=next(s for s in runtime if s.get("name")=="Report failed typed warm capture after the safe continuation")
        self.assertEqual("always() && steps.rescue-warm.outcome == 'failure'",failure["if"])
        self.assertEqual("exit 1",failure["run"])
        self.assertGreater(runtime.index(failure),next(i for i,s in enumerate(runtime) if s.get("id")=="rescue-warm"))
        by_id={step["id"]:step for step in runtime if "id" in step}
        self.assertIn("steps.rescue-warm.outcome=='failure'",by_id["rescue-warm-salvage-encrypt"]["if"])
        self.assertIn("steps.rescue-warm-salvage-encrypt.outputs.ready=='true'",by_id["rescue-warm-salvage"]["if"])
        rescue=next(s for s in runtime if s.get("name")=="Rescue")
        self.assertIn("steps.rescue-warm.outcome!='failure'||steps.rescue-warm-salvage.outputs.ready=='true'",rescue["if"])


if __name__=="__main__":unittest.main()
