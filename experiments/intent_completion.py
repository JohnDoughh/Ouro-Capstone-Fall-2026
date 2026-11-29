"""Unapproved, synthetic-only intent-comparison and adjudication prototype.

No default lab command imports this module. No native AVC result is converted
into an intent label. This does not authorize a study or evaluator disclosure.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re

from ouro_eval_lab.contracts import INTENT_FIELDS, INTENT_RECOVERY_CODES
from ouro_eval_lab.intent_metrics import build_intent_report, load_units, reference_code, MIN_RESPONSES
from ouro_eval_lab.store import connect_readonly
from ouro_eval_lab.metrics import wilson_interval

VERSION = "intent-completion-proposal-v1"
DISCLAIMER = "Unapproved synthetic prototype. Not independent human evidence, native AVC output or a research finding."
EVIDENCE = {"stated_in_text", "stated_in_speech", "shown_visually", "implied", "absent", "conflicting_signals"}
PREDICTION_KEYS = {"clip_sha256", "field", "evaluator", "answer", "survival_probability",
                   "evidence_codes", "ran_at", "format_version"}
DECISION_KEYS = {"synthetic_demo", "response_id", "component", "coding_ids", "reference_code",
                 "adjudicator", "method", "reason_code", "codebook_version", "protocol_version",
                 "decided_at", "supersedes"}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def digest_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be a timezone-aware ISO string")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("timestamp is invalid") from None
    if stamp.utcoffset() is None:
        raise ValueError("timestamp requires a timezone")


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value) is not None


def synthetic_report(db):
    report = build_intent_report(db, samples=50, code_commit="synthetic-proposal-only")
    if report.get("fictional_records") is not True:
        raise ValueError("prototype accepts only explicitly fictional records")
    return report


def validate_predictions(body, expected):
    if not isinstance(body, dict) or set(body) != {"format_version", "synthetic_demo", "predictions"}:
        raise ValueError("unexpected prediction envelope fields")
    if body["format_version"] != VERSION or body["synthetic_demo"] is not True:
        raise ValueError("unapproved prototype requires synthetic provenance")
    if not isinstance(body["predictions"], list):
        raise ValueError("predictions must be a list")
    rows, seen = [], set()
    for row in body["predictions"]:
        if not isinstance(row, dict):
            raise ValueError("prediction must be an object")
        keys = set(row)
        if not PREDICTION_KEYS <= keys or keys - PREDICTION_KEYS - {"probability_unavailable_reason"}:
            raise ValueError("unexpected prediction fields")
        sha, field, alias = row["clip_sha256"], row["field"], row["evaluator"]
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise ValueError("invalid clip hash")
        if not isinstance(field, str) or field not in INTENT_FIELDS or (sha, field) not in expected:
            raise ValueError("prediction does not match a known clip and component")
        if not isinstance(alias, str) or not re.fullmatch(r"eval-[a-z0-9-]{1,60}", alias):
            raise ValueError("anonymous evaluator alias required")
        key = (alias, sha, field)
        if key in seen:
            raise ValueError("duplicate evaluator clip-component prediction")
        seen.add(key)
        if row["format_version"] != VERSION or row["answer"] not in ("survived", "not_survived", "abstain"):
            raise ValueError("invalid prediction version or answer")
        timestamp(row["ran_at"])
        probability = row["survival_probability"]
        if probability is None:
            if row.get("probability_unavailable_reason") not in ("not_estimated", "not_meaningful"):
                raise ValueError("null probability requires an unavailable reason")
        elif type(probability) not in (float, int) or not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError("probability must be finite, numeric and within zero to one")
        elif "probability_unavailable_reason" in row:
            raise ValueError("numeric probability forbids an unavailable reason")
        codes = row["evidence_codes"]
        if not isinstance(codes, list) or not 1 <= len(codes) <= 3 or any(not isinstance(c, str) for c in codes):
            raise ValueError("invalid evidence codes")
        if len(set(codes)) != len(codes) or not set(codes) <= EVIDENCE:
            raise ValueError("invalid evidence codes")
        if "absent" in codes and len(codes) != 1:
            raise ValueError("absent cannot coexist with other evidence")
        if row["answer"] == "survived" and not set(codes) & (EVIDENCE - {"absent", "conflicting_signals"}):
            raise ValueError("survived requires positive evidence")
        rows.append(row)
    return rows


def validate_decision(db, decision):
    if not isinstance(decision, dict) or set(decision) != DECISION_KEYS or decision["synthetic_demo"] is not True:
        raise ValueError("invalid synthetic adjudication envelope")
    for key in ("response_id", "adjudicator", "protocol_version"):
        if not identifier(decision[key]):
            raise ValueError("invalid adjudication identifier")
    if not isinstance(decision["codebook_version"], str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", decision["codebook_version"]):
        raise ValueError("invalid codebook version")
    if decision["protocol_version"] != VERSION or decision["component"] not in INTENT_FIELDS:
        raise ValueError("invalid adjudication protocol or component")
    if not isinstance(decision["reference_code"], str) or decision["reference_code"] not in INTENT_RECOVERY_CODES:
        raise ValueError("invalid adjudicated reference code")
    if decision["method"] not in ("third_reviewer", "discussion", "pre_agreed_rule"):
        raise ValueError("invalid adjudication method")
    if decision["reason_code"] not in ("resolved_disagreement", "correction"):
        raise ValueError("controlled reason code required")
    timestamp(decision["decided_at"])
    supersedes = decision["supersedes"]
    if supersedes is not None and (not isinstance(supersedes, str) or not re.fullmatch(r"[0-9a-f]{64}", supersedes)):
        raise ValueError("invalid superseded decision digest")
    ids = decision["coding_ids"]
    if not isinstance(ids, list) or len(ids) < 2 or any(not identifier(x) for x in ids) or len(set(ids)) != len(ids):
        raise ValueError("adjudication needs distinct coding IDs")
    rows = [dict(r) for r in db.execute("SELECT * FROM intent_codings WHERE response_id=? AND component=? ORDER BY coding_id", (decision["response_id"], decision["component"]))]
    if set(ids) != {r["coding_id"] for r in rows} or len({r["coder_id"] for r in rows}) < 2:
        raise ValueError("coding IDs do not bind all original independent codes")
    if len({r["code"] for r in rows}) < 2:
        raise ValueError("only a genuine disagreement can be adjudicated")
    for key in ("artifact_sha256", "response_sha256", "record_sha256", "delivery"):
        if len({r[key] for r in rows}) != 1:
            raise ValueError("original code bindings disagree")
    if decision["adjudicator"] in {r["coder_id"] for r in rows}:
        raise ValueError("an original coder cannot adjudicate")
    clip = rows[0]["artifact_sha256"]
    if db.execute("SELECT 1 FROM assignments WHERE rater_id=? AND artifact_sha256=?", (decision["adjudicator"], clip)).fetchone():
        raise ValueError("a viewer of the clip cannot adjudicate")
    if {r["codebook_version"] for r in rows} != {decision["codebook_version"]}:
        raise ValueError("adjudication codebook does not match the original codes")
    decided = datetime.fromisoformat(decision["decided_at"].replace("Z", "+00:00"))
    if any(decided <= datetime.fromisoformat(r["coded_at"].replace("Z", "+00:00")) for r in rows):
        raise ValueError("adjudication must follow every original code")
    if any(r["delivery"] == "not_intended" for r in rows) or decision["reference_code"] == "not_applicable":
        raise ValueError("not-intended units do not need adjudication")
    return {"artifact_sha256": clip, "response_sha256": rows[0]["response_sha256"],
            "record_sha256": rows[0]["record_sha256"], "coding_sha256": hashlib.sha256(canonical(rows)).hexdigest()}


def read_decisions(db, directory):
    entries = {}
    for path in sorted(Path(directory).glob("*.json")) if Path(directory).exists() else []:
        entry = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entry, dict) or set(entry) != {"decision", "bindings"} or hashlib.sha256(canonical(entry)).hexdigest() != path.stem:
            raise ValueError("adjudication receipt was modified")
        if validate_decision(db, entry["decision"]) != entry["bindings"]:
            raise ValueError("adjudication no longer binds its original codes")
        entries[path.stem] = entry
    children = Counter()
    roots = Counter()
    for key, entry in entries.items():
        d = entry["decision"]
        unit = (d["response_id"], d["component"])
        old = d["supersedes"]
        if old is None:
            roots[unit] += 1
        else:
            if old not in entries or old == key:
                raise ValueError("adjudication correction lacks its predecessor")
            prev = entries[old]["decision"]
            if unit != (prev["response_id"], prev["component"]) or d["coding_ids"] != prev["coding_ids"]:
                raise ValueError("correction cannot change its original unit")
            if datetime.fromisoformat(d["decided_at"].replace("Z", "+00:00")) <= datetime.fromisoformat(prev["decided_at"].replace("Z", "+00:00")):
                raise ValueError("correction must follow its predecessor")
            children[old] += 1
    if any(n != 1 for n in roots.values()) or any(n > 1 for n in children.values()):
        raise ValueError("adjudication history forks")
    return entries


def append_decision(db_path, directory, decision):
    """Exclusive-create sidecar receipts; never write the lab database."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / ".append-lock"
    lock.mkdir()  # A concurrent or interrupted writer must be resolved explicitly.
    try:
        with connect_readonly(db_path) as db:
            synthetic_report(db)
            previous = read_decisions(db, directory)
            entry = {"decision": decision, "bindings": validate_decision(db, decision)}
            key = hashlib.sha256(canonical(entry)).hexdigest()
            if key in previous:
                return key
            old = decision["supersedes"]
            unit = (decision["response_id"], decision["component"])
            active = [k for k, e in previous.items() if (e["decision"]["response_id"], e["decision"]["component"]) == unit and k not in {v["decision"]["supersedes"] for v in previous.values()}]
            if (active and active != [old]) or (not active and old is not None):
                raise ValueError("correction must name the current decision")
            if old is not None:
                prev = previous[old]["decision"]
                if datetime.fromisoformat(decision["decided_at"].replace("Z", "+00:00")) <= datetime.fromisoformat(prev["decided_at"].replace("Z", "+00:00")):
                    raise ValueError("correction must follow its predecessor")
                if decision["coding_ids"] != prev["coding_ids"]:
                    raise ValueError("correction cannot change original codes")
            with (directory / (key + ".json")).open("x", encoding="utf-8", newline="\n") as f:
                f.write(canonical(entry).decode() + "\n")
            return key
    finally:
        lock.rmdir()


