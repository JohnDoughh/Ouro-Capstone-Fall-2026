from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .api import serve
from .family4_check import family4_check
from .contracts import validate_manifest
from .fixtures import generate
from .runner import (
    agreement_report, compare_responses, export_annotations, export_intent_responses,
    inspect_native_avc, load_json, run_benchmark, verify_manifest,
)
from .coding import DEFAULT_SHEET_SEED, CodingRefused, import_codes, issue_sheet
from .intent_metrics import (
    DEFAULT_SAMPLES as INTENT_SAMPLES, DEFAULT_SEED as INTENT_SEED, build_intent_report,
    render_intent_report,
)
from .intent_anchors import (
    DEFAULT_CODEBOOK, AnchorRefused, check_coder, load_anchor_set, render_anchor_sheet,
)
from .intent_html import render_intent_html
from .intent_pilot import PILOT_SAMPLES, run_pilot
from .intent_status import intent_status, render_status
from .reveal import DEFAULT_DIR as INTENT_DIR, RevealRefused, reveal
from .store import STUDIES, connect, connect_readonly, ingest, initialize, record_intent_freeze, study_conflict


def _write_bytes(path: Path, content: bytes) -> None:
    with _new_intent_output(path) as output:
        _durable_write(output, content)


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


@contextmanager
def _new_intent_output(path: Path):
    """Reserve a new private file before touching the study database.

    Exclusive creation refuses existing files, directories and symlinks,
    including hard-link aliases of the database or any frozen input. A
    failed operation removes only the file this operation created.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    identity = os.fstat(descriptor)
    try:
        with os.fdopen(descriptor, "wb") as output:
            yield output
    except BaseException:
        try:
            current = path.lstat()
            if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                path.unlink()
        except FileNotFoundError:
            pass
        raise


def _durable_write(output, body: bytes) -> None:
    output.write(body)
    output.flush()
    os.fsync(output.fileno())


def bootstrap_demo(root: Path, db_path: Path, seed: int) -> tuple[Path, Path, int]:
    """Create or verify the deterministic public demo and ingest it idempotently."""
    manifest_path = root / "manifest.json"
    outputs_path = root / "evaluator_outputs.json"
    if manifest_path.exists() and outputs_path.exists():
        verified = verify_manifest(manifest_path)
    else:
        manifest_path, outputs_path = generate(root, seed)
        verified = verify_manifest(manifest_path)
    initialize(db_path)
    count = ingest(db_path, verified["manifest"], manifest_path.parent)
    return manifest_path, outputs_path, count


def _code_commit() -> str:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10,
            cwd=Path(__file__).resolve().parents[1],
        )
    except (OSError, subprocess.SubprocessError):
        return "unrecorded"
    commit = result.stdout.strip()
    return commit if result.returncode == 0 and len(commit) == 40 else "unrecorded"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ouro-eval-lab")
    sub = parser.add_subparsers(dest="command", required=True)
    seed = sub.add_parser("seed")
    seed.add_argument("--root", type=Path, required=True)
    seed.add_argument("--seed", type=int, default=20260825)
    bootstrap = sub.add_parser("bootstrap")
    bootstrap.add_argument("--root", type=Path, required=True)
    bootstrap.add_argument("--db", type=Path, required=True)
    bootstrap.add_argument("--seed", type=int, default=20260825)
    init = sub.add_parser("init-db")
    init.add_argument("--db", type=Path, required=True)
    ingestion = sub.add_parser("ingest")
    ingestion.add_argument("--db", type=Path, required=True)
    ingestion.add_argument("--manifest", type=Path, required=True)
    verification = sub.add_parser("verify")
    verification.add_argument("--manifest", type=Path, required=True)
    benchmark = sub.add_parser("benchmark")
    benchmark.add_argument("--manifest", type=Path, required=True)
    benchmark.add_argument("--outputs", type=Path, required=True)
    benchmark.add_argument("--out", type=Path, required=True)
    compare = sub.add_parser("compare", help="compare saved responses with evaluator outputs by artifact hash")
    compare.add_argument("--manifest", type=Path, required=True)
    compare.add_argument("--outputs", type=Path, required=True)
    compare.add_argument("--responses", type=Path, required=True)
    compare.add_argument("--out", type=Path, required=True)
    family4 = sub.add_parser("family4-check", help="report family 4 reference and timing checks for a frozen Orbit response")
    family4.add_argument("--manifest", type=Path, required=True)
    family4.add_argument("--responses", type=Path, required=True)
    family4.add_argument("--reference", type=Path, required=True, help="the approved reference digest file, e.g. data/public_playable/reference.sha256")
    family4.add_argument("--out", type=Path, required=True)
    export = sub.add_parser("export")
    export.add_argument("--db", type=Path, required=True)
    export.add_argument("--out", type=Path, required=True)
    export.add_argument("--format", choices=["json", "csv"], default="json")
    reveal_cmd = sub.add_parser(
        "reveal", help="verify sealed intent records and load them; refused before export-intent",
    )
    reveal_cmd.add_argument("--db", type=Path, required=True)
    reveal_cmd.add_argument("--records", type=Path, required=True, help="directory of revealed *.intent.json files")
    reveal_cmd.add_argument("--commitments", type=Path, default=INTENT_DIR / "intent_commitments.sha256")
    reveal_cmd.add_argument("--manifest", type=Path, default=INTENT_DIR / "manifest.json")
    export_intent = sub.add_parser(
        "export-intent", help="freeze Stage 1 intent responses before reveal; closes collection",
    )
    export_intent.add_argument("--db", type=Path, required=True)
    export_intent.add_argument("--out", type=Path, required=True)
    export_intent.add_argument("--format", choices=["json", "csv"], default="json")
    sheet_cmd = sub.add_parser(
        "intent-coding-sheet", help="write one coder's blinded Stage 2 coding sheet (CSV); after reveal",
    )
    sheet_cmd.add_argument("--db", type=Path, required=True)
    sheet_cmd.add_argument("--coder", required=True, help="pseudonymous coder ID")
    sheet_cmd.add_argument("--out", type=Path, required=True)
    sheet_cmd.add_argument("--seed", type=int, default=DEFAULT_SHEET_SEED, help="item-order seed (recorded)")
    import_cmd = sub.add_parser(
        "intent-import-codes", help="validate a filled coding sheet and append its codes",
    )
    import_cmd.add_argument("--db", type=Path, required=True)
    import_cmd.add_argument("--coder", required=True, help="pseudonymous coder ID the sheet was issued to")
    import_cmd.add_argument("--codes", type=Path, required=True, help="the filled coding sheet CSV")
    intent_report = sub.add_parser(
        "intent-report", help="write the deterministic intent metrics report (JSON) from coded responses",
    )
    intent_report.add_argument("--db", type=Path, required=True)
    intent_report.add_argument("--out", type=Path, required=True)
    intent_report.add_argument("--seed", type=int, default=INTENT_SEED, help="bootstrap seed (pre-registered)")
    intent_report.add_argument("--samples", type=int, default=INTENT_SAMPLES, help="bootstrap resamples")
    intent_report.add_argument(
        "--code-commit", default=None, help="commit to record; defaults to git HEAD when available",
    )
    intent_report.add_argument("--html", type=Path, help="also write the offline HTML view here")
    pilot = sub.add_parser(
        "intent-pilot", help="run the seeded synthetic intent study end to end; byte-stable report",
    )
    pilot.add_argument("--out", type=Path, required=True, help="report JSON")
    pilot.add_argument("--html", type=Path, help="also write the offline HTML view here")
    pilot.add_argument("--seed", type=int, default=INTENT_SEED)
    pilot.add_argument("--samples", type=int, default=PILOT_SAMPLES, help="bootstrap resamples")
    pilot.add_argument("--workdir", type=Path, help="empty directory to keep the pilot's files and database")
    pilot.add_argument(
        "--expect", type=Path,
        help="file whose first token is the expected report SHA-256; exit 1 on mismatch",
    )
    status_cmd = sub.add_parser(
        "intent-status", help="read-only: show an intent study database's stage and the next command",
    )
    status_cmd.add_argument("--db", type=Path, required=True)
    anchors_cmd = sub.add_parser(
        "intent-anchors", help="verify drift anchors, write a blind anchor sheet, or check a coder against them",
    )
    anchors_cmd.add_argument("action", choices=["verify", "sheet", "check"])
    anchors_cmd.add_argument("--anchors", type=Path, required=True, help="anchor set JSON")
    anchors_cmd.add_argument("--pinned", type=Path, help="file whose first token is the anchor set's SHA-256")
    anchors_cmd.add_argument("--codebook", type=Path, default=DEFAULT_CODEBOOK)
    anchors_cmd.add_argument("--out", type=Path, help="sheet: where to write the blind anchor sheet (CSV)")
    anchors_cmd.add_argument("--codes", type=Path, help="check: one coder's filled anchor sheet (CSV)")
    agreement = sub.add_parser("agreement", help="write an offline aggregate report from a local lab database")
    agreement.add_argument("--db", type=Path, required=True)
    agreement.add_argument("--out", type=Path, required=True)
    native = sub.add_parser("inspect-avc")
    native.add_argument("--manifest", type=Path, required=True)
    native.add_argument("--evaluation", type=Path, required=True)
    native.add_argument("--out", type=Path, required=True)
    server = sub.add_parser("serve")
    server.add_argument("--db", type=Path, required=True)
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8080)
    server.add_argument("--study", choices=STUDIES, default="annotation")
    server.add_argument(
        "--play-limit", type=int, default=2,
        help="intent study only: plays allowed per clip (pre-registered value: 2)",
    )
    args = parser.parse_args(argv)

    if args.command == "seed":
        manifest, outputs = generate(args.root, args.seed)
        print(f"generated {manifest} and {outputs}")
    elif args.command == "bootstrap":
        manifest, outputs, count = bootstrap_demo(args.root, args.db, args.seed)
        print(f"ready: {count} verified artifacts, {manifest}, {outputs}, {args.db}")
    elif args.command == "init-db":
        initialize(args.db)
        print(f"initialized {args.db}")
    elif args.command == "ingest":
        verified = verify_manifest(args.manifest)
        count = ingest(args.db, verified["manifest"], args.manifest.parent)
        print(f"ingested {count} verified artifacts")
    elif args.command == "verify":
        result = verify_manifest(args.manifest)
        print(json.dumps({k: v for k, v in result.items() if k != "manifest"}, indent=2))
    elif args.command == "benchmark":
        report = run_benchmark(args.manifest, args.outputs)
        _write(args.out, json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"wrote {args.out}")
    elif args.command == "compare":
        # Never replace a frozen input or its media through an output alias.
        protected = [args.manifest, args.outputs, args.responses]
        manifest = load_json(args.manifest)
        if isinstance(manifest, dict):
            protected.extend(
                args.manifest.parent / row["relative_path"]
                for row in manifest.get("artifacts", [])
                if isinstance(row, dict) and isinstance(row.get("relative_path"), str)
            )
        for source in protected:
            if args.out.resolve() == source.resolve() or (
                args.out.exists() and source.exists() and args.out.samefile(source)
            ):
                raise ValueError("comparison output must not overwrite an input or media file")
        report = compare_responses(args.manifest, args.outputs, args.responses)
        # LF bytes on every OS so a rerunner's report hash matches.
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
        print(f"wrote {args.out}")
    elif args.command == "family4-check":
        protected = [args.manifest, args.responses, args.reference]
        manifest = load_json(args.manifest)
        if isinstance(manifest, dict):
            protected.extend(
                args.manifest.parent / row["relative_path"]
                for row in manifest.get("artifacts", [])
                if isinstance(row, dict) and isinstance(row.get("relative_path"), str)
            )
        for source in protected:
            if args.out.resolve() == source.resolve() or (
                args.out.exists() and source.exists() and args.out.samefile(source)
            ):
                raise ValueError("family 4 check output must not overwrite an input or media file")
        # Nothing may be added anywhere under the fixture directory, subfolders included.
        if args.out.resolve().is_relative_to(args.manifest.resolve().parent):
            raise ValueError("write the family 4 check report outside the fixture directory")
        report = family4_check(args.manifest, args.responses, args.reference)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_bytes((json.dumps(report, indent=2, sort_keys=True) + "\n").encode())
        print(f"wrote {args.out}")
    elif args.command == "export":
        initialize(args.db)
        with connect(args.db) as db:
            _write(args.out, export_annotations(db, args.format))
        print(f"wrote {args.out}")
    elif args.command == "export-intent":
        if not args.db.is_file():
            parser.error("export-intent requires an existing local lab database")
        try:
            with _new_intent_output(args.out) as output, connect(args.db) as db:
                # Hold the write lock from export to freeze so no response can be
                # accepted after the export query but before collection closes.
                db.execute("BEGIN IMMEDIATE")
                body, count = export_intent_responses(db, args.format)
                if count == 0:
                    parser.error("no intent responses to freeze")
                digest = hashlib.sha256(body).hexdigest()
                _durable_write(output, body)
                freeze = record_intent_freeze(db, digest, args.format, count)
        except OSError as exc:
            parser.error(f"intent output requires a new writable path: {exc.strerror}")
        print(f"froze {count} intent responses to {args.out}")
        print(f"sha256 {digest}  freeze {freeze['freeze_id']}")
        print("intent collection is now closed; record this SHA-256 before any reveal")
    elif args.command == "reveal":
        if not args.db.is_file():
            parser.error("reveal requires an existing local lab database")
        initialize(args.db)
        try:
            with connect(args.db) as db:
                db.execute("BEGIN IMMEDIATE")
                result = reveal(db, args.records, args.commitments, args.manifest)
        except RevealRefused as exc:
            parser.error(str(exc))
        if result["already_revealed"]:
            print(f"already revealed: the same {result['record_count']} intent records; nothing changed")
        else:
            print(f"revealed {result['record_count']} intent records after freeze {result['freeze_sha256']}")
    elif args.command in {"intent-coding-sheet", "intent-import-codes"}:
        if not args.db.is_file():
            parser.error(f"{args.command} requires an existing local lab database")
        try:
            if args.command == "intent-coding-sheet":
                with _new_intent_output(args.out) as output:
                    initialize(args.db)
                    with connect(args.db) as db:
                        db.execute("BEGIN IMMEDIATE")
                        result = issue_sheet(db, args.coder, args.seed)
                        _durable_write(output, result["body"])
            else:
                initialize(args.db)
                with connect(args.db) as db:
                    db.execute("BEGIN IMMEDIATE")
                    result = import_codes(db, args.coder, args.codes.read_bytes())
        except OSError as exc:
            parser.error(f"intent file requires a new writable output or readable input: {exc.strerror}")
        except (CodingRefused, ValueError) as exc:
            parser.error(str(exc))
        if args.command == "intent-coding-sheet":
            state = "rebuilt the recorded" if result["reissued"] else "issued a"
            print(f"{state} sheet of {result['item_count']} items to {args.out}")
            print(f"sha256 {result['sheet_sha256']}  seed {args.seed}")
            print("the sheet holds revealed intent text: give it only to this coder")
        else:
            print(f"imported {result['coded']} codes ({result['unchanged']} already stored, "
                  f"{result['uncoded']} left blank)")
            print(f"sha256 {result['import_sha256']}")
    elif args.command == "intent-report":
        if not args.db.is_file():
            parser.error("intent-report requires an existing local lab database")
        if args.samples < 1:
            parser.error("--samples must be at least 1")
        try:
            with ExitStack() as stack:
                output = stack.enter_context(_new_intent_output(args.out))
                html = stack.enter_context(_new_intent_output(args.html)) if args.html else None
                initialize(args.db)
                with connect(args.db) as db:
                    report = build_intent_report(
                        db, args.seed, args.samples, args.code_commit or _code_commit(),
                    )
                body = render_intent_report(report)
                _durable_write(output, body)
                if html is not None:
                    _durable_write(html, render_intent_html(report))
        except OSError as exc:
            parser.error(f"intent output requires a new writable path: {exc.strerror}")
        except ValueError as exc:
            parser.error(str(exc))
        print(f"wrote {args.out} (synthetic demo; not a research finding)")
        print(f"sha256 {hashlib.sha256(body).hexdigest()}")
        if args.html:
            print(f"wrote {args.html}")
    elif args.command == "intent-pilot":
        if args.samples < 1:
            parser.error("--samples must be at least 1")
        try:
            body = run_pilot(args.seed, args.samples, args.workdir)
            digest = hashlib.sha256(body).hexdigest()
            if args.expect:
                tokens = args.expect.read_text().split() if args.expect.is_file() else []
                expected = tokens[0] if tokens else "(missing)"
                if expected != digest:
                    print(f"pilot report SHA-256 {digest} does not match {expected} in {args.expect}")
                    return 1
            with ExitStack() as stack:
                output = stack.enter_context(_new_intent_output(args.out))
                html = stack.enter_context(_new_intent_output(args.html)) if args.html else None
                _durable_write(output, body)
                if html is not None:
                    _durable_write(html, render_intent_html(json.loads(body)))
        except OSError as exc:
            parser.error(f"intent output requires a new writable path: {exc.strerror}")
        except ValueError as exc:
            parser.error(str(exc))
        print(f"wrote {args.out} (synthetic pilot; not a research finding)")
        print(f"sha256 {digest}")
        if args.html:
            print(f"wrote {args.html}")
        if args.expect:
            print(f"matches {args.expect}")
    elif args.command == "intent-status":
        if not args.db.is_file():
            parser.error(f"no database at {args.db}; ingest the intent manifest to create one")
        # Read-only: a status check must never create tables or take write locks.
        db = sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            print(render_status(intent_status(db, args.db)), end="")
        finally:
            db.close()
    elif args.command == "intent-anchors":
        if args.action == "sheet" and not args.out:
            parser.error("intent-anchors sheet needs --out")
        if args.action == "check" and not args.codes:
            parser.error("intent-anchors check needs --codes")
        try:
            loaded = load_anchor_set(args.anchors, args.codebook, args.pinned)
            result = check_coder(loaded["document"], args.codes.read_bytes()) if args.action == "check" else None
        except AnchorRefused as exc:
            parser.error(str(exc))
        document = loaded["document"]
        print(f"anchor set {document['anchor_set_version']}: {len(document['anchors'])} anchors, "
              f"codebook {document['codebook_version']}")
        print(f"sha256 {loaded['sha256']}  codebook sha256 {loaded['codebook_sha256']}")
        if args.action == "sheet":
            try:
                _write_bytes(args.out, render_anchor_sheet(document))
            except OSError as exc:
                parser.error(f"intent output requires a new writable path: {exc.strerror}")
            print(f"wrote {args.out} (blind: no expected codes; practice data, never pooled with study codes)")
        elif args.action == "check":
            print(f"codes sha256 {result['codes_sha256']}")
            print(f"{result['matching']} of {result['anchors']} anchors match the expected code")
            for row in result["mismatches"]:
                print(f"  {row['anchor_id']}: expected {row['expected']}, coded {row['given']}")
    elif args.command == "agreement":
        if not args.db.is_file():
            parser.error("agreement requires an existing local lab database")
        if args.out.resolve() == args.db.resolve():
            parser.error("agreement output must not overwrite the lab database")
        try:
            with connect_readonly(args.db) as db:
                body = json.dumps(agreement_report(db), indent=2, sort_keys=True) + "\n"
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8", newline="\n") as output:
                output.write(body)
        except FileExistsError:
            parser.error("agreement output requires a new file path")
        print(f"wrote {args.out}")
    elif args.command == "inspect-avc":
        report = inspect_native_avc(args.manifest, args.evaluation)
        _write(args.out, json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"wrote {args.out}")
    elif args.command == "serve":
        if args.play_limit < 1:
            parser.error("--play-limit must be at least 1")
        initialize(args.db)
        with connect(args.db) as db:
            conflict = study_conflict(db, args.study)
            empty = db.execute("SELECT 1 FROM artifacts LIMIT 1").fetchone() is None
        if conflict:
            parser.error(conflict)
        if empty and args.study == "intent":
            # Otherwise every viewer is told "0 of 0" and nothing looks wrong.
            parser.error(
                f"no clips in {args.db}; first run: python -m ouro_eval_lab.cli ingest "
                f"--db {args.db} --manifest data/public_intent/manifest.json"
            )
        serve(args.db, args.host, args.port, args.study, args.play_limit)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
