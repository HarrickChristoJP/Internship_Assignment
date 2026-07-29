# Part 2 — Debugging an Intermittently Failing Multi-Step Agent

`buggy_pipeline.py` in this folder is a runnable, seeded simulation of the
exact three symptoms in the brief, wired with structured logs (`trace_id`,
`step`), so this walkthrough references real log lines instead of
hypotheticals. Run it: `python3 buggy_pipeline.py`.

## Step 0 — Refuse to treat "intermittent" as one bug

The single biggest mistake here is debugging "the pipeline" as one thing.
**Timeout, malformed output, and silent-wrong-data are three different root
causes living in three different steps**, and they need three different
diagnostic paths. My first move is always to stop guessing and get
per-step visibility before touching any code.

## Step 1 — Get a trace ID and structured, per-step logs

If they don't already exist, this is the first thing I add — not
optional, not step 5. Every request gets a `trace_id` that's threaded
through every step and every log line (`format="... trace=%(trace_id)s
step=%(step)s ..."` in this repo). Without this, "intermittent" failures
are unfalsifiable — you can't correlate a user's bad experience back to
one execution path.

```
trace=89a00bb8 step=2_tool_call | calling shipping_api order_id=ORD-14 (sim_latency=3.84s)
trace=89a00bb8 step=2_tool_call | TIMEOUT after 2.0s (call took 3.84s)
```

## Step 2 — Bucket failures by observable symptom, then pull frequency

Run the pipeline N times (or pull N recent production traces) and bucket:

```
summary: 13 apparent successes, 15 timeouts, 2 malformed-json errors
```

This immediately tells me where to spend time first: **timeouts are the
dominant failure (50%)**, so that's investigated first, not the flashiest
bug.

## Step 3 — Isolate the timeout

- Check: is the timeout at the network layer, the tool/API layer, or an
  arbitrary client-side deadline? In this repo it's `step2_call_external_tool`
  racing a hardcoded `timeout_s=2.0` against variable upstream latency.
- Pull p50/p95/p99 latency for the upstream call specifically (not the
  whole pipeline) — if p95 latency is already close to the timeout, this
  isn't a bug, it's an undersized timeout/SLA mismatch.
- Check for **retry amplification**: does a timeout trigger a blind retry
  that then also times out, doubling load on an already-slow upstream?
  That's a common cause of "sometimes" — it's a feedback loop, not
  randomness.
- Fix candidates, in order of preference: (a) raise timeout to match real
  p99 + margin if the upstream is just slow, (b) add a circuit breaker /
  cached fallback if the upstream is flaky, (c) make the step async so the
  rest of the pipeline doesn't block on it.

## Step 4 — Isolate the malformed output

- Check: is this an LLM step producing free-form text that's supposed to
  be JSON? In this repo, `step3_llm_extract` sometimes wraps JSON in prose
  and truncates it (`"Sure! Here is the summary: {"order_id": ...` with
  no closing brace).
- Pull the **raw, pre-parse model output** for failing traces — not the
  parsed/post-processed version, which is exactly what's missing when
  this fails silently in production. This repo logs it explicitly at
  WARNING level before the parse attempt so it survives even on failure.
- Check if failures cluster around specific inputs (long order histories,
  special characters, particular intents) — that tells you whether it's a
  prompt/schema problem or a rare decoding artifact.
- Fix candidates: (a) use structured output / tool-use / JSON mode instead
  of asking the model to emit JSON in prose, (b) add a schema-validating
  retry (re-ask with "your last output was invalid JSON, return only the
  JSON object") capped at 1-2 retries, (c) add a fallback parser that
  extracts the first `{...}` block if strict `json.loads` fails.

## Step 5 — Isolate the silent-wrong-data case (the hardest one)

This is the dangerous one because there's no exception, no log-level
ERROR by default, no HTTP 5xx — the pipeline returns a clean 200 with
wrong data. Standard error-log grepping will never find this.

- You cannot debug this from error logs. You need **output correctness
  checks that run whether or not the pipeline "succeeded"** — i.e. an
  eval/assertion layer, not exception handling.
- In this repo the bug is a stale-cache merge in `step4_aggregate`: a
  cache-aside layer isn't invalidated, so ~20% of runs silently overwrite
  fresh `eta_days`/`status` with 6-day-old cached values. The only trace
  of it is a WARNING log line I added specifically for this:
  `cache_hit (NOT invalidated) merging stale fields: {...}` — without that
  deliberate log line, this bug is invisible.
- Isolation technique: **golden-output diffing**. Run the same query
  against a known-correct fixture repeatedly and diff every field of the
  output, not just check "did it error." Any field that changes between
  runs without the underlying input changing is a correctness bug, full
  stop — this is how I'd have caught `eta_days` flipping between `3` and
  `9` for the identical `order_id`.
- Once caught, isolate whether it's cache invalidation, a stale
  read-replica, a race between two async writers, or a memoized closure
  holding old data — in this case it's specifically a cache-aside
  read that never checks a freshness/version token before merging.

## Step 6 — Fix, then prove it with a regression test, not a manual re-run

For each of the three, I add the specific test *before* considering it
fixed:
1. Timeout → integration test with an injected slow-upstream mock at
   p99+1s, asserting the pipeline degrades gracefully (fallback / clear
   error) instead of hanging the whole request.
2. Malformed output → unit test feeding the exact truncated-JSON string
   captured above through the parser, asserting the fallback/retry path
   triggers and the pipeline never returns unparsed prose to the user.
3. Silent wrong data → golden-transcript test asserting `eta_days` for a
   fixed `order_id` is byte-identical across N repeated runs with no
   underlying state change — this is the only way to catch a
   correctness regression, since nothing errors.

## Summary — what I'd actually check first, in priority order

1. Trace ID + per-step structured logs (if missing, add this before anything else)
2. Failure-mode frequency breakdown (which of the 3 dominates — don't guess)
3. Timeout: upstream latency percentiles + retry-amplification check
4. Malformed output: raw pre-parse model output on failing traces, clustered by input pattern
5. Silent-wrong-data: golden-output diffing across repeated identical-input runs (only way to catch this — logs alone won't)
