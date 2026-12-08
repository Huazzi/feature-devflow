# Clarification Protocol

Use throughout planning to separate user decisions from technical checks, and to write the Gate 1 decision list. Adapted from github/spec-kit.

## Route Open Questions

| Kind | Action |
| --- | --- |
| Business preference or scope trade-off | Explain consequences and ask the user to decide. |
| Technical fact determining whether the approach works | Verify now; keep affected choices provisional until evidence resolves it. |
| Implementation detail or environment check that does not change the approach | Schedule for its later implementation or verification step with a completion condition. |

- Check code, supplied material, public docs, and authorized checks before asking. When external evidence is needed, request the specific contract, sample, or access, state which choice it affects, and continue independent work. An unanswered technical question never becomes a user preference after Step 1.
- When missing upstream evidence blocks a candidate, check what guarantee the application can own using existing interfaces/primitives, compare plausible boundaries under the same failure scenarios, identify the smallest check that could change the choice, keep unverified choices provisional, and draft application-owned contracts and acceptance scenarios independent of the missing fact.
- Track each technical check once in `task_plan.md` (missing evidence, next action & owner/provider, completion condition & due step, affected modules/choices & consequence if false, status + link to `findings.md`). Execute available checks instead of merely listing them; keep evidence in `findings.md` and summarize only decision-relevant blockers in `design-review.md`.
- Close a check only on evidence (if evidence rules out the approach, reopen affected choices and dependents). Gate 1 readiness follows `SKILL.md` (direction approval never closes a technical check; later-stage checks keep their due step without requiring prod integration tests before Gate 1).

## Asking in Step 1

- Rank questions by impact × uncertainty; drop anything the repo or public practice answers.
- Ask at most **5 questions**, one at a time, revealing no later question early:

  ```text
  **Question:** <full sentence ending in ?>
  **Why it matters:** <one sentence on acceptance or shipping stake>
  **Recommended (for a genuine choice):** <proposed answer + 1-2 sentences of reasoning>
  ```

  Add a 2–5 option table only when several plausible answers exist.
- Accept an option letter, "recommended", or free text (one quick disambiguation if unclear, not counting against the cap). Log each answer as `Q -> A` in `task_plan.md` and apply it. Stop once resolved, user stops, or cap is reached.

## Decision List (Gate 1)

Default to a **single recommendation** with evidence, impact/cost, and what needs approval—approving a new store or dependency needs no artificial alternative.

Add an alternative **only** for a real trade-off answering the same decision under the same requirements and constraints (mark unverified alternatives conditional). List constraint-violating candidates as rejected, never as selectable options. Proposals to change a constraint must state the exact change and impact. Split independent decisions instead of bundling unrelated choices into A/B.
