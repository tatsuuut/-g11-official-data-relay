"""Read sealed NIGHT confidence metadata without fitting, changing or publishing it."""
from __future__ import annotations
import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import sys

SHA = re.compile(r"[0-9a-f]{64}")
CODE = re.compile(r"[A-Z][A-Z0-9_]{0,95}")
STATUSES = {"COLLECTING", "INSUFFICIENT", "REJECTED", "PASS", "SOURCE_REVIEW_REQUIRED"}
COVERAGE_KEYS = ("candidate_records", "unsettled_or_refunded", "binding_rejected",
                 "settled_eligible", "saved_individual_estimates")


def require(ok, code):
    if not ok:
        raise ValueError(code)


def read_json(path, code):
    require(path.is_file() and not path.is_symlink()
            and path.stat().st_size <= 4_000_000, code)
    value = json.loads(path.read_bytes())
    require(type(value) is dict, code)
    return value


def reason_counts(issues):
    require(type(issues) is list, "M1_ISSUE_SHAPE")
    counts = Counter()
    for issue in issues:
        require(type(issue) is dict and type(issue.get("reason")) is str,
                "M1_ISSUE_SHAPE")
        reason = issue["reason"]
        counts[reason if CODE.fullmatch(reason) else "UNCLASSIFIED_SOURCE_ISSUE"] += 1
    return dict(sorted(counts.items()))


def verify_night(state_root, day, reference):
    require(date.fromisoformat(day).isoformat() == day, "M1_DAY")
    root = state_root / "store/g11/p3-confidence-research"
    report = read_json(root / "race-reference-status.json", "M1_REPORT_MISSING_OR_INVALID")
    require(report.get("AS_OF") == day and type(report.get("MODELS")) is list
            and 0 < len(report["MODELS"]) <= 4096, "M1_CURRENT_NIGHT_REPORT_REQUIRED")
    require(report.get("PROTOCOL_SHA") == reference.PROTOCOL_SHA
            and report.get("FORMAL_CERTIFICATION") is False,
            "M1_REPORT_PROTOCOL_BINDING")
    require(report.get("STATUS") in {"UPDATED", "SOURCE_REVIEW_REQUIRED"},
            "M1_REPORT_STATUS")
    report_issues = report.get("GLOBAL_ISSUES", report.get("ISSUES"))
    global_reasons = reason_counts(report_issues)
    coverage = report.get("COVERAGE")
    require(type(coverage) is dict and all(type(coverage.get(key)) is int
            and coverage[key] >= 0 for key in COVERAGE_KEYS), "M1_COVERAGE_SHAPE")
    seen, receipts = set(), []
    for row in report["MODELS"]:
        require(type(row) is dict and type(row.get("scope")) is str
                and SHA.fullmatch(row["scope"]) is not None, "M1_INVALID_SCOPE")
        scope = row["scope"]
        require(scope not in seen, "M1_DUPLICATE_SCOPE")
        seen.add(scope)
        require(type(row.get("n")) is int and row["n"] >= 0
                and row.get("status") in STATUSES, "M1_REPORT_ROW")
        model = read_json(root / "race-models" / (scope + ".json"),
                          "M1_MODEL_MISSING_OR_INVALID")
        reference.verify_seal(model)
        require(model.get("SCHEMA") == reference.MODEL_SCHEMA
                and model.get("RULE") == reference.RULE
                and model.get("PROTOCOL_SHA") == reference.PROTOCOL_SHA
                and model.get("FORMAL_CERTIFICATION") is False,
                "M1_MODEL_PROTOCOL_BINDING")
        validation = model.get("VALIDATION")
        require(type(validation) is dict, "M1_VALIDATION_SHAPE")
        reference.verify_seal(validation, "sha")
        require(validation.get("schema") == reference.REPORT_SCHEMA
                and validation.get("rule") == reference.RULE
                and validation.get("protocol_sha") == reference.PROTOCOL_SHA,
                "M1_VALIDATION_PROTOCOL_BINDING")
        require(type(model.get("TRAINING_N")) is int
                and (model.get("SCOPE"), model.get("TRAINED_THROUGH"),
                     model["TRAINING_N"], validation.get("status"))
                == (scope, day, row["n"], row["status"]), "M1_NIGHT_BINDING_MISMATCH")
        require(SHA.fullmatch(str(model.get("CONTENT_SHA256", ""))) is not None
                and type(model.get("POINTS")) is int and model["POINTS"] > 0,
                "M1_MODEL_METADATA")
        require(type(validation.get("closed")) is bool
                and type(validation.get("reasons")) is list
                and all(type(value) is str for value in validation["reasons"]),
                "M1_VALIDATION_SHAPE")
        for field in ("start", "end"):
            require(type(validation.get(field)) is str
                    and date.fromisoformat(validation[field]).isoformat() == validation[field],
                    "M1_VALIDATION_WINDOW")
        fitted = model.get("MODEL")
        require("MODEL" in model and (fitted is None or type(fitted) is dict),
                "M1_FITTED_MODEL_SHAPE")
        if fitted is not None:
            require(type(fitted.get("n")) is int and fitted["n"] == row["n"],
                    "M1_FITTED_MODEL_BINDING")
        scope_reasons = reason_counts(model.get("ISSUES"))
        model_global_reasons = reason_counts(model.get("GLOBAL_ISSUES", report_issues))
        receipts.append({
            "scope": scope, "points": model["POINTS"], "n": row["n"],
            "status": validation["status"], "model_file_present": True,
            "fitted_model_present": fitted is not None,
            "trained_through": model["TRAINED_THROUGH"],
            "model_sha256": model["CONTENT_SHA256"], "validation_sha256": validation["sha"],
            "validation_closed": validation["closed"],
            "validation_window": [validation["start"], validation["end"]],
            "validation_reason_counts": reason_counts(
                [{"reason": value} for value in validation["reasons"]]),
            "scope_issue_count": sum(scope_reasons.values()),
            "scope_issue_reason_counts": scope_reasons,
            "global_issue_count": sum(model_global_reasons.values()),
            "global_issue_source": ("SEALED_MODEL_GLOBAL_ISSUES" if "GLOBAL_ISSUES" in model
                                    else "LEGACY_STATUS_REPORT_ISSUES"),
            "global_issue_reason_counts": model_global_reasons,
            "scope_training_exclusion_count": None,
            "scope_training_exclusion_detail": "NOT_RECORDED_BY_SAVED_MODEL",
            "formal_certification": False,
        })
    return {
        "schema": "G11_M1_SEALED_NIGHT_READBACK_V1", "date": day,
        "read_only": True, "model_count": len(receipts),
        "models": sorted(receipts, key=lambda value: value["scope"]),
        "global_issue_count": sum(global_reasons.values()),
        "global_issue_reason_counts": global_reasons,
        "coverage": {key: coverage[key] for key in COVERAGE_KEYS},
        "prediction_recalculation": 0, "model_files_written": 0, "formal_certification": False,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--day", required=True)
    args = parser.parse_args()
    from g11.growth_p3.v1_1 import confidence_race_reference_v1 as reference
    receipt = verify_night(args.state_root, args.day, reference)
    print("G11_M1_VERIFIED_NIGHT=" + json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        reason = str(exc)
        print("G11_M1_NIGHT_READBACK=UNVERIFIED REASON=" +
              (reason if CODE.fullmatch(reason) else type(exc).__name__), file=sys.stderr)
        raise SystemExit(1) from None
