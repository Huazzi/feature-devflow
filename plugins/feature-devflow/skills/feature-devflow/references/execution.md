# Execution, Verification, and Resume Reference

Read this reference before starting **Step 4**, **Lite Path step 3**, or when **resuming** after context compaction or in a new session.

## Resume Protocol

Read `task_plan.md` first (current step, module statuses, open technical checks, gate status), then load only what the active step needs:

- **Step 2**: `Decision Inputs`, `Design Couplings`, `Technical Check Evidence`, upstream modules' `Recommended Approach`, and the active module's section in `findings.md`.
- **Step 3 or Gate 1 pending**: sections 1 and 5 of `design-review.md`, `architecture.md`, and `findings.md` only for modules being revised or whose technical checks are closing.
- **Step 4**: `progress.md`, the active module's section in `architecture.md`, and the applicable repository rules or `.planning/conventions.md`.
- **Step 5 or Gate 2**: `progress.md`, `review.md` (when present), and affected module sections in `architecture.md`.

An `approved` status in `task_plan.md` records progress; it does not authorize writing code by itself. After compaction in the same session, continue without re-asking if the original approval scope remains clear and materially unchanged. In a new session, if the user has not explicitly authorized implementation of the current plan in this turn, summarize the modules, edit scope, and verification in 3–5 lines and ask for confirmation before writing; re-check affected modules and repeat Gate 1 only for material plan changes, not formatting or typo fixes.

## Module Verification States

States in `task_plan.md`: `pending`, `verified`, `partial`, or `failed`; only `verified` counts as done. After every verification run—including runs after Gate 2 fixes—update `progress.md`, then update affected module states:

- Failed required check -> `failed`; incomplete or unavailable required check -> `partial` (unless a failure remains).
- Clear completion marks that depended on invalidated results; restore `verified` only when all required checks for the module pass.
- User approval or accepted residual risk never turns a failed or unavailable required check into a pass.

## Step 4: Implement Module by Module

Take modules in dependency order. For each module (or for the single change in Lite Path, skipping `progress.md` / `architecture.md`):

1. Write an implementation declaration in `progress.md` (applicable rules/`conventions.md`, reference implementation, expected files matching `architecture.md`). Before editing any shared signature, return value, or behavior, grep all callers and include them in the change and verification scope.
2. Implement the smallest complete diff matching the approved plan under the fitting existing responsibility, directory/module and layer, client/shared tooling, error handling, and data or response schemas of the reference implementation:
   - **Anti-bloat**: add no unrequested abstractions, single-implementation wrappers, redundant conversions, unused config switches, or "for later" hooks; prefer deletion over addition and keep values in the platform/project's native form.
   - **Never cut**: trust-boundary validation, data-loss error handling, security checks, compatibility guarantees, and explicit user/plan requirements.
   - **Tests & `shortcut:`**: leave at least one focused test for any new or modified non-trivial logic (branches, loops, parsers, state/concurrency, money, or security). Mark any deliberate simplification with a known ceiling using `shortcut: <limit>, <when to upgrade>` (optionally mirror it in `progress.md`).
3. Run the module's acceptance scenarios and update its verification state before starting the next module.

Log file-map changes under Deviations in `progress.md`. On plan-vs-code conflict, state the impact, return to Step 2 for that module, and re-run Gate 1 when material. Done when every module is `verified` and changed files match declarations or are logged.

## Step 5: Verify and Review

1. Run module success, boundary, and failure scenarios, then the cross-module main flow.
2. Build or type-check all test sources (when the stack supports it) so no broken references to replaced code remain, then run related tests.
3. Dispatch read-only reviewers (`roles/reviewer.md`, per [dispatch.md](dispatch.md)):
   - **Lenses**: correctness and regression; architecture, conventions, and unneeded complexity; tests, security, and migration (third lens joins for high-risk tasks; medium covers it inside the first two; Lite Path uses 1 reviewer combining all lenses).
   - **Reviewer envelope**: project root; review lens (as emphasis, not exclusion); target selector (`workspace`, commit hash, or `from`/`to` refs); approved plan (`architecture.md`, `design-review.md`, or the Lite summary), repository rules or `conventions.md`, and verification already run; optional background, repeatable diff command, or diff artifact. Leave file selection and exclusions to the reviewer unless the user narrowed scope.
4. Consolidate scope source, reviewed paths, exclusions, fallback limits, and verification gaps in `review.md` (in Lite Path, summarize directly in your reply).

Update states per [Module Verification States](#module-verification-states). Done when all required module, cross-module, and regression checks pass with recorded evidence and `review.md` holds reviewer reports. Failed or partial results may still enter Gate 2 for repair decisions.

### Gate 2: Review Disposition

Present findings with severity, confidence, impact if skipped, and proposed disposition. Make review-driven changes only after explicit user approval, and log actions in `review.md` and `progress.md`.

## Completion

Apply approved Gate 2 fixes and rerun affected module, cross-module, and regression checks. Run a focused incremental re-review on the fix diff when fixes materially alter public interfaces, shared contracts, concurrency/state logic, or security-sensitive paths.

Mark `task_plan.md` complete only when Gate 2 is approved, agreed actions are done, and every module is `verified` on the final implementation. Otherwise keep incomplete and continue approved repairs or report blockers and remaining work. Deliver a concise summary of changes, verification results, open items, any `shortcut:` markers, accepted risks, and completion status.
