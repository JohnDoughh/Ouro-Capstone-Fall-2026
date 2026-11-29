"""Fictional proposal rehearsal; never emits a real evaluator finding."""
import argparse
import hashlib
import json
from pathlib import Path

from experiments.intent_completion import VERSION, append_decision, compare
from ouro_eval_lab.intent_pilot import run_pilot
from ouro_eval_lab.store import connect_readonly
from ouro_eval_lab.intent_metrics import build_intent_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    pilot = root / "fictional-pilot"
    baseline = run_pilot(workdir=pilot)
    pinned = Path(__file__).resolve().parents[1] / "team_c/intent_pilot/EXPECTED_SHA256"
    assert hashlib.sha256(baseline).hexdigest() == pinned.read_text().split()[0]
    db = pilot / "pilot.db"
    before = db.read_bytes()
    with connect_readonly(db) as conn:
        report = build_intent_report(conn, samples=50)
        mapping = {r["artifact_id"]: r["sha256"] for r in conn.execute("SELECT artifact_id,sha256 FROM artifacts")}
        groups = {}
        for row in conn.execute("SELECT * FROM intent_codings ORDER BY coding_id"):
            groups.setdefault((row["response_id"], row["component"]), []).append(dict(row))
        disputed = next(rows for rows in groups.values() if len({r["code"] for r in rows}) > 1)
    predictions = []
    for i, cell in enumerate(report["results"]["cells"]):
        answer = ("survived", "not_survived", "abstain")[i % 3]
        probability = None if i % 2 else .8 if answer == "survived" else .2 if answer == "not_survived" else .5
        row = {"format_version": VERSION, "clip_sha256": mapping[cell["clip"]], "field": cell["component"],
               "evaluator": "eval-invented-proposal-only", "answer": answer, "survival_probability": probability,
               "evidence_codes": ["conflicting_signals"] if answer == "abstain" else ["shown_visually"],
               "ran_at": "2026-02-01T00:00:00Z"}
        if probability is None:
            row["probability_unavailable_reason"] = "not_estimated"
        predictions.append(row)
    path = root / "invented-predictions.json"
    path.write_text(json.dumps({"format_version": VERSION, "synthetic_demo": True, "predictions": predictions}, indent=2) + "\n")
    first = compare(db, path)
    (root / "before-adjudication.json").write_text(json.dumps(first, indent=2, sort_keys=True) + "\n")
    decision = {"synthetic_demo": True, "response_id": disputed[0]["response_id"], "component": disputed[0]["component"],
                "coding_ids": sorted(r["coding_id"] for r in disputed), "reference_code": "recovered",
                "adjudicator": "synthetic-judge-only", "method": "third_reviewer", "reason_code": "resolved_disagreement",
                "codebook_version": disputed[0]["codebook_version"], "protocol_version": VERSION,
                "decided_at": "2026-02-02T00:00:00Z", "supersedes": None}
    decision_id = append_decision(db, root / "adjudication-receipts", decision)
    after = compare(db, path, root / "adjudication-receipts")
    assert first["raw_human_report"] == after["raw_human_report"]
    assert before == db.read_bytes()
    assert sum(c["adjudicated_responses"] for c in after["resolved_reference_cells"]) == 1
    (root / "after-adjudication.json").write_text(json.dumps(after, indent=2, sort_keys=True) + "\n")
    receipt = {"unapproved_prototype": True, "synthetic_only": True,
               "predictions_are_invented_not_native_avc": True, "custody_independence_verified": False,
               "raw_database_and_raw_agreement_unchanged": True, "one_separate_adjudication_receipt": decision_id,
               "legacy_pilot_hash_preserved": hashlib.sha256(baseline).hexdigest(),
               "actual_evaluator_accuracy": "not_established", "provider_calls": 0}
    (root / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
