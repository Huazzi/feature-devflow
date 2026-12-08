# Dispatch Reference

How to create read-only child agents, scale lenses to real uncertainty, and structure Step 1–2 prompts. Step 5 reviewer lenses and envelopes live in [execution.md](execution.md).

## Creating a Child Agent

Every child agent is read-only. Pass the project root, role, scope (one module or coupled group), relevant classified inputs from `findings.md`, and absolute paths for any reference it must follow.

Roles live in `roles/` beside `SKILL.md`: `explorer.md`, `researcher.md`, `architect.md`, `reviewer.md`.

- **Claude Code**: invoke `feature-devflow-<role>` (or `feature-devflow:feature-devflow-<role>`). Tool allowlists enforce read-only for explorer/researcher/architect; reviewer adds `Bash` (Git/`ocr`) and `Skill` (no-edit stays instruction-enforced).
- **Antigravity (and hosts with dynamic read-only subagents)**: define/invoke a read-only subagent (write tools disabled) for explorer/researcher/architect with the absolute path of `roles/<role>.md`. Enable command execution only for reviewer.
- **Codex / other hosts (or fallback)**: spawn a subagent with the absolute path of `roles/<role>.md` and instruct it to read and follow that file without editing anything.

## Scaling & Short-Circuits

Lens count follows uncertainty, never a fixed quota. Short-circuit redundant dispatches:

- **Small or closed-context scope**: when the relevant workspace has ≤ 5 files or is a self-contained spec/input document with no larger codebase to search, use **at most 1 explorer** in Step 1 (or inspect directly yourself)—never spawn 2–3 explorers to re-read the same small file. For `High risk` tasks, still cover the conventions and test-boundaries lens (via that explorer or your own inspection) and record it in `findings.md`.
- **Blocked discussion draft**: when a module is blocked on missing external contracts and can only yield a provisional discussion draft, skip multi-architect debate and record the blocking technical checks—**except** for `high-risk` modules, keep **1 focused Risk & compatibility architect** (or an explicit threat-boundary pass covering trust boundaries/SSRF, credential & header sanitization, cache/revocation enforcement, and fail-closed error handling) so concrete security defenses stay intact. Still write a provisional `architecture.md` blueprint.
- **Module-level risk**: Steps 1 and 5 follow task class; Step 2 follows each module's own risk (`standard` modules inside a high-risk task use standard counts).

| Situation | Agents |
| --- | --- |
| Step 1, initial probe or small/closed scope (≤ 5 relevant files) | 0–1 explorer to verify class and callers (High risk: still cover conventions/test boundaries); expand to 2–3 only on larger Medium/High-risk codebases. |
| Step 1, whole requirement (larger codebase) | Medium: 2 explorers. High risk: 3 explorers. |
| Step 2, module that reuses or lightly extends existing code | 0–1 explorer (skip if Step 1 verified callers & reuse), 0 architects. |
| Step 2, module with a real design trade-off | 0–1 explorer (skip if Step 1 verified local code/primitives), + 1 researcher for general technical problems, + 2 architects (add risk architect only when the module itself is `high-risk`). |
| Lite Path / Step 5, review | Lite: 1 reviewer. Medium: 2 reviewers. High risk: 3 reviewers (see [execution.md](execution.md)). |

## Step 1: Explorer Lenses

- Entry points and call chain: where the feature touches the system today.
- Similar features and reusable implementations: what earlier work already solves.
- Conventions and test boundaries: written rules, layout, test style, risk areas (joins for high-risk work or when no written rules exist).

For each key user action, ask explorers to trace a current caller of the same or closest behavior from entry point to request, response, and failure handling (or record where they looked and what is missing). For a proposed shared change, identify an existing caller and the compatibility it relies on. Ask for a concise report; log verified facts (not raw dumps) in `findings.md`.

## Step 2: Module Lenses

**Explorer**: ask "what in this repository already does this, and how is it called, configured, and error-handled?" Inventory applicable primitives (TTL cache, lock, rate limiter, queue, scheduler) with one existing caller each. A candidate technology is not a requirement.

**Researcher**: required when introducing new state, storage, locking, concurrency, throttling, or any general technical problem—even when reusing existing infrastructure. Strip private identifiers while keeping protocols, boundaries, deployment limits, and user-interaction requirements. Ask for concrete implementations and firsthand practice solving the behavior, not a defense of a chosen mechanism.

**Research handoff**: log queries, sources (supported claim + limits), and concise excerpts in `findings.md` (never paste full raw reports). Reject generic norms, API names, or bare URL lists as solution discovery—return unanswered choices for targeted search. If direct evidence remains unavailable, hand off an explicitly provisional report separating documented capabilities from inferred combinations, plus technical checks under [clarification.md](clarification.md).

**Architect** lenses (pass explorer/researcher evidence, classified inputs, applicable state/failure requirements, and the absolute path of `references/decision-evidence.md`):

- **Simplest reuse**: check whether the lowest sufficient rung meets requirements; recommend it when sufficient (do not invent alternatives).
- **Maintainable**: readability, extension points, fit with existing layering.
- **Risk & compatibility (`high-risk` modules only)**: security, migration, rollback, concurrency.

Collect explorer/researcher evidence before dispatching architects. Skip architects when there is no genuine design trade-off. Keep advice scoped to the module or coupled group.

### Failure Walkthrough for Material Choices

Ask the architect for the concrete request, failure, or retry most likely to invalidate the recommendation. Before accepting it, trace that scenario from user action to observable result, marking at each step what public practice demonstrates, what an existing repository caller does, and what contract is still assumed.

When several changes are proposed to commit together, interrupt the flow between the changes justifying that boundary: state what remains after a known failure, what the user can do on retry, and whether that guarantee is required or proposed. Cover an unknown commit outcome separately when it changes the answer.

Verify missing links against available code/sources; if outside evidence is still needed, record the specific sample/check and what result would change the choice, keep the choice provisional, record a brief walkthrough in `findings.md`, and carry its decisive step, user-visible consequence, and status into `design-review.md`.
