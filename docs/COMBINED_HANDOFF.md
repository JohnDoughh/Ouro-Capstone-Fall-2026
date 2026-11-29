# Combined lab integration candidate

Prepared November 29, 2026. This candidate combines the Team C safe integration,
Team A family-4 checks, and the Team B agreement changes and showcase credits.
It is a review candidate, not an approved release or evidence of AVC accuracy.

## Reproduce the public workflow

Use Python 3.11 or later and Node 22 or later. Start from a clean checkout and
record the commit, Python, Node and SQLite versions. Use fresh output paths.

```sh
make check
node --test tests/web_lab_state.test.cjs
make bootstrap
make benchmark
python -m ouro_eval_lab.cli verify --manifest data/fixtures/manifest.json
python scripts/build_dropout_agreement_report.py --out data/exports/dropout-agreement.json
```

`make check` verifies the public visual, audio and intent media, runs the Python
regressions, reproduces the intent pilot and checks its frozen anchors. The
Node suite exercises browser state with a test harness; it is not real-browser
playback. Follow `docs/TEAM_C_OPERATOR_GUIDE.md` for the separate live intent
collection, freeze, reveal and independent-coding workflow. Follow
`docs/INDEPENDENT_RERUN.md` for the frozen visual comparison and family-4 report.
Do not commit or redistribute the private response export used by those checks.

Before accepting the candidate, run the benchmark twice from freshly generated
fixtures and compare the reports byte for byte. Preserve raw judgments and
record any runtime-dependent SQLite-file hash differences separately from
semantic result differences. Never rerate a frozen response to repair a hash.

## Integration gates

- PR #43 remains draft until all three integration delegates approve the current
  contracts and Team A records the named independent verification for #870.
- Team A #814 still needs its teammate verification recorded on the card.
- The observation owner must resolve the restricted-sharing requirement on #411.
- The Product Owner owns the final merge and card decisions after these gates.

## What this proves and does not prove

The lab has visual, audio and intent paths in the same code version. They use
separate approved examples and study protocols. There is no claim that a single
video has received an independently validated combined AVC grade. The intent
pilot and public audio evaluator outputs are explicitly synthetic. Agreement
with simulated outputs is not detection accuracy.

The native AVC inspector can validate existing private export packages locally.
Keep them outside this repository. Preserve native HOLD results, incomplete
coverage and unavailable probability; do not convert them into PASS or measured
accuracy. No provider calls, production connection or disclosure is required
for these offline checks. Real evaluator-data release and blinded student
comparison remain separately gated.
