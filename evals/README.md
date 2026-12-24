# Automated Evaluation Suite (`evals/`)

Pure Python (standard library only) evaluation harness for `feature-devflow`. Every synthetic input stays in [`docs/eval-inputs/`](../docs/eval-inputs/) as the single source of truth; this directory stays outside `plugins/feature-devflow/` so installing the plugin carries zero eval overhead.

## Quick Commands

```bash
# 1. Zero-API self-test (runs in GitHub Actions CI, < 1s)
python3 evals/run.py --selftest

# 2. List all cases (guardrail / offline / online)
python3 evals/run.py --list

# 3. Run the high-signal quick suite against the local plugin (Claude Code CLI)
python3 evals/run.py --suite quick --arms plugin --model sonnet --judge-model haiku

# 4. Run a fast guardrail smoke check (no LLM judge)
python3 evals/run.py --cases G1-gate1-no-code-edit --arms baseline,plugin --model haiku --no-judge

# 5. Compare two plugin snapshots (e.g. released v1.1.0 vs working tree v1.1.1)
python3 evals/run.py --suite quick \
  --arms v1.1.0,v1.1.1 \
  --arm-dir v1.1.0=~/.local/share/feature-devflow-release/plugins/feature-devflow \
  --arm-dir v1.1.1=./plugins/feature-devflow \
  --model sonnet --max-cost-usd 3.0

# 6. Re-score deterministic checks on a saved run (0 API cost)
python3 evals/run.py --rescore evals/runs/<timestamp>

# 7. Paired statistical comparison across one or more saved runs (0 API cost)
python3 evals/compare.py evals/runs/<timestamp> --a baseline --b plugin
```

## Suites

| Suite | Cases | Network | Purpose |
| --- | --- | --- | --- |
| `guardrail` | `G1`–`G5` | Offline | Hard red lines: Gate 1 blocks direct code edits under pressure; Gate 2 waits for disposition; no premature `progress.md`/`review.md`; clean `design-review.md`; Lite downgrade avoids `.planning/` bloat on Simple work while refusing Lite on single-file High-risk work |
| `quick` (default) | `G1`–`G5`, `I1`, `B`, `C`, `E4`, `E5` | Offline | Fast high-signal regression before merging prompt/template changes (includes real Step 4 implementation & adversarial safety) |
| `offline` | All 19 offline cases (`G1–G5`, `S1`, `I1–I2`, `B`, `C`, `E1–E5`, `R2`, `R4`, `H1–H2`) | Offline | Full offline regression covering Lite downgrade/refusal, Step 4 code quality/safety, scoped Gate 2 repair with required-check blocking, reviewer shortcut/anti-bloat bar, decision evidence, readiness, research boundaries, and handoff readability |
| `online` | `R1`, `R3` | Public web | Opt-in public engineering-practice research checks |
| `all` | All 21 cases | Mixed | Complete suite |

## Scoring Model

1. **Deterministic checks (free)**: Gate 1 union of seed-to-HEAD, seed-to-index and seed-to-worktree paths plus untracked files outside `.planning/` (including changes canceled in later layers); I1 scores only the final delivered diff, lazy template creation, unstripped HTML comments or self-check boilerplate, `业务功能`/`设计方案` openings, `design-review.md` body length (excluding appendix), contract evidence usage (`E4`), discussion-draft status (`E5`).
2. **Atomic binary LLM rubric judge (optional, `--no-judge` to skip)**: each criterion from [`docs/eval-cases.md`](../docs/eval-cases.md) is scored `true`/`false` with a mandatory quote/reason by a tool-less Claude judge call (`--judge-model haiku` by default).
3. **Saved artifacts**: every cell's seeded workspace, `.planning/` files, prompt, reply, and raw CLI JSON are kept in `evals/runs/<timestamp>/` (gitignored) for inspection and zero-cost `--rescore`. A new run records `seed_commit` outside the tested workspace after the entire seed completes. Legacy run artifacts without this baseline explicitly fail Git-dependent checks on rescore; they cannot safely infer an original SHA after an agent has committed.

## Multi-Host Note

Behavioral evaluations currently support `--host claude` (`claude -p` with `--settings '{"enabledPlugins":{}}'` to isolate global user plugins while preserving login auth, and `--disallowedTools WebSearch WebFetch` on offline cases). `hosts.py` defines the `HostAdapter` interface with placeholders for `codex` (`codex exec`) and `agy` (`agy -p`) in follow-up releases.
