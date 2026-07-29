"""
A small, runnable simulation of the three failure modes described in the
brief, wired with structured logging so you can see how each one is isolated
in practice. This is intentionally reproducible/deterministic (seeded) so
the debugging walkthrough in DEBUGGING.md can reference exact log lines.

Failure modes injected:
  1. TIMEOUT      - step 2 (external tool call) occasionally hangs past a deadline
  2. MALFORMED    - step 3 (LLM JSON extraction) occasionally returns invalid JSON
  3. SILENT WRONG - step 4 (aggregation) occasionally uses a stale/cached value
                    without erroring -- the pipeline "succeeds" with bad data
"""

import json
import logging
import random
import time
import uuid

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | trace=%(trace_id)s step=%(step)s | %(message)s",
)
logger = logging.getLogger("agent_pipeline")


def log(trace_id, step, msg, level=logging.INFO):
    logger.log(level, msg, extra={"trace_id": trace_id, "step": step})


def step1_plan(trace_id, query):
    log(trace_id, "1_plan", f"query={query!r}")
    return {"intent": "get_order_summary", "order_id": "ORD-14"}


def step2_call_external_tool(trace_id, plan, timeout_s=2.0, rng=random):
    """Simulates an external API call with variable latency."""
    latency = rng.uniform(0.1, 4.0)  # sometimes exceeds timeout_s
    log(trace_id, "2_tool_call", f"calling shipping_api order_id={plan['order_id']} (sim_latency={latency:.2f}s)")
    if latency > timeout_s:
        log(trace_id, "2_tool_call", f"TIMEOUT after {timeout_s}s (call took {latency:.2f}s)", level=logging.ERROR)
        raise TimeoutError(f"shipping_api timed out after {timeout_s}s")
    time.sleep(0.01)  # don't actually sleep the full latency in tests
    return {"order_id": plan["order_id"], "status": "in_transit", "eta_days": 3}


def step3_extract_json_from_llm(trace_id, tool_result, rng=random):
    """Simulates an LLM call whose output is supposed to be strict JSON,
    but the model occasionally wraps it in prose or truncates it."""
    if rng.random() < 0.15:
        raw = f'Sure! Here is the summary: {{"order_id": "{tool_result["order_id"]}", "status": "{tool_result["status"]}"'  # truncated, no closing brace
        log(trace_id, "3_llm_extract", f"raw_output(truncated_preview)={raw[:80]!r}", level=logging.WARNING)
    else:
        raw = json.dumps({"order_id": tool_result["order_id"], "status": tool_result["status"], "eta_days": tool_result["eta_days"]})
        log(trace_id, "3_llm_extract", f"raw_output={raw!r}")

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as e:
        log(trace_id, "3_llm_extract", f"MALFORMED_OUTPUT json_error={e}", level=logging.ERROR)
        raise
    return parsed


_STALE_CACHE = {"ORD-14": {"eta_days": 9, "status": "delayed"}}  # deliberately stale seed data


def step4_aggregate(trace_id, parsed, rng=random):
    """Simulates the classic silent-wrong-data bug: an aggregation step
    reads from a cache-aside layer that isn't invalidated correctly, so it
    sometimes merges in STALE data without any error or exception --
    the pipeline returns HTTP 200 / a clean object, just with wrong values."""
    result = dict(parsed)
    if rng.random() < 0.2:
        stale = _STALE_CACHE.get(result["order_id"])
        if stale:
            log(trace_id, "4_aggregate",
                f"cache_hit (NOT invalidated) merging stale fields: {stale}",
                level=logging.WARNING)
            result.update(stale)  # BUG: overwrites fresh eta_days/status with stale cache
    log(trace_id, "4_aggregate", f"final_result={result}")
    return result


def run_pipeline(query, seed=None):
    trace_id = str(uuid.uuid4())[:8]
    rng = random.Random(seed)
    log(trace_id, "start", f"pipeline invoked")
    plan = step1_plan(trace_id, query)
    tool_result = step2_call_external_tool(trace_id, plan, rng=rng)
    parsed = step3_extract_json_from_llm(trace_id, tool_result, rng=rng)
    final = step4_aggregate(trace_id, parsed, rng=rng)
    log(trace_id, "end", f"pipeline complete result={final}")
    return final


if __name__ == "__main__":
    # Run N times to surface all three failure modes across different seeds
    successes, timeouts, malformed = 0, 0, 0
    for i in range(30):
        try:
            run_pipeline("where is my order ORD-14", seed=i)
            successes += 1
        except TimeoutError:
            timeouts += 1
        except json.JSONDecodeError:
            malformed += 1
    print(f"\nsummary: {successes} apparent successes, {timeouts} timeouts, {malformed} malformed-json errors")
    print("(some 'successes' above silently contain stale/wrong data -- see log lines with 'NOT invalidated')")
