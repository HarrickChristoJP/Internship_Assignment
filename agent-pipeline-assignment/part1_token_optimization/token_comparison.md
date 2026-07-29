# Part 1 — Token/Cost Optimization: Before / After

## Note on methodology
`tiktoken`'s remote vocab file was blocked by this sandbox's network egress
policy (403 on `openaipublic.blob.core.windows.net`), so token counts below
use the standard **~4 characters/token** approximation (the same rule of
thumb Anthropic and OpenAI both publish for English/JSON-mixed text). Run
`baseline_pipeline.py` / `optimized_pipeline.py` yourself with a local
tokenizer if you want exact counts — the relative delta (the thing that
actually matters for cost) will hold either way.

## Where "100K tokens per query" actually comes from

It's rarely one giant prompt. It's a **multi-step agent loop** (plan → tool
call → tool call → synthesize → respond) where the SAME growing context —
full system prompt + every prior tool result's raw JSON + full conversation
history — gets **re-sent from scratch on every step**. Tokens compound
linearly with step count times context size, not just context size.

### Single-step measurement (this repo)

| | Baseline | Optimized | Reduction |
|---|---|---|---|
| Chars | 62,057 | 1,221 | 98% |
| Approx. tokens | ~15,514 | ~305 | **98%** |

### Extrapolated to a realistic 6-step agent loop

| Step | Baseline (cumulative, tokens re-sent raw) | Optimized (cached system + summarized history) |
|---|---|---|
| 1 | 15,514 | 305 (full, uncached) |
| 2 | 15,514 + Δ ≈ 18,000 | ~150 new + system read from cache |
| 3 | ~21,000 | ~150 new + cache |
| 4 | ~24,000 | ~150 new + cache |
| 5 | ~27,000 | ~150 new + cache |
| 6 | ~30,000 | ~150 new + cache |
| **Total across 6 steps** | **~136,000 tokens billed as fresh input** | **~1,150 tokens fresh + ~5×305 cached (~10% cost each)** |

This is how a 100K-token query happens even when no single call looks huge:
it's the **N× replay of full raw context** across the loop.

## The two (really four) optimizations

| # | Optimization | Mechanism | Where implemented |
|---|---|---|---|
| 1 | **Field-projected tool results** | Tool adapters return only the fields the current query needs (e.g. `order_id, status, last_event` instead of full order + customer + ticket history graphs) — filtering happens server-side, not by asking the LLM to ignore noise it already paid to read | `optimized_pipeline.py`: `get_customer_profile_projected`, `get_order_status_projected`, `check_refund_eligibility_projected` |
| 2 | **Prompt caching for static context** | System prompt + tool schemas are identical across steps/turns → marked as an Anthropic cache breakpoint (`cache_control: {"type": "ephemeral"}`), billed ~90% cheaper on hits and not re-transcoded each step | `optimized_pipeline.py`: `system_cached` field / `SYSTEM_PROMPT_LEAN` |
| 3 | **Summarized step history (sliding window)** | Once a tool result is no longer the active reasoning target, collapse it to a one-line structured summary instead of carrying the raw JSON forward at every subsequent step | `optimized_pipeline.py`: `summarize_step()` |
| 4 | **Trimmed, table-based system prompt** | 10 prose few-shot examples → one policy table. Same coverage, ~90% fewer tokens, because the model doesn't need narrated examples for a lookup-table policy | `SYSTEM_PROMPT_LEAN` vs `SYSTEM_PROMPT_VERBOSE` |

## Quality tradeoffs (be honest about these — this is what an interviewer will probe)

| Optimization | Tradeoff / risk | Mitigation |
|---|---|---|
| Field projection | If the agent needs a field you didn't project (e.g. user follow-up asks about item contents, not just status), you eat a **second round-trip** to re-fetch with a wider projection | Design 2–3 tiered projections per tool (`minimal`, `standard`, `full`) selected by intent classification, not a single fixed shape |
| Prompt caching | Cache invalidates on any edit to the cached prefix (typos in system prompt, mid-conversation tool schema changes) — a bad cache-breakpoint placement gets you 0 benefit silently | Keep the cached block byte-for-byte stable; version it explicitly; test cache-hit rate in staging metrics before trusting the cost model |
| Summarized step history | **Lossy** — if a later step needs a specific number/string buried in a summarized-away tool result, the agent can't recover it and may hallucinate or ask the user again | Summarize only after a step is confirmed "closed" (no more references expected); keep raw result retrievable via a `get_step_detail(step_id)` tool as a fallback rather than deleting it |
| Trimmed system prompt | Removing few-shot examples can regress edge-case handling that the examples implicitly encoded (e.g. tone for angry customers) | Replace narrative coverage with an eval set (10–20 golden transcripts) run in CI before/after any system-prompt edit, not vibes-based review |

**Net**: optimizations 1–3 have negligible quality cost if scoped correctly
(they remove *redundant* re-transmission, not information the model needs
*right now*). Optimization 4 is the one with real regression risk and should
ship with a golden-transcript eval, not just "it looked fine in five tests."
