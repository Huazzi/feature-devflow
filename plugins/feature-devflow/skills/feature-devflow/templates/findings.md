# Findings

Keep entries concise (bullets, not essays). Omit optional subsections when they do not apply. Never paste full raw subagent reports or invent strawman alternatives to fill a table.

## Verified Facts & Repository Rules

- Rules / conventions (paths):
- Entry points, callers, and verified facts (path + what it proves):

## Decision Inputs

Classify per `references/decision-evidence.md` (`business requirement`, `current constraint`, `historical choice`, `verified fact`); list assumptions and unknowns separately below.

| ID | Input & type | Source (file:line, wording) | Applicability / decision or question |
| --- | --- | --- | --- |

- Assumptions / unknowns:

## Module: <name>

### Reuse & Recommendation

| Need | Existing path / primitive (+ caller) | reuse / extend / new | Evidence or reason |
| --- | --- | --- | --- |

- Recommendation & lowest sufficient rung (1–6):
- Gap & remedy (only when adding complexity):
- Not doing / user decisions (`[NEEDS CLARIFICATION: ...]`) / check IDs:
- Essential files:

### State & Failure Requirements (stateful modules only; omit otherwise)

| State / op | Lifetime & loss | Atomicity & source | Timeout / retry | Audit retention | Unknowns |
| --- | --- | --- | --- | --- | --- |

### Candidate Comparison (only when a real trade-off exists or simplest candidate is insufficient; omit if simplest suffices)

| Candidate | Input IDs | Sufficient / insufficient / unknown | Concrete gap or evidence | Remedy & cost |
| --- | --- | --- | --- | --- |

### Public Practice (general technical problems only; omit otherwise)

| Source / project | Mechanism & flow | Fit, limits, demonstrated vs inferred | Source link & evidence role |
| --- | --- | --- | --- |

- Research handoff: `supported` / `provisional` / `blocked` (searched scope & missing check IDs if not supported)

## Design Couplings & Cross-Module Contracts (omit if none)

-

## Technical Check Evidence

| Check ID | Evidence (file, doc, or executed check) | Result & limits | Consequence |
| --- | --- | --- | --- |

## Evidence Check Before Gate 1

- Result: `ready for Gate 1` / `discussion draft (blocking check IDs: ...)`
- Notes (rejections traced to requirements, couplings checked, local repair cost checked, source claims narrowed):

## Evidence Index (compact: ≤ 3 lines per lookup/subagent; no full dumps)

- Role / scope | Queries & sources | Key verified claim & limit:
