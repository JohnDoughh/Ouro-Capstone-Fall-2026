# Intent completion: isolated sponsor prototype for review

Prepared November 29, 2026 against combined candidate `3bdcd5c`.
**Not an agreed shared contract. Not activated in the lab. Synthetic only.**

This prepares the two missing software pieces without changing the agreed
study, collecting new judgments, migrating the shared database or replacing
the students' frozen reports. The existing Team C proposals remain unapproved.
The three delegates must decide before anything is adopted as the course
protocol. The original `intent-report` and its pinned pilot are unchanged.

## Prepared implementation

`experiments/intent_completion.py` is an opt-in, source-checkout-only prototype.
No default command imports it, and the CLI requires `--synthetic-proposal`.
The prediction envelope requires `synthetic_demo: true`, explicitly fictional
records, anonymous aliases and the exact clip/component pair. Unknown keys,
duplicate predictions, bad hashes, malformed evidence, boolean/NaN probabilities
and probabilities fabricated from hard answers are rejected. Native delivery
HOLD is never mapped to intent failure.

The proposed comparison reports false-survived and false-not-survived counts,
rates and Wilson intervals, exclusions, missing predictions, abstention,
probability-only Brier/ECE and risk/coverage. Tone is separate and exploratory.
Ambiguous or unsettled references are not scored as correct/incorrect. Null
probabilities remain unavailable. Missing predictions stay in the settled-cell
coverage denominator. Selection uses the probability of the stated decision.
All numeric results remain synthetic and are not an accuracy claim.

Adjudication uses separate, exclusive-create, content-addressed JSON receipts,
not the shared table. A decision binds all original coding IDs and the exact
response, record and clip. The adjudicator cannot be an original coder or a
viewer of that clip. Only genuine disagreements can be decided. A correction
is a new receipt pointing to the previous one; forks, tampered records and
out-of-order decisions are refused. The raw database and raw agreement report
are unchanged. Resolved survival is an additional view, never substituted for
raw agreement.

These receipts detect modification; they are not authenticated signatures.
Deleting an entire sidecar history cannot be detected without an externally
held manifest. The final handoff must preserve receipt hashes independently.
Custody independence, pre-registration and permission to use data cannot be
proved by this software. The prototype reports custody as unverified.

## Reproduce without private data or provider calls

Use Python 3.11 or later, from this source checkout:

```sh
python -m unittest discover -s tests -p test_intent_completion_proposal.py -v
python -m experiments.intent_completion_demo --out ../new-synthetic-proposal
```

The demo creates a fresh fictional pilot, invented predictions and one
invented adjudication. The predictions are not independent evaluator output
and are not represented as having been frozen before the simulated humans.
The report explicitly says custody is unverified. The demo checks that the
legacy pilot hash, original database and raw agreement are unchanged.

## Decisions needed from the existing delegates

1. Review the existing intent-output v2 proposal and identify any incompatible
   field/evidence/null-probability rule. This prototype adds an explicitly
   synthetic envelope; it does not silently amend the approved contracts.
2. Decide whether separate receipt files are an acceptable first adjudication
   implementation, or whether the agreed scope requires a shared table.
   Confirm coder/viewer exclusion, append-only correction and export rules.
3. Record the approved codebook/protocol version before any actual collection.
   Do not reinterpret existing frozen ratings with a new scoring rule.
4. Independently rerun the proposed demonstration and record exactly what was
   checked. The sponsor's automated rehearsal is not that independent signoff.

No new rating round is needed to review the software or reproduce its
synthetic demonstration. No source or completed test evidence for #586 needs
to be resent; only its existing integration gate remains.

## Genuine evaluator comparison remains a separate dependency

The existing native AVC exports carry delivery and modality states, not seven
field-level intent-survival predictions. They cannot honestly populate this
proposal. Sponsor owns any future genuine evaluator-output handoff. The team
must identify the evaluator operator, proposed independent freeze custodian
and permitted data for that handoff; the operator, custodian, viewers and
coders must satisfy the existing proposal's role separation. No person is
appointed by this document, and no disclosure is authorized here.

For December 4, demonstrate the implemented synthetic path and disclose any
unresolved protocol or genuine-data limitation. Do not claim that approval of
this prototype supplies empirical accuracy or completes a real AVC comparison.
