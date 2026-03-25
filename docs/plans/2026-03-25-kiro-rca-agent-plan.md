# Execution Plan: kiro-cli Sisyphus as RCA-Agent in OpenRCA

**Design**: docs/plans/2026-03-25-kiro-rca-agent-design.md

## Step 1: Create kiro prompt builder

**File**: `rca/baseline/rca_agent/kiro_agent.py`

Create a function `build_kiro_prompt(instruction, ap, bp)` that assembles the full-context prompt for sisyphus:
- Includes bp.schema (telemetry directory structure + CSV schemas)
- Includes ap.rules (diagnosis methodology) — adapted to remove IPython/Executor references
- Includes bp.cand (candidate components and reasons)
- Includes the query instruction
- Includes the output JSON format (same as controller.summary)
- Returns the prompt as a single string

Also create `run_kiro_agent(instruction, ap, bp, logger, timeout=600)` that:
- Calls build_kiro_prompt()
- Writes prompt to a temp file (to avoid shell escaping issues with long prompts)
- Invokes: `kiro-cli chat --no-interactive --trust-all-tools --agent sisyphus < prompt_file`
- Captures stdout with subprocess, applies timeout
- Strips ANSI escape codes
- Extracts JSON prediction via regex (```json ... ```)
- Returns (prediction, raw_output, prompt_string)

**Verify**: Unit test — call build_kiro_prompt() with Bank prompts, confirm it contains schema, rules, cand, instruction, output format.

## Step 2: Extend run_agent_standard.py

**File**: `rca/run_agent_standard.py`

Changes:
- Add `--agent` argument (choices: "standard", "kiro", default: "standard")
- In main(), branch on args.agent:
  - "standard": existing RCA_Agent path (unchanged)
  - "kiro": import and call run_kiro_agent()
- For kiro path:
  - No IPython kernel, no RCA_Agent instantiation
  - prediction, raw_output, prompt_str = run_kiro_agent(instruction, ap, bp, logger, args.timeout)
  - Save raw_output as trajectory (.log file instead of .ipynb)
  - Save prompt_str as prompt (.json, same format)
  - Feed prediction into existing evaluate() call
- Tag: use "kiro-sisyphus" as tag when --agent kiro

**Verify**: `python -m rca.run_agent_standard --agent kiro --dataset Bank --start_idx 0 --end_idx 0` runs one query successfully.

## Step 3: Run Bank benchmark

**Command**:
```bash
python -m rca.run_agent_standard --agent kiro --dataset Bank --tag kiro
```

This runs all Bank queries through sisyphus and produces:
- `test/result/Bank/agent-kiro-sisyphus-*.csv` — predictions + scores
- `test/monitor/Bank/agent-kiro-sisyphus-*/` — trajectories + prompts

**Verify**: CSV file exists with predictions and scores for all queries.

## Step 4: Evaluate and compare

**Command**:
```bash
python -m main.evaluate \
    -p test/result/Bank/agent-kiro-sisyphus-*.csv \
    -q dataset/Bank/query.csv \
    -r test/kiro_vs_baseline_Bank.csv
```

Also evaluate the archived baseline:
```bash
python -m main.evaluate \
    -p rca/archive/agent-Bank.csv \
    -q dataset/Bank/query.csv \
    -r test/baseline_Bank.csv
```

Compare the two report CSVs side-by-side (easy/middle/hard accuracy).

**Verify**: Both reports generated. Print comparison table.

## Dependencies

- Steps are sequential: 1 → 2 → 3 → 4
- Step 1 and 2 can be implemented in parallel by the same subagent (same codebase area)
- Step 3 is a long-running benchmark (may take hours depending on query count)
- Step 4 is quick evaluation after step 3 completes

## Files Modified

| File | Action |
|------|--------|
| `rca/baseline/rca_agent/kiro_agent.py` | NEW — prompt builder + kiro runner |
| `rca/run_agent_standard.py` | MODIFY — add --agent flag, kiro branch |

## Files NOT Modified (apple-to-apple guarantee)

| File | Reason |
|------|--------|
| `main/evaluate.py` | Same evaluation for both agents |
| `rca/baseline/rca_agent/prompt/*` | Same prompts consumed by both agents |
| `rca/baseline/rca_agent/controller.py` | Baseline unchanged |
| `rca/baseline/rca_agent/executor.py` | Baseline unchanged |
| `rca/api_router.py` | Not used by kiro path |
