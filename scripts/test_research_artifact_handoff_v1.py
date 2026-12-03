import hashlib
import io
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import research_artifact_handoff_v1 as handover


DAY = '2026-12-03'


def row(n):
    return {'id':n, 'latest_attempt':1, 'name':handover.PREFIX + DAY, 'expired':False, 'size_in_bytes':100,
            'digest':'sha256:'+'a'*64,
            'workflow_run':{'id':n,'repository_id':123,'head_repository_id':123,
                            'head_sha':'b'*40,'head_branch':'main'}}


class Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        env = patch.dict(os.environ, GITHUB_REPOSITORY=handover.REPO, GITHUB_REF='refs/heads/main',
                         GITHUB_REPOSITORY_ID='123', GITHUB_RUN_ID='30', GITHUB_OUTPUT=str(self.path/'output'))
        env.start(); self.addCleanup(env.stop)

    def test_listing_requires_exact_main_workflow_repository_and_namespace(self):
        good = row(20)
        origin = {'head_branch':'main','head_repository':{'full_name':handover.REPO},
                  'run_attempt':1,'path':handover.WORKFLOW,'head_sha':'b'*40,'event':'workflow_dispatch'}
        for bad in [None,'workflow','fork','name','digest','unbounded']:
            with self.subTest(bad=bad):
                a = {**good,'workflow_run':dict(good['workflow_run'])}
                run = dict(origin)
                if bad=='workflow': run['path']='.github/workflows/other.yml'
                if bad=='fork': a['workflow_run']['head_repository_id']=124
                if bad=='name': a['name']+='-unrelated'
                if bad=='digest': a['digest']=None
                api = Mock(side_effect=[{'total_count':2 if bad=='unbounded' else 1,'artifacts':[a]},run])
                with patch.object(handover.worker,'gh_json',api):
                    if bad: self.assertRaises(ValueError,handover.listing,DAY)
                    else: self.assertEqual(handover.listing(DAY),[good])

    def test_first_upload_uses_real_output_and_workflow_gate(self):
        with patch.object(handover,'listing',return_value=[]):
            handover.restore(DAY,self.path/'out','',self.path/'absent')
        result = dict(line.split('=',1) for line in (self.path/'output').read_text().splitlines())
        self.assertEqual((result['count'], result['enabled']), ('0', 'true'))
        workflow = Path(__file__).resolve().parents[1]/handover.WORKFLOW
        gate = next(line.strip() for line in workflow.read_text().splitlines() if 'EXISTING_COPIES:-' in line)
        subprocess.run(['bash','-ec',gate], env={**os.environ,'EXISTING_COPIES':result['count']}, check=True)
        self.assertNotEqual(subprocess.run(['bash','-ec',gate],env={**os.environ,'EXISTING_COPIES':'4'}).returncode,0)

    def test_night_composite_holds_on_skipped_or_failed_import(self):
        root = Path(__file__).resolve().parents[1]
        action = (root/'.github/actions/g11-research-night-input/action.yml').read_text()
        expression = next(line.split('${{',1)[1].split('}}',1)[0] for line in action.splitlines()
                          if line.strip().startswith('value: ${{'))
        for selected,required,authenticated,imported,waiting,expected in [
                ('success','true','success','success','false',False),
                ('success','true','failure','skipped','',True),
                ('success','true','success','failure','',True),
                ('success','true','success','success','true',True),
                ('success','false','skipped','skipped','',False),
                ('failure','','skipped','skipped','',True)]:
            condition = expression
            for key, value in {'steps.select.outcome':selected,'steps.select.outputs.required':required,
                               'steps.authenticate.outcome':authenticated,'steps.import.outcome':imported,
                               'steps.import.outputs.waiting':waiting}.items():
                condition = condition.replace(key,repr(value))
            # Exercise the workflow's string comparisons and Boolean gates.
            for operator in ('==','!=','(',')'):
                condition = condition.replace(operator,' '+operator+' ')
            result = subprocess.run(['bash','-c','[[ '+condition+' ]]'])
            self.assertIn(result.returncode,(0,1))
            self.assertIs(result.returncode == 0,expected)

    def test_rerun_attestation_belongs_to_original_upload_attempt(self):
        artifact = {**row(20), 'latest_attempt':2, 'created_at':'2026-12-03T09:00:03.5Z'}
        def job(attempt, minute, proof):
            return {'id':attempt,'name':'saved-research','run_attempt':attempt,'steps':[
                {'name':'Retain verified research independently of the cache','conclusion':'success',
                 'started_at':f'2026-12-03T09:{minute}:00Z','completed_at':f'2026-12-03T09:{minute}:03Z'},
                {'name':'Verify retained research artifact bytes','conclusion':proof}]}
        old, new = job(1,'00','failure'), job(2,'05','success')
        with patch.object(handover,'jobs_for_run',return_value=[new,old]):
            self.assertFalse(handover.verified_producer(artifact))
            self.assertEqual(handover.generation(artifact),(20,1))
        with patch.object(handover,'jobs_for_run',return_value=[old,job(2,'00','success')]):
            with self.assertRaisesRegex(ValueError,'ATTEMPT_AMBIGUOUS'):
                handover.verified_producer(artifact)

    def test_same_run_newer_attempt_native_cache_and_eviction_guard(self):
        cache=self.path/'cache';cache.write_bytes(b'newer')
        key=handover.worker.CACHE_PREFIX+DAY+'-20-2'
        with patch.object(handover,'listing',return_value=[row(20)]), \
                patch.object(handover,'verified_producer',return_value=True), \
                patch.object(handover.worker,'decode') as decode, patch.object(handover.isolation,'read_bundle'), \
                patch.dict(os.environ,EXPECTED_RESEARCH_KEY=key):
            handover.restore(DAY,self.path/'out',key,cache)
            decode.assert_called_once_with(cache,self.path/'out')
            with self.assertRaisesRegex(ValueError,'SELECTED_CACHE_LOST'):
                handover.restore(DAY,self.path/'out','',self.path/'absent')

    def test_restore_newer_authenticated_artifact_or_newer_cache(self):
        cache = self.path/'cache'; cache.write_bytes(b'cache')
        target = self.path/'restored'
        for cached in [None,15,22]:
            with self.subTest(cached=cached), patch.object(handover,'listing',return_value=[row(20)]), \
                    patch.object(handover,'verified_producer',return_value=True), \
                    patch.object(handover,'download',return_value=self.path/'remote'), \
                    patch.object(handover.worker,'decode') as decrypt, patch.object(handover.isolation,'read_bundle') as check:
                key = handover.worker.CACHE_PREFIX+DAY+'-'+str(cached)+'-1' if cached else ''
                handover.restore(DAY,target,key,cache)
                decrypt.assert_called_once_with(cache if cached==22 else self.path/'remote',target)
                check.assert_called_once_with(target,DAY)

    def test_interrupted_upload_does_not_block_newer_cache_and_never_authorizes_deletion(self):
        cache=self.path/'cache';cache.write_bytes(b'cache')
        rows=[row(i) for i in (29,22,20,8)]
        trusted=lambda a:a['id'] != 22
        with patch.object(handover,'listing',return_value=rows), patch.object(handover,'verified_producer',side_effect=trusted), \
                patch.object(handover.worker,'decode') as decode, patch.object(handover.isolation,'read_bundle'), \
                patch.object(handover.subprocess,'run') as action:
            handover.restore(DAY,self.path/'out',handover.worker.CACHE_PREFIX+DAY+'-30-1',cache)
            decode.assert_called_once_with(cache,self.path/'out')
            handover.prune(DAY,29,20)
            action.assert_called_once()
            self.assertEqual(action.call_args.args[0][-1],f'repos/{handover.REPO}/actions/artifacts/8')

    def test_newest_unverified_upload_cannot_revert_published_data(self):
        with patch.object(handover,'listing',return_value=[row(20),row(10)]), \
                patch.object(handover,'verified_producer',side_effect=lambda r:r['id']==10), \
                patch.object(handover,'orphan_cipher_sha',return_value=''), patch.object(handover,'published',return_value=True), \
                patch.object(handover.worker,'decode') as decode:
            with self.assertRaisesRegex(ValueError,'NEWER_INPUT_UNPROVED'):
                handover.restore(DAY,self.path/'out','',self.path/'cache')
            decode.assert_not_called()

    def test_interrupted_verification_can_resume_the_exact_attested_cipher(self):
        cipher=self.path/'remote';cipher.write_bytes(b'original ciphertext')
        with patch.object(handover,'listing',return_value=[row(20)]), \
                patch.object(handover,'verified_producer',return_value=False), \
                patch.object(handover,'orphan_cipher_sha',return_value=hashlib.sha256(cipher.read_bytes()).hexdigest()), \
                patch.object(handover,'download',return_value=cipher), \
                patch.object(handover.worker,'decode') as decode, patch.object(handover.isolation,'read_bundle') as check:
            handover.restore(DAY,self.path/'out','',self.path/'cache')
            decode.assert_called_once_with(cipher,self.path/'out');check.assert_called_once()

    def test_selected_evicted_cache_must_not_regress_to_older_artifact(self):
        with patch.object(handover,'listing',return_value=[row(10)]),patch.object(handover,'verified_producer',return_value=True), \
                patch.dict(os.environ,EXPECTED_RESEARCH_KEY=handover.worker.CACHE_PREFIX+DAY+'-20-1'):
            with self.assertRaisesRegex(ValueError,'SELECTED_CACHE_LOST'):
                handover.restore(DAY,self.path/'out','',self.path/'cache')

    def test_authenticated_hash_and_allowlisted_archive_member(self):
        for entry,valid_digest,success in [('state.tgz.gpg',True,True),('state.tgz.gpg',False,False),
                                            ('../state.tgz.gpg',True,False)]:
            archive = io.BytesIO()
            with zipfile.ZipFile(archive,'w') as z:z.writestr(entry,b'saved cipher')
            raw = archive.getvalue()
            a = {**row(20),'size_in_bytes':len(raw),'digest':'sha256:'+hashlib.sha256(raw).hexdigest() if valid_digest else 'bad'}
            with tempfile.TemporaryDirectory(dir=self.path) as parent, patch.object(handover.subprocess,'run',
                    side_effect=lambda *args,**kwargs: kwargs['stdout'].write(raw)):
                if success: self.assertEqual(handover.download(a,Path(parent)/'zip').read_bytes(),b'saved cipher')
                else: self.assertRaises(ValueError,handover.download,a,Path(parent)/'zip')

    def test_github_cli_reads_ansi_decorated_legacy_logs_into_a_pipe(self):
        marker=b'2026-12-03T06:51:25Z G11_RESEARCH_HANDOVER_REMOTE_READBACK=PASS'
        body=b'2026-12-03T06:51:25Z \x1b[36;1mRun gh api\x1b[0m\n'+marker+b'\n'
        endpoint=f'repos/{handover.REPO}/actions/jobs/144068121218/logs'
        for legacy in (False, True):
            unsupported=subprocess.CalledProcessError(1,[],stderr=b'unknown flag: --allow-escape-sequences')
            calls=[unsupported,body] if legacy else [body]
            handover.job_log.cache_clear()
            with patch.object(handover.subprocess,'check_output',side_effect=calls) as fetch:
                self.assertEqual(handover.job_log(144068121218),marker)
                self.assertEqual(fetch.call_args_list[0].args,
                    (['gh','api','--allow-escape-sequences',endpoint],))
                if legacy:self.assertEqual(fetch.call_args_list[-1].args,(['gh','api',endpoint],))
        handover.job_log.cache_clear()

    def test_legacy_continue_on_error_requires_exact_uploaded_id_and_actual_proof(self):
        artifact=row(20)
        proof=b'2026-12-03T06:46:20.0108720Z G11_RESEARCH_HANDOVER_REMOTE_READBACK=PASS\r\n'
        upload=(f'2026-12-03T06:46:16Z Artifact {artifact["name"]} has been successfully uploaded! '
                'Final size is 18178486 bytes. Artifact ID is 20\r\n').encode()
        job={'id':101,'steps':[{'name':'Verify retained research artifact bytes','conclusion':'success'}]}
        for log,expected in [(upload+proof,True),(upload+b'gh: Not Found (HTTP 404)',False),
                             (upload+proof+proof,False),(upload.replace(b'ID is 20',b'ID is 21')+proof,False)]:
            with patch.object(handover,'producer_job',return_value=job),patch.object(handover,'job_log',return_value=log):
                self.assertIs(handover.verified_producer(artifact),expected)
        for conclusion,expected in [('success',True),('skipped',False),('failure',False)]:
            marked={**job,'steps':job['steps']+[{'name':handover.READBACK_MARKER,'conclusion':conclusion}]}
            with patch.object(handover,'producer_job',return_value=marked),patch.object(handover,'job_log') as history:
                self.assertIs(handover.verified_producer(artifact),expected)
                history.assert_not_called()

    def test_download_retries_github_404_only_and_keeps_digest_checks(self):
        a=row(20)
        archive=io.BytesIO()
        with zipfile.ZipFile(archive,'w') as z:z.writestr('state.tgz.gpg',b'cipher')
        raw=archive.getvalue()
        for codes,digest_ok,calls,delays,success in [
                ([404,404,200],True,3,[2,6],True),([403,200],True,1,[],False),
                ([404,404,404,200],True,3,[2,6],False),([404,200],False,2,[2],False)]:
            responses=iter(codes)
            info={**a,'size_in_bytes':len(raw),'digest':'sha256:'+hashlib.sha256(raw).hexdigest() if digest_ok else 'bad'}
            def get(*args,**kwargs):
                code=next(responses)
                if code!=200:
                    kwargs['stdout'].write(b'partial')
                    raise subprocess.CalledProcessError(1,args,stderr=f'gh: error (HTTP {code})'.encode())
                kwargs['stdout'].write(raw)
            with tempfile.TemporaryDirectory(dir=self.path) as tmp,patch.object(handover.subprocess,'run',side_effect=get) as get_zip, \
                    patch.object(handover.time,'sleep') as wait:
                if success:self.assertEqual(handover.download(info,Path(tmp)/'download').read_bytes(),b'cipher')
                else:self.assertRaises((ValueError,subprocess.CalledProcessError),handover.download,info,Path(tmp)/'download')
                self.assertEqual(get_zip.call_count,calls)
                self.assertEqual([call.args[0] for call in wait.call_args_list],delays)

    def test_generation_order_ignores_nonmonotonic_artifact_ids_for_verify_and_prune(self):
        rows=[{**row(run),'id':artifact} for run,artifact in [(29,88),(28,102),(30,72)]]
        newest=handover.newest_first(rows)
        self.assertEqual([r['id'] for r in newest],[72,88,102])
        cipher=self.path/'test.gpg';cipher.write_bytes(b'cipher')
        with patch.object(handover,'listing',return_value=rows),patch.object(handover,'download',return_value=cipher) as download, \
                patch.dict(os.environ,GITHUB_RUN_ATTEMPT='1'),patch.object(handover,'verified_producer',return_value=True), \
                patch.object(handover.subprocess,'run') as delete:
            handover.verify(DAY,72,cipher)
            self.assertEqual(download.call_args.args[0]['id'],72)
            handover.prune(DAY,72,88)
            self.assertTrue(delete.call_args.args[0][-1].endswith('/102'))
        self.assertRaisesRegex(ValueError,'DUPLICATE_GENERATION',handover.newest_first,[rows[0],rows[0]])

    def test_rotation_keeps_two_and_rejects_stale_unverified_or_oversize_lists(self):
        for rows,ids,trusted,valid in [([30,20,10],(30,20),True,True),([29,20,10],(29,20),True,True),
                ([30,20],(30,20),True,True),([30,20,10],(20,10),True,False),
                ([30,20,10],(30,20),False,False),([30,20,10,8,1],(30,20),True,False),
                ([31,20,10],(31,20),True,False)]:
            with self.subTest(rows=rows,ids=ids), patch.object(handover,'listing',return_value=list(map(row,rows))), \
                    patch.object(handover,'verified_producer',return_value=trusted), patch.object(handover.subprocess,'run') as action:
                if valid:
                    handover.prune(DAY,*ids)
                    if len(rows)==3:self.assertEqual(action.call_args.args[0][-1],f'repos/{handover.REPO}/actions/artifacts/10')
                    else:action.assert_not_called()
                else:
                    self.assertRaises(ValueError,handover.prune,DAY,*ids);action.assert_not_called()


if __name__ == '__main__':
    unittest.main()
