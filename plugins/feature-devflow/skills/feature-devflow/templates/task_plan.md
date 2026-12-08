# Feature Plan

- Feature:
- Plan ID:
- Risk classification: simple | medium | high
- Current step: 1 - Explore and split
- Owner: feature-devflow orchestrator

## User Operations and Expected Results

| # | User operation | Expected result |
| --- | --- | --- |

## Constraints, Non-Goals, and Repository Rules

- Constraints / non-goals:
- Written rules (paths, or `.planning/conventions.md` if none):

## Clarification Log

Record answers as `Q -> A` (date). Unanswered user decisions stay `[NEEDS CLARIFICATION: ...]`.

-

## Technical Checks

Single source of truth for check actions/status (evidence stays in `findings.md`; follow `references/clarification.md`).

| ID | Missing evidence | Next action & owner | Completion condition & due step | Affected modules & consequence if false | Status / findings link |
| --- | --- | --- | --- | --- | --- |

## Modules

Scenarios use Given / When / Then. Risk: `high-risk` or `standard` (sets Step 2 lens count). Verification states follow `references/execution.md` (`pending` / `verified` / `partial` / `failed`; only `verified` is done).

| Module | Responsibility | Risk | Depends on / joint IDs | Acceptance scenarios | Independent verification | Contracts to confirm | Step 2 | Step 4 | Verification |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |

## Approval Gates

| Gate | Decision | Status | User approval |
| --- | --- | --- | --- |
| 1 | Plan approval (module split and plan) | pending | pending |
| 2 | Review disposition | pending | pending |

Record direction approval separately; Gate 1 completes only with implementation readiness (`SKILL.md`).

## Steps

- [ ] 1. Explore and split complete
- [ ] 2. Reuse verified and approach decided for every module
- [ ] 3. Plan written and Gate 1 approved
- [ ] 4. Every module implemented and verified
- [ ] 5. Verification and review complete, Gate 2 approved
- [ ] Final summary delivered

## Notes (material decisions or deviations only)

-
