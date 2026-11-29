# Intent output: unavailable-evidence amendment

November 29, 2026. **Proposal for the existing integration delegates.**
This does not change the agreed annotation contract, activate a comparison,
authorize disclosure or add a new requirement to an existing software card.

## Why a small amendment is needed

The existing [draft v2 output proposal](INTENT_EVALUATOR_OUTPUT_PROPOSAL.md)
requires an evidence code on every prediction. Its codes do not distinguish
unavailable evidence from observed absence or conflicting signals. An evaluator
that cannot verify a component must be able to abstain without inventing either.

## Proposed addition

Add `evidence_unavailable` to the proposed evidence-code vocabulary:

- It is used alone, with `answer: abstain` and no claim of supporting content.
- It means the evaluator lacks enough evidence for that component.
- It does not mean the component was absent, contradicted or not understood.
- It is not combined with `absent`, positive-evidence codes or
  `conflicting_signals`.

Keep the existing seven components, anonymous evaluator aliases and explicit
null-probability handling. Tone remains exploratory. A component that was not
intended remains excluded by the frozen creator-record scope, rather than
counting as a failed communication.

The proposed extra code changes no human response, codebook, frozen report,
existing annotation version or original intent commitment. If adopted, record
a distinct format version before using it in an actual comparison. Do not
silently reinterpret an already frozen file as this format.

## Qualification and decisions

Sponsor has prepared a private seven-field adapter and exercised its request,
identity, freeze and comparison handling with controlled provider responses.
Those tests establish software behavior only. They are not fresh native
evaluations, independent viewer findings or accuracy evidence.

The genuine seven-field evaluator run, original frozen course observations,
separate coding, approved comparison rules and independent evaluator-output
custody remain distinct dependencies. Sponsor owns the evaluator handoff.
Existing scripted demonstrations remain usable with their original labels.

Please record agreement or a specific compatibility issue with this amendment
alongside the outstanding v2 proposal decision. Separate adjudication adoption
remains the decision described in [the prototype review](INTENT_COMPLETION_REVIEW.md).