def reference_cells(db, report, entries):
    """Resolved survival is separate from, and never replaces, raw agreement."""
    mapping = {r["artifact_id"]: r["sha256"] for r in db.execute("SELECT artifact_id,sha256 FROM artifacts")}
    superseded = {e["decision"]["supersedes"] for e in entries.values()}
    active = {(e["decision"]["response_id"], e["decision"]["component"]): e["decision"]["reference_code"] for key, e in entries.items() if key not in superseded}
    groups = defaultdict(list)
    for unit in load_units(db):
        code, status = reference_code(unit["codes"])
        if (unit["response_id"], unit["component"]) in active:
            code, status = active[(unit["response_id"], unit["component"])], "adjudicated"
        groups[(unit["clip"], unit["component"])].append((code, status))
    result = []
    for cell in report["results"]["cells"]:
        value = dict(cell)
        codes = groups[(cell["clip"], cell["component"])]
        eligible = [code for code, _ in codes if code not in (None, "not_applicable")]
        statuses = {status for _, status in codes}
        if cell["delivery"] == "not_intended":
            status = "not_applicable"
        elif statuses & {"uncoded", "single_coded"}:
            status = "incomplete_coding"
        elif "pending_adjudication" in statuses:
            status = "pending_adjudication"
        elif len(eligible) < MIN_RESPONSES:
            status = "insufficient_responses"
        else:
            status = "survived" if eligible.count("recovered") >= math.ceil(2 * len(eligible) / 3) else "not_survived"
        value.update(clip_sha256=mapping[cell["clip"]], raw_survival=cell["survival"], survival=status,
                     adjudicated_responses=sum(s == "adjudicated" for _, s in codes))
        result.append(value)
    return result


