import os
import re
import subprocess
import tempfile


def _adapt_rules(rules_text):
    """Adapt ap.rules for a tool-calling agent by removing IPython/Executor references."""
    adapted = rules_text

    # SHOULD DO Rule 2.4: replace "Executor's retrieval result"
    adapted = adapted.replace(
        "when Executor's retrieval result is empty",
        "when data retrieval result is empty"
    )

    # SHOULD NOT Rule 1: remove "DO NOT include any programming language (Python)" line
    # sisyphus CAN use Python via bash
    adapted = adapted.replace(
        '1. **DO NOT include any programming language (Python) in your response.** Instead, you should provide a ordered list of steps with concrete description in natural language (English).\n',
        ''
    )

    # SHOULD NOT Rule 2: remove "will be handled by the Executor" reference
    adapted = adapted.replace(
        '2. **DO NOT convert the timestamp to datetime or convert the datetime to timestamp by yourself.** These detailed process will be handled by the Executor.\n',
        '2. **DO NOT convert the timestamp to datetime or convert the datetime to timestamp by yourself.** Use your tools to perform these conversions.\n'
    )

    # SHOULD NOT Rule 4: keep no-visualization rule but remove matplotlib/seaborn reference
    adapted = adapted.replace(
        '4. **DO NOT visualize the data or draw pictures or graphs via Python.** The Executor can only provide text-based results. Never include the `matplotlib` or `seaborn` library in the code.',
        '4. **DO NOT visualize the data or draw pictures or graphs.** Focus on text-based analysis only.'
    )

    # SHOULD NOT Rule 5: remove "Cache in IPython Kernel" — sisyphus uses bash
    adapted = adapted.replace(
        '5. **DO NOT save anything in the local file system.** Cache the intermediate results in the IPython Kernel. Never use the bash command in the code cell.',
        '5. **DO NOT save anything in the local file system.** Keep intermediate results in your reasoning context.'
    )

    return adapted


def build_kiro_prompt(instruction, ap, bp):
    """Assemble a single-string prompt for kiro-cli sisyphus agent.

    Args:
        instruction: The query instruction from query.csv
        ap: Agent prompt module (has ap.rules)
        bp: Basic prompt module (has bp.schema, bp.cand)

    Returns:
        The assembled prompt as a single string.
    """
    adapted_rules = _adapt_rules(ap.rules)

    prompt = f"""You are a DevOps Assistant for root cause analysis in a microservices system. You have access to tools for reading files, running bash commands, and searching text. Use them to analyze telemetry data and identify root causes.

## TELEMETRY SCHEMA

{bp.schema}

## DIAGNOSIS METHODOLOGY

{adapted_rules}

## CANDIDATE ROOT CAUSES

{bp.cand}

## TASK

{instruction}

## OUTPUT FORMAT

Respond with your final answer in this JSON format:

```json
{{
    "1": {{
        "root cause occurrence datetime": "(format: %Y-%m-%d %H:%M:%S)",
        "root cause component": "(from candidate list)",
        "root cause reason": "(from candidate list)"
    }}
}}
```

Include only the elements asked by the issue. If multiple failures, list them in chronological order (e.g., 1, 2, 3, ...).
All root cause components and reasons must be selected from the provided candidates.
Do not reply 'unknown' or 'null' or 'not found'. Be decisive."""

    return prompt


def run_kiro_agent(instruction, ap, bp, logger, timeout=600):
    """Run kiro-cli sisyphus agent on a single RCA query.

    Args:
        instruction: The query instruction from query.csv
        ap: Agent prompt module (has ap.rules)
        bp: Basic prompt module (has bp.schema, bp.cand)
        logger: loguru logger instance
        timeout: Subprocess timeout in seconds

    Returns:
        Tuple of (prediction_string, raw_output_string, prompt_string)
    """
    prompt = build_kiro_prompt(instruction, ap, bp)

    # kiro-cli requires a TTY on stdout; use 'script' as a PTY wrapper.
    tmp = tempfile.NamedTemporaryFile(mode='w', suffix='.md', delete=False, encoding='utf-8')
    try:
        tmp.write(prompt)
        tmp.close()

        result = subprocess.run(
            ['script', '-qc',
             f'kiro-cli chat --no-interactive --trust-all-tools --agent sisyphus < {tmp.name}',
             '/dev/null'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
        )
        output = result.stdout or ""

        # Strip ANSI escape codes
        output = re.sub(r'\x1b(?:\[[0-9;]*[A-Za-z]|\].*?\x07|\[[\?][0-9;]*[A-Za-z])', '', output)

        # Extract JSON prediction
        prediction = _extract_prediction(output)
        return (prediction, output, prompt)

    except subprocess.TimeoutExpired as e:
        partial = e.stdout or ""
        if isinstance(partial, bytes):
            partial = partial.decode('utf-8', errors='replace')
        partial = re.sub(r'\x1b(?:\[[0-9;]*[A-Za-z]|\].*?\x07|\[[\?][0-9;]*[A-Za-z])', '', partial)
        # Try to extract prediction from partial output
        prediction = _extract_prediction(partial)
        if "No prediction" in prediction:
            logger.error(f"kiro-cli timed out after {timeout}s")
            return ("Timeout. No root cause found.", partial, prompt)
        logger.warning(f"kiro-cli timed out after {timeout}s but prediction extracted from partial output")
        return (prediction, partial, prompt)
    except Exception as e:
        logger.error(f"kiro-cli error: {e}")
        return ("Error. No root cause found.", str(e), prompt)
    finally:
        os.unlink(tmp.name)


def _extract_prediction(output):
    """Extract JSON prediction from kiro-cli output."""
    # Try ```json ... ``` block first
    match = re.search(r'```json\s*\n(.*?)\n\s*```', output, re.S)
    if match:
        return match.group(1).strip()

    # Fallback: find last JSON object containing "root cause"
    matches = list(re.finditer(r'\{[^{}]*"root cause[^{}]*\}', output, re.S))
    if matches:
        return matches[-1].group(0).strip()

    # Last resort: find any JSON-like block with nested objects
    matches = list(re.finditer(r'\{[\s\S]*?"root cause[\s\S]*?\}\s*\}', output))
    if matches:
        return matches[-1].group(0).strip()

    return "No prediction extracted from output."
