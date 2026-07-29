# Agent Pipeline Assignment — Cost, Debugging, Deployment

Submission for the technical assignment covering token/cost optimization,
production debugging methodology, and CI/CD deployment discipline.

```
part1_token_optimization/   baseline vs. optimized agent pipeline + real numbers
part2_debugging/            reproducible buggy pipeline + step-by-step debug walkthrough
part3_cicd/                 sample app + GitHub Actions CI/CD + secrets/rollback plan
```

Everything in this repo is runnable — nothing here is description-only.

---

## Part 1 — Token/Cost Optimization

**Files:** `baseline_pipeline.py`, `optimized_pipeline.py`, `token_comparison.md`

The scenario ("100K input tokens per query") almost never comes from one
giant prompt — it comes from a multi-step agent loop re-sending the *same*
growing raw context (full system prompt + every prior tool call's full JSON
+ conversation history) on every step. I modeled that explicitly rather than
just trimming one prompt.

**What I changed (4 concrete optimizations, 2 required + 2 that compound in
a real multi-step loop):**
1. Field-projected tool results (adapters return only needed fields, not full object graphs)
2. Prompt caching for the static system prompt/tool schema (Anthropic `cache_control: ephemeral`)
3. Summarized step history instead of replaying raw JSON at every step
4. Trimmed, table-based system prompt instead of 10 prose few-shot examples

**Measured result (single step):** ~15,514 → ~305 tokens (~98% reduction).
**Extrapolated across a realistic 6-step agent loop:** ~136,000 → ~1,150
fresh + a handful of cheap cache hits — this is the actual mechanism that
turns a 100K-token query into a low-single-digit-K one.

Full before/after table + honest quality tradeoffs (field projection can
force a second round-trip; caching invalidates silently on prefix edits;
summarization is lossy; trimmed prompts need an eval set, not vibes) are in
`part1_token_optimization/token_comparison.md`.

Run it:
```bash
cd part1_token_optimization
python3 baseline_pipeline.py && python3 optimized_pipeline.py
```
*(Token counts in the doc use a ~4 chars/token approximation — this
sandbox's network blocked tiktoken's remote vocab file. The relative
reduction is what matters and holds regardless of tokenizer.)*

---

## Part 2 — Debugging

**Files:** `buggy_pipeline.py`, `DEBUGGING.md`

I built a small, seeded, reproducible pipeline that actually exhibits all
three symptoms from the brief (timeout / malformed output / silent wrong
data), with structured `trace_id` + `step` logging, so the debugging
walkthrough references real log lines instead of hypothetical advice.

Run it: `python3 part2_debugging/buggy_pipeline.py` — over 30 runs you'll
see roughly `13 successes, 15 timeouts, 2 malformed-json errors` (some
"successes" silently contain stale data — flagged by a `NOT invalidated`
warning log).

**Core argument in `DEBUGGING.md`:** these are three different root causes
in three different steps and need three different diagnostics — treating
"the pipeline is flaky" as one bug is the actual mistake to avoid. Priority
order I'd actually use: (1) trace ID + per-step logs if missing, (2)
frequency breakdown by failure type — don't guess which dominates, (3)
timeout → upstream latency percentiles + check for retry amplification, (4)
malformed output → raw pre-parse model output, clustered by input pattern,
(5) silent-wrong-data → golden-output diffing across repeated identical
inputs, since this is the one failure mode logs alone will never catch.

---

## Part 3 — CI/CD and Deployment

**Files:** `app/`, `tests/`, `.github/workflows/ci-cd.yml`, `Dockerfile`, `SECRETS_AND_ROLLBACK.md`

No repo was attached to the brief, so I scaffolded a minimal sample Flask
app + tests to give the CI/CD pipeline something real to run against
(verified locally: `pytest` 3/3 passing, `ruff check` clean).

**Pipeline (`ci-cd.yml`):**
- `test-and-lint` job: runs on every push to any branch + PRs to `main` —
  installs deps, runs `ruff check`, runs `pytest` with a JUnit report artifact.
- `deploy-staging` job: gated on `needs: test-and-lint` **and**
  `github.ref == 'refs/heads/main'` — only runs after tests pass and only on
  merge to main, never on arbitrary branch pushes. Builds/pushes an
  image tagged by commit SHA (not `latest`, so rollback has a concrete
  target), deploys, then runs a smoke test against `/health` before
  considering the deploy complete.

**Secrets:** OIDC federation to the cloud provider (`id-token: write` +
`role-to-assume`) so there are no long-lived cloud keys stored in GitHub at
all; anything without OIDC support goes in **Environment-scoped** encrypted
secrets (staging secrets separated from production secrets entirely). Full
reasoning in `SECRETS_AND_ROLLBACK.md`.

**Rollback — first 5 minutes:** roll traffic back to the last SHA-tagged
known-good image immediately (don't diagnose first), confirm via the same
health-check curl used in CI, then freeze further prod deploys while
communicating status. Full minute-by-minute plan in
`SECRETS_AND_ROLLBACK.md`.

---

## Why this structure

Each part is built to be *shown*, not just *explained* on the call: real
before/after numbers in Part 1, a pipeline that actually reproduces all
three bugs in Part 2, and a workflow file + passing test run in Part 3. The
tradeoffs sections in each part are deliberately included because the brief
asked for "real technical depth," and depth shows up in acknowledging what
each optimization costs, not just what it saves.