def summarize_predictions(cells, predictions):
    lookup = {(r["clip_sha256"], r["field"]): r for r in predictions}
    counts = Counter(); calibration = []; numeric_decisions = []
    for cell in cells:
        counts["cells"] += 1
        if not cell["ambiguity"]["ambiguous"] and cell["survival"] in ("survived", "not_survived"):
            counts["all_settled_unambiguous_cells"] += 1
        row = lookup.get((cell["clip_sha256"], cell["component"]))
        if row is None:
            counts["missing_predictions"] += 1
            continue
        counts["available_predictions"] += 1
        if cell["ambiguity"]["ambiguous"]:
            counts["ambiguous_reference"] += 1
            counts["abstained_on_ambiguous"] += row["answer"] == "abstain"
            continue
        if cell["survival"] not in ("survived", "not_survived"):
            counts["excluded_" + cell["survival"]] += 1
            continue
        counts["settled_reference"] += 1
        counts["human_" + cell["survival"]] += 1
        probability = row["survival_probability"]
        if probability is None:
            counts["probability_" + row["probability_unavailable_reason"]] += 1
        else:
            calibration.append((probability, int(cell["survival"] == "survived")))
        if row["answer"] == "abstain":
            counts["abstained_on_settled"] += 1
            continue
        counts["decisions"] += 1
        error = row["answer"] != cell["survival"]
        counts["errors"] += error
        counts["false_survived"] += error and row["answer"] == "survived"
        counts["false_not_survived"] += error and row["answer"] == "not_survived"
        if probability is not None:
            numeric_decisions.append((probability if row["answer"] == "survived" else 1 - probability, error))
    n = len(calibration)
    ece = 0.0
    for bucket in range(10):
        rows = [(p, y) for p, y in calibration if min(int(p * 10), 9) == bucket]
        if rows:
            ece += len(rows) / n * abs(sum(p for p, _ in rows) / len(rows) - sum(y for _, y in rows) / len(rows))
    return {"counts": dict(sorted(counts.items())),
            "false_survived": {"count": counts["false_survived"], "n": counts["human_not_survived"],
                               "rate": counts["false_survived"] / counts["human_not_survived"] if counts["human_not_survived"] else None,
                               "ci95": wilson_interval(counts["false_survived"], counts["human_not_survived"])},
            "false_not_survived": {"count": counts["false_not_survived"], "n": counts["human_survived"],
                                   "rate": counts["false_not_survived"] / counts["human_survived"] if counts["human_survived"] else None,
                                   "ci95": wilson_interval(counts["false_not_survived"], counts["human_survived"])},
            "calibration": {"eligible": n, "brier": sum((p - y) ** 2 for p, y in calibration) / n if n else None,
                            "ece_10_equal_width_bins": ece if n else None, "status": "synthetic_only" if n else "unavailable"},
            "risk_coverage": [{"threshold": t, "retained": len(rows := [error for conf, error in numeric_decisions if conf >= t]),
                               "risk": sum(rows) / len(rows) if rows else None,
                               "coverage_of_all_settled_unambiguous_cells": len(rows) / counts["all_settled_unambiguous_cells"] if counts["all_settled_unambiguous_cells"] else None}
                              for t in (0, 0.6, 0.8, 0.9)],
            "risk_coverage_note": "Decision probability is p for survived and 1-p for not_survived. Null-probability decisions are never guessed. Missing predictions remain in the settled-reference coverage denominator. False-label rate denominators include abstentions on available settled references; read alongside abstention counts and coverage."}


