# Design: kiro-cli Sisyphus as RCA-Agent in OpenRCA

**Date**: 2026-03-25
**Author**: penghuo
**Status**: Approved

## Goal

Benchmark kiro-cli (sisyphus agent, Claude Opus 4.6 1M) as an RCA-agent in OpenRCA.
Apple-to-apple comparison with the existing RCA-agent baseline.
Start with Bank dataset.

## Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Agent | sisyphus (as-is) | Test raw RCA ability of general-purpose agent |
| Model | Claude Opus 4.6 1M | sisyphus default |
| Prompt level | Full-context (schema + methodology + candidates) | Apple-to-apple with baseline |
| Dataset | Bank first | Fast iteration, expand later |
| Output | Scores + trajectory logs | Full observability |

## Architecture

Extend `rca/run_agent_standard.py` with `--agent kiro` flag. Same harness, same eval, different backend.

### Baseline Flow (existing)
```
query.csv → RCA_Agent(controller+executor) → IPython code-gen → prediction → evaluate()
```

### Kiro Flow (new)
```
query.csv → build_kiro_prompt() → subprocess(kiro-cli --no-interactive --agent sisyphus) → parse output → prediction → evaluate()
```

### What's the Same (apple-to-apple)
- Same query iteration from query.csv
- Same prompt content: bp.schema + ap.rules + bp.cand + query instruction + output format
- Same evaluation via main.evaluate.evaluate()
- Same CSV output format
- Same timeout (600s)

### What's Different (the variable under test)
- Agent architecture: tool-calling (bash, fs_read, grep, code) vs code-gen (IPython kernel)
- Reasoning: single unified agent vs two-level controller-executor
- Data access: sisyphus reads files via tools vs executor generates pandas code

## Prompt Construction

The kiro prompt assembles the same information the baseline gets, adapted for a tool-calling agent:

```
You are a DevOps Assistant for root cause analysis.

## TELEMETRY SCHEMA
{bp.schema}

## DIAGNOSIS METHODOLOGY
{ap.rules}
(adapted: remove IPython/Executor references, reframe for tool-calling agent)

## CANDIDATE ROOT CAUSES
{bp.cand}

## TASK
{query instruction from query.csv}

## OUTPUT FORMAT
Respond with a JSON block containing your root cause analysis...
{same JSON format as controller.summary}
```

Key adaptations from baseline prompt:
- Remove references to "Executor", "IPython Kernel", "code cells"
- Replace "instruct Executor to write Python code" with "use your tools to read and analyze data"
- Keep all diagnosis rules intact (preprocess → anomaly detection → fault identification → root cause localization)
- Keep all DO/DON'T rules that are methodology-related
- Remove DO/DON'T rules that are IPython-specific (matplotlib, file I/O, etc.)

## Trajectory Capture

- Save full kiro-cli stdout per query to `test/monitor/{dataset}/agent-kiro-sisyphus/{uid}/trajectory/{uuid}.log`
- Strip ANSI escape codes from output

## Implementation Scope

1. Add `--agent` arg to `run_agent_standard.py` (default: "standard")
2. Add `run_kiro_agent()` function that:
   - Builds the prompt from bp.schema + ap.rules + bp.cand + instruction
   - Invokes kiro-cli via subprocess with timeout
   - Parses JSON prediction from stdout
   - Returns (prediction, trajectory_text, prompt_text)
3. In main loop, branch on `args.agent`:
   - "standard" → existing RCA_Agent path
   - "kiro" → run_kiro_agent() path
4. Trajectory saving: .log file instead of .ipynb for kiro
5. Prompt saving: same .json format
