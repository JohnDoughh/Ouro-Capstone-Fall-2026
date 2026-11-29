"""Proposed extensions use fictional pilot data only, never course judgments."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from experiments.intent_completion import (
    VERSION, append_decision, compare, read_decisions, reference_cells,
    summarize_predictions, synthetic_report, validate_predictions,
)
from ouro_eval_lab.intent_pilot import run_pilot
from ouro_eval_lab.store import connect_readonly, initialize

ROOT = Path(__file__).resolve().parents[1]


def prediction(sha="a" * 64, field="product", answer="survived", probability=None):
    row = {"format_version": VERSION, "clip_sha256": sha, "field": field,
           "evaluator": "eval-synthetic-only", "answer": answer,
           "survival_probability": probability, "evidence_codes": ["shown_visually"],
           "ran_at": "2026-01-01T00:00:00Z"}
    if probability is None:
        row["probability_unavailable_reason"] = "not_estimated"
    return row


def envelope(rows):
    return {"format_version": VERSION, "synthetic_demo": True, "predictions": rows}


def cell(sha="a" * 64, field="product", survival="survived", ambiguous=False):
    return {"clip_sha256": sha, "component": field, "survival": survival,
            "ambiguity": {"ambiguous": ambiguous}}


class ComparisonRules(unittest.TestCase):
    def validate(self, rows):
        return validate_predictions(envelope(rows), {("a" * 64, "product")})

    def test_brier_and_ece_use_only_supplied_probability(self):
        result = summarize_predictions([cell(), cell("b"*64, survival="not_survived")],
            [prediction(probability=.75), prediction("b"*64, answer="not_survived", probability=.25)])
        self.assertEqual(result["calibration"]["brier"], .0625)
        self.assertEqual(result["calibration"]["ece_10_equal_width_bins"], .25)
        self.assertEqual(result["counts"]["errors"], 0)

    def test_false_survived_and_not_survived_are_separate(self):
        result = summarize_predictions([cell(survival="not_survived"), cell("b"*64)],
            [prediction(), prediction("b"*64, answer="not_survived")])
        self.assertEqual(result["counts"]["false_survived"], 1)
        self.assertEqual(result["counts"]["false_not_survived"], 1)

    def test_null_probability_keeps_decision_but_no_calibration_or_selection(self):
        r = summarize_predictions([cell()], [prediction()])
        self.assertEqual(r["counts"]["decisions"], 1)
        self.assertIsNone(r["calibration"]["brier"])
        self.assertEqual(r["risk_coverage"][0]["retained"], 0)

    def test_missing_prediction_remains_in_coverage_denominator(self):
        r = summarize_predictions([cell(), cell("b"*64)], [prediction(probability=.9)])
        self.assertEqual(r["risk_coverage"][0]["coverage_of_all_settled_unambiguous_cells"], .5)

    def test_selection_uses_probability_of_stated_decision(self):
        r = summarize_predictions([cell()], [prediction(answer="not_survived", probability=.9)])
        self.assertEqual(r["risk_coverage"][1]["retained"], 0)

    def test_false_label_rates_do_not_hide_abstention(self):
        r = summarize_predictions([cell(), cell("b"*64)],
            [prediction(answer="not_survived"), prediction("b"*64, answer="abstain")])
        self.assertEqual(r["false_not_survived"]["n"], 2)
        self.assertEqual(r["false_not_survived"]["rate"], .5)
        self.assertEqual(r["counts"]["abstained_on_settled"], 1)

    def test_ambiguous_reference_abstention_is_not_an_error(self):
        r = summarize_predictions([cell(ambiguous=True)], [prediction(answer="abstain")])
        self.assertEqual(r["counts"]["abstained_on_ambiguous"], 1)
        self.assertEqual(r["counts"].get("decisions", 0), 0)

    def test_pending_and_missing_are_not_scored(self):
        r = summarize_predictions([cell(survival="pending_adjudication"), cell("b"*64)], [prediction()])
        self.assertEqual(r["counts"]["excluded_pending_adjudication"], 1)
        self.assertEqual(r["counts"]["missing_predictions"], 1)
        self.assertIsNone(r["calibration"]["brier"])

    def test_abstention_with_probability_can_be_calibrated(self):
        r = summarize_predictions([cell()], [prediction(answer="abstain", probability=.5)])
        self.assertEqual(r["calibration"]["eligible"], 1)
        self.assertEqual(r["counts"]["abstained_on_settled"], 1)
        self.assertEqual(r["counts"].get("decisions", 0), 0)

    def test_duplicate_and_unknown_clip_rejected(self):
        for rows in ([prediction(), prediction()], [prediction("b"*64)]):
            with self.assertRaises(ValueError): self.validate(rows)

    def test_bool_nan_and_infinite_probabilities_rejected(self):
        for value in (True, float("nan"), float("inf"), -1, 1.1, "0.5"):
            with self.subTest(value=value), self.assertRaises(ValueError): self.validate([prediction(probability=value)])

    def test_null_reason_required_and_numeric_reason_forbidden(self):
        row = prediction(); del row["probability_unavailable_reason"]
        with self.assertRaises(ValueError): self.validate([row])
        row = prediction(probability=.5); row["probability_unavailable_reason"] = "not_estimated"
        with self.assertRaises(ValueError): self.validate([row])

    def test_private_extra_fields_and_invalid_evidence_rejected(self):
        for updates in ({"prompt": "private"}, {"evidence_codes": ["absent", "implied"]},
                        {"evidence_codes": ["absent"]}, {"evidence_codes": ["implied", "implied"]},
                        {"evidence_codes": [["bad"]]}, {"ran_at": "2026-01-01"}):
            row = prediction(); row.update(updates)
            with self.subTest(updates=updates), self.assertRaises(ValueError): self.validate([row])

    def test_non_synthetic_envelope_rejected(self):
        body = envelope([prediction()]); body["synthetic_demo"] = False
        with self.assertRaises(ValueError): validate_predictions(body, {("a"*64, "product")})

    def test_native_delivery_hold_cannot_be_mapped_to_intent_failure(self):
        with self.assertRaises(ValueError):
            validate_predictions({"delivery_decision": "hold", "coverage": "incomplete"}, {("a"*64, "product")})


class FrozenPilotIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pilot = Path(cls.tmp.name) / "pilot"
        run_pilot(samples=50, workdir=cls.pilot)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.folder / "pilot.db"
        shutil.copyfile(self.pilot / "pilot.db", self.db)
        self.decisions = self.folder / "decisions"
        with connect_readonly(self.db) as db:
            self.report = synthetic_report(db)
            self.cells = reference_cells(db, self.report, {})
            groups = {}
            for row in db.execute("SELECT * FROM intent_codings ORDER BY coding_id"):
                groups.setdefault((row["response_id"], row["component"]), []).append(dict(row))
            self.disagreement = next(v for v in groups.values() if len({r["code"] for r in v}) > 1)
            self.agreed = next(v for v in groups.values() if len({r["code"] for r in v}) == 1)
        self.predictions = self.folder / "predictions.json"
        rows = [prediction(c["clip_sha256"], c["component"]) for c in self.cells]
        self.predictions.write_text(json.dumps(envelope(rows)))

    def decision(self, rows=None, **updates):
        rows = rows or self.disagreement
        d = {"synthetic_demo": True, "response_id": rows[0]["response_id"], "component": rows[0]["component"],
             "coding_ids": sorted(r["coding_id"] for r in rows), "reference_code": "recovered",
             "adjudicator": "synthetic-judge-only", "method": "third_reviewer", "reason_code": "resolved_disagreement",
             "codebook_version": rows[0]["codebook_version"], "protocol_version": VERSION,
             "decided_at": "2026-02-01T00:00:00Z", "supersedes": None}
        d.update(updates)
        return d

    def test_comparison_does_not_modify_db_or_legacy_report(self):
        before = self.db.read_bytes()
        report = compare(self.db, self.predictions)
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual(report["raw_human_report"], self.report)
        self.assertFalse(report["custody_independence_verified"])
        self.assertIn("tone_exploratory", next(iter(report["evaluators"].values())))

    def test_append_is_idempotent_and_raw_agreement_unchanged(self):
        before = self.db.read_bytes()
        key = append_decision(self.db, self.decisions, self.decision())
        self.assertEqual(append_decision(self.db, self.decisions, self.decision()), key)
        self.assertEqual(len(list(self.decisions.glob("*.json"))), 1)
        result = compare(self.db, self.predictions, self.decisions)
        self.assertEqual(result["raw_human_report"], self.report)
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual(sum(c["adjudicated_responses"] for c in result["resolved_reference_cells"]), 1)

    def test_correction_appends_without_overwriting_original(self):
        old = append_decision(self.db, self.decisions, self.decision())
        saved = (self.decisions / (old + ".json")).read_bytes()
        new = append_decision(self.db, self.decisions, self.decision(supersedes=old, reference_code="not_recovered", reason_code="correction", decided_at="2026-02-02T00:00:00Z"))
        self.assertNotEqual(old, new)
        self.assertEqual(saved, (self.decisions / (old + ".json")).read_bytes())
        compare(self.db, self.predictions, self.decisions)

    def test_original_coder_or_viewer_cannot_adjudicate(self):
        with connect_readonly(self.db) as db:
            viewer = db.execute("SELECT rater_id FROM assignments WHERE artifact_sha256=?", (self.disagreement[0]["artifact_sha256"],)).fetchone()[0]
        for judge in (self.disagreement[0]["coder_id"], viewer):
            with self.subTest(judge=judge), self.assertRaises(ValueError):
                append_decision(self.db, self.decisions, self.decision(adjudicator=judge))

    def test_agreed_codes_cannot_be_adjudicated(self):
        with self.assertRaises(ValueError): append_decision(self.db, self.decisions, self.decision(rows=self.agreed))

    def test_wrong_code_ids_codebook_or_invalid_reference_rejected(self):
        for updates in ({"coding_ids": ["wrong-a", "wrong-b"]}, {"codebook_version": "wrong"},
                        {"reference_code": []}, {"reference_code": "not_applicable"}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                append_decision(self.db, self.decisions, self.decision(**updates))

    def test_history_fork_and_out_of_order_correction_rejected(self):
        old = append_decision(self.db, self.decisions, self.decision())
        for updates in ({"supersedes": None, "reference_code": "not_recovered"},
                        {"supersedes": old, "decided_at": "2025-01-01T00:00:00Z"}):
            with self.subTest(updates=updates), self.assertRaises(ValueError):
                append_decision(self.db, self.decisions, self.decision(**updates))

    def test_modified_receipt_refused(self):
        old = append_decision(self.db, self.decisions, self.decision())
        path = self.decisions / (old + ".json"); data = json.loads(path.read_text())
        data["decision"]["reference_code"] = "not_recovered"; path.write_text(json.dumps(data))
        with self.assertRaises(ValueError): compare(self.db, self.predictions, self.decisions)

    def test_database_without_freeze_and_reveal_refused(self):
        empty = self.folder / "empty.db"; initialize(empty)
        with self.assertRaises(ValueError): compare(empty, self.predictions)

    def test_cli_requires_flag_and_refuses_existing_output(self):
        dest = self.folder / "report.json"
        base = [sys.executable, "-m", "experiments.intent_completion", "--db", str(self.db),
                "--predictions", str(self.predictions), "--out", str(dest)]
        self.assertNotEqual(subprocess.run(base, cwd=ROOT, capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run(base + ["--synthetic-proposal"], cwd=ROOT, capture_output=True).returncode, 0)
        saved = dest.read_bytes()
        self.assertNotEqual(subprocess.run(base + ["--synthetic-proposal"], cwd=ROOT, capture_output=True).returncode, 0)
        self.assertEqual(dest.read_bytes(), saved)


if __name__ == "__main__":
    unittest.main()