def compare(db_path, predictions_path, adjudications=None):
    with connect_readonly(db_path) as db:
        report = synthetic_report(db)
        entries = read_decisions(db, adjudications) if adjudications else {}
        cells = reference_cells(db, report, entries)
        expected = {(c["clip_sha256"], c["component"]) for c in cells}
        rows = validate_predictions(json.loads(Path(predictions_path).read_text(encoding="utf-8")), expected)
        grouped = defaultdict(list)
        for row in rows:
            grouped[row["evaluator"]].append(row)
        return {"prototype_version": VERSION, "synthetic_demo": True, "disclaimer": DISCLAIMER,
                "custody_independence_verified": False, "real_commercial_or_research_accuracy": "not_established",
                "inputs": {"database_sha256": digest_file(db_path), "predictions_sha256": digest_file(predictions_path),
                           "response_freeze_sha256": report["inputs"]["response_freeze_sha256"],
                           "raw_codes_sha256": report["inputs"]["codes_sha256"], "adjudication_receipts": sorted(entries)},
                "raw_human_report": report,
                "resolved_reference_cells": [{k: c[k] for k in ("clip_sha256", "component", "raw_survival", "survival", "adjudicated_responses")} for c in cells],
                "evaluators": {alias: {"primary": summarize_predictions([c for c in cells if c["component"] != "tone"], records),
                                       "tone_exploratory": summarize_predictions([c for c in cells if c["component"] == "tone"], records)}
                               for alias, records in sorted(grouped.items())}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic-proposal", action="store_true", required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--adjudications", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    body = compare(args.db, args.predictions, args.adjudications)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(body, f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")
    print("Wrote synthetic proposal report; shared contracts remain unapproved")


if __name__ == "__main__":
    main()
