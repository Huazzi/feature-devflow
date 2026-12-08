# Decision Evidence

Use in Steps 1–3 to classify inputs, compare candidates, and verify reasoning before Gate 1.

## Classify the Inputs

| Type | Meaning | Treatment |
| --- | --- | --- |
| Business requirement | Observable behavior and acceptance criteria | Every candidate must satisfy it; cite source. |
| Current explicit technical constraint | Technology or boundary currently required by user or repo rules | Preserve it; obtain an explicit change before departing. |
| Historical choice | Earlier proposed/approved choice in supplied material | Re-check rationale and fit; past approval is not technical necessity; raise proposed changes at Gate 1. |
| Verified repository fact | Inspected capability, caller, config, or test result | State exact path and what it proves; separate code inspection from runtime verification. |

Keep agent assumptions and unknowns separate. If the user's current request adopts a historical choice as mandatory, treat it as a current constraint; if ambiguous and design-changing, ask a focused clarification while continuing independent work. Absence of an existing implementation never validates a historical choice.

## State Before Storage

For stateful work, establish only the applicable requirements before selecting storage:

- Lifetime and behavior on expiry or state loss (restart, retry, recovery, rejection).
- Operations that must succeed together, their failure scenarios, and the source of that requirement.
- Behavior on timeouts, uncertain results, duplicates, and concurrent requests.
- Audit content and retention, separate from transient operational state.

Mark unspecified behavior as unknown; never turn an implementation convenience into a product guarantee. If storage in one module constrains another, jointly compare coherent combinations before fixing either (or reopen the earlier choice if discovered later). An approved external boundary may constrain comparison; an agent's own provisional choice may not rule out an alternative.

## Compare Candidates

Start at the lowest rung of the 6-rung reuse ladder in `SKILL.md` (Need → Repository → Stdlib/platform → Installed dep → Public practice → Minimal new code) that fits current constraints:

- **Sufficient**: adopt it with supporting evidence in one concise entry. **Do not pad tables with strawman or over-engineered alternatives.** Small adapters or new business methods do not disqualify the underlying simple mechanism.
- **Insufficient**: name the unmet requirement, a concrete failure scenario, and evidence; explain how added complexity closes that gap and what it costs.
- **Unknown**: route via [clarification.md](clarification.md); run available checks and track external requests with completion conditions. Keep the choice provisional—lack of verification never proves inadequacy.

Compare candidates under identical requirements and failure assumptions. Evaluate repairing a defective wrapper/adapter before rejecting the underlying technology. No store or library is a universal default.

## Evidence Check Before Gate 1

Check the actual reasoning, not whether fields look filled:

| Check | If it fails |
| --- | --- |
| Does each rejection trace to a requirement/current constraint + concrete failure, not prior approval alone? | Re-evaluate; keep historical decision as context only. |
| Does one provisional module choice provide the sole reason for another? | Reopen coupled choices and compare coherent combinations. |
| Do sources actually support the selection claim (safety rule vs API capability vs implementation example)? | Narrow the claim or run targeted research; bare links prove nothing. |
| Does a repairable local wrapper defect exclude a whole mechanism without comparing repair cost? | Compare the repair/adapter option under the same criteria. |
| Do candidates actually vary the disputed choice? | Include the relevant simple candidate; avoid variants that silently fix the disputed choice. |
| Does every optional alternative address the same decision with a real trade-off under the same constraints? | Split independent decisions; move constraint-violating options to rejected. One supported recommendation suffices. |
| Are essential facts verified, with actionable checks for remaining gaps? | Run available checks or request specific evidence; follow Implementation readiness in `SKILL.md`. |

Log outcome and open gaps concisely in `findings.md`. Return unsupported choices to Step 2; send genuine business trade-offs to the user. This is an agent quality check, not an extra approval gate.
