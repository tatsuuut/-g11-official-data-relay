"""Native-seal offline tests for read-only NIGHT metadata verification."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from g11.growth_p3.v1_1 import confidence_race_reference_v1 as reference
from verify_m1_night_readback_v1 import verify_night

DAY = "2026-12-03"
SCOPE = "a" * 64


class NightReadbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.root = self.state / "store/g11/p3-confidence-research"
        (self.root / "race-models").mkdir(parents=True)
        self.path = self.root / "race-models" / (SCOPE + ".json")
        self.report_path = self.root / "race-reference-status.json"
        validation = reference.sealed({
            "schema": reference.REPORT_SCHEMA, "rule": reference.RULE,
            "protocol_sha": reference.PROTOCOL_SHA,
            "start": "2026-10-29", "end": "2026-12-17",
            "closed": False, "status": "SOURCE_REVIEW_REQUIRED", "reasons": [],
        }, "sha")
        self.model = {
            "SCHEMA": reference.MODEL_SCHEMA, "RULE": reference.RULE,
            "PROTOCOL_SHA": reference.PROTOCOL_SHA, "SCOPE": SCOPE,
            "POINTS": 13, "TRAINED_THROUGH": DAY, "TRAINING_N": 10,
            "MODEL": None, "VALIDATION": validation, "ISSUES": [],
            "FORMAL_CERTIFICATION": False,
            "SOURCE_INVENTORY": [["PRIVATE_ARCHIVE_SENTINEL", "c" * 64]],
        }
        self.report = {
            "AS_OF": DAY, "MODELS": [{"scope": SCOPE, "n": 10,
                                    "status": "SOURCE_REVIEW_REQUIRED"}],
            "ISSUES": [{"race": "PRIVATE_RACE_SENTINEL", "reason": "REFERENCE_RECORD_EXCLUDED"}],
            "COVERAGE": {"candidate_records": 12, "unsettled_or_refunded": 1,
                         "binding_rejected": 1, "settled_eligible": 10,
                         "saved_individual_estimates": 0},
            "PROTOCOL_SHA": reference.PROTOCOL_SHA, "FORMAL_CERTIFICATION": False,
            "STATUS": "SOURCE_REVIEW_REQUIRED",
        }
        self.save()

    def save(self):
        self.path.write_text(json.dumps(reference.sealed(self.model)))
        self.report_path.write_text(json.dumps(self.report))

    def verify(self):
        return verify_night(self.state, DAY, reference)

    def test_valid_unfitted_bundle_is_present_without_inventing_fitted_model(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with patch.object(reference, "fit", side_effect=AssertionError("no fit")), \
             patch.object(reference, "collect", side_effect=AssertionError("no collect")), \
             patch.object(reference, "issue", side_effect=AssertionError("no issue")):
            result = self.verify()
        row = result["models"][0]
        self.assertEqual((10, 13, DAY), (row["n"], row["points"], row["trained_through"]))
        self.assertTrue(row["model_file_present"])
        self.assertFalse(row["fitted_model_present"])
        self.assertEqual(reference.sealed(self.model)["CONTENT_SHA256"], row["model_sha256"])
        self.assertFalse(row["formal_certification"])
        self.assertEqual(1, row["global_issue_count"])
        self.assertIsNone(row["scope_training_exclusion_count"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_fitted_metadata_does_not_spill_private_body_or_inventory(self):
        self.model["MODEL"] = {"n": 10, "a": "PRIVATE_FIT_SENTINEL", "b": .5}
        self.model["ISSUES"] = [{"race": "PRIVATE_RACE_SENTINEL",
                                "reason": "/private/PRIVATE_ERROR_SENTINEL"}]
        self.save()
        result = self.verify()
        self.assertTrue(result["models"][0]["fitted_model_present"])
        self.assertEqual({"UNCLASSIFIED_SOURCE_ISSUE": 1},
                         result["models"][0]["scope_issue_reason_counts"])
        public = json.dumps(result)
        for marker in ("PRIVATE_FIT_SENTINEL", "PRIVATE_ARCHIVE_SENTINEL",
                       "PRIVATE_RACE_SENTINEL", "PRIVATE_ERROR_SENTINEL"):
            self.assertNotIn(marker, public)

    def test_native_training_support_and_legacy_nulls(self):
        self.assertIsNone(self.verify()["models"][0]["training_hits"])
        for n, hits, days, last, reasons in (
                (0, 0, 0, None, ["MIN_FIT_N", "MIN_HIT_N", "MIN_MISS_N"]),
                (10, 4, 2, DAY, ["MIN_FIT_N", "MIN_HIT_N"]),
                (32, 6, 3, DAY, [])):
            with self.subTest(n=n):
                support = dict(training_hits=hits, training_misses=n-hits,
                               training_days=days, training_last_day=last, training_reasons=reasons)
                self.model.update({key.upper(): value for key, value in support.items()})
                self.model.update(TRAINING_N=n, MODEL={"n": n, "hits": hits, "days": days} if n == 32 else None)
                self.report["MODELS"][0].update(support, n=n)
                self.save()
                actual = self.verify()["models"][0]
                self.assertEqual({key: actual[key] for key in support}, support)

    def test_incomplete_or_inconsistent_support_is_rejected(self):
        self.model.update(TRAINING_HITS=4)
        self.save()
        with self.assertRaisesRegex(ValueError, "M1_TRAINING_FIELDS"):
            self.verify()
        self.model.update(TRAINING_MISSES=7, TRAINING_DAYS=1,
                          TRAINING_LAST_DAY=DAY, TRAINING_REASONS=["MIN_FIT_N", "MIN_HIT_N"])
        self.save()
        with self.assertRaisesRegex(ValueError, "M1_TRAINING_COUNTS"):
            self.verify()
        self.model["TRAINING_MISSES"] = 6
        self.report["MODELS"][0]["training_hits"] = 5
        self.save()
        with self.assertRaisesRegex(ValueError, "M1_TRAINING_REPORT_BINDING"):
            self.verify()

    def test_missing_report_and_model_are_rejected(self):
        self.report_path.unlink()
        with self.assertRaisesRegex(ValueError, "M1_REPORT_MISSING"):
            self.verify()
        self.save()
        self.path.unlink()
        with self.assertRaisesRegex(ValueError, "M1_MODEL_MISSING"):
            self.verify()

    def test_corrupt_native_outer_seal_is_rejected(self):
        value = json.loads(self.path.read_bytes())
        value["TRAINING_N"] = 99
        self.path.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError, "REFERENCE_CONTENT_HASH"):
            self.verify()

    def test_corrupt_nested_validation_seal_cannot_hide_in_new_outer_seal(self):
        self.model["VALIDATION"]["closed"] = True
        self.save()
        with self.assertRaisesRegex(ValueError, "REFERENCE_CONTENT_HASH"):
            self.verify()

    def test_day_scope_count_and_status_bindings_are_checked_after_valid_seals(self):
        original = deepcopy(self.model)
        for field, value in (("TRAINED_THROUGH", "2026-12-02"),
                             ("SCOPE", "b" * 64), ("TRAINING_N", 11)):
            with self.subTest(field=field):
                self.model = deepcopy(original)
                self.model[field] = value
                self.save()
                with self.assertRaisesRegex(ValueError, "M1_NIGHT_BINDING_MISMATCH"):
                    self.verify()
        self.model = original
        self.model["VALIDATION"] = reference.sealed({
            **{k: v for k, v in original["VALIDATION"].items() if k != "sha"},
            "status": "PASS",
        }, "sha")
        self.save()
        with self.assertRaisesRegex(ValueError, "M1_NIGHT_BINDING_MISMATCH"):
            self.verify()

    def test_stale_report_empty_models_and_invalid_protocol_are_rejected(self):
        original = deepcopy(self.report)
        for field, value in (("AS_OF", "2026-12-02"), ("MODELS", []),
                             ("PROTOCOL_SHA", "b" * 64)):
            with self.subTest(field=field):
                self.report = deepcopy(original)
                self.report[field] = value
                self.save()
                with self.assertRaises(ValueError):
                    self.verify()

    def test_scope_traversal_and_duplicate_scope_are_rejected(self):
        self.report["MODELS"][0]["scope"] = "../../private"
        self.save()
        with self.assertRaisesRegex(ValueError, "M1_INVALID_SCOPE"):
            self.verify()
        self.report["MODELS"] = [{"scope": SCOPE, "n": 10,
                                 "status": "SOURCE_REVIEW_REQUIRED"}] * 2
        self.save()
        with self.assertRaisesRegex(ValueError, "M1_DUPLICATE_SCOPE"):
            self.verify()

    def test_new_sealed_global_issues_take_precedence_over_legacy_total_report(self):
        self.report["GLOBAL_ISSUES"] = []
        self.model["GLOBAL_ISSUES"] = []
        self.model["ISSUES"] = [{"reason": "REFERENCE_RECORD_EXCLUDED"}]
        self.save()
        result = self.verify()
        self.assertEqual(0, result["global_issue_count"])
        self.assertEqual(0, result["models"][0]["global_issue_count"])
        self.assertEqual(1, result["models"][0]["scope_issue_count"])
        self.assertEqual("SEALED_MODEL_GLOBAL_ISSUES",
                         result["models"][0]["global_issue_source"])

    def test_readback_cannot_claim_formal_certification(self):
        self.model["FORMAL_CERTIFICATION"] = True
        self.save()
        with self.assertRaisesRegex(ValueError, "M1_MODEL_PROTOCOL_BINDING"):
            self.verify()

    def test_symlink_model_is_not_read(self):
        self.path.unlink()
        alternate = self.root / "other.json"
        alternate.write_text(json.dumps(reference.sealed(self.model)))
        self.path.symlink_to(alternate)
        with self.assertRaisesRegex(ValueError, "M1_MODEL_MISSING_OR_INVALID"):
            self.verify()


if __name__ == "__main__":
    unittest.main()
