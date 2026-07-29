"""
OPTIMIZED agent pipeline. Same task, same tools, same underlying data.

Four concrete optimizations applied (only #1 and #2 are "required minimum",
#3 and #4 included because they compound in a real multi-step agent):

1. FIELD-PROJECTED TOOL RESULTS (schema-constrained retrieval)
   Instead of returning the entire object graph from every tool, each tool
   returns only the fields relevant to answering the current query. This is
   done at the tool-adapter layer (e.g. a wrapper around the DB/API call),
   not by asking the LLM to "please ignore the irrelevant parts" -- the LLM
   never sees the irrelevant parts at all.

2. PROMPT CACHING FOR STATIC CONTEXT (Anthropic prompt caching)
   The system prompt / tool definitions / policy text is IDENTICAL on every
   call in the agent loop and across users. It's marked as a cache breakpoint
   so it's billed at ~10% cost on cache hits (and doesn't need to be
   re-transmitted/re-processed as fresh tokens each step). This doesn't
   reduce the *first* call's tokens, but collapses cost for steps 2..N of
   the same query and across repeat queries.

3. CONTEXT SUMMARIZATION / SLIDING WINDOW FOR MULTI-STEP HISTORY
   Instead of carrying every prior tool call's raw JSON forward at every
   subsequent step (compounding growth), older steps get collapsed into a
   short structured summary ("step 1: fetched order ORD-14, status=in_transit")
   once they're no longer the active reasoning target.

4. TRIMMED, EXAMPLE-LEAN SYSTEM PROMPT
   10 verbose few-shot examples replaced with a compact decision table.
   Same coverage, ~90% fewer tokens, because the model doesn't need
   prose-narrated examples for policies that fit in a table.
"""

import json

# --- Optimization 4: trimmed system prompt (table > prose few-shots) ---
SYSTEM_PROMPT_LEAN = """You are Acme Corp's support agent. Tools: search_knowledge_base,
get_order_status, get_customer_profile, get_shipping_info, create_support_ticket, send_email,
escalate_to_human, check_refund_eligibility, get_product_catalog, get_inventory_status.
Be concise, polite, and cite the tool result used. Never fabricate data.

Policy table (intent -> action):
| order status        -> get_order_status                                   |
| refund request       -> check_refund_eligibility -> create_support_ticket  |
| shipping complaint    -> get_shipping_info -> offer discount if >5d late    |
| product question      -> get_product_catalog (answer only asked field)    |
| angry / wants human    -> escalate_to_human immediately                     |
| kb question            -> search_knowledge_base (use top-1 result only)     |
| defective item          -> check_refund_eligibility + create_support_ticket + send_email |
| inventory/restock        -> get_inventory_status (region of the customer only) |
"""

# --- Optimization 1: field-projected tool adapters (server-side, not LLM-side) ---
def get_customer_profile_projected(customer_id: str, needed_fields=("name", "loyalty_tier")):
    """Real implementation would SELECT only these columns / JSON fields from
    the DB/API instead of fetching+serializing the whole record."""
    full = {
        "name": "Priya Raman",
        "loyalty_tier": "Gold",
        # ... everything else (address history, full order history, ticket
        # history) exists in the underlying system but is simply never
        # fetched or serialized for this query.
    }
    return {k: full[k] for k in needed_fields if k in full}

def get_order_status_projected(order_id: str):
    return {
        "order_id": order_id,
        "status": "in_transit",
        "last_event": {"event": "in_transit", "ts": "2026-07-23T00:00:00Z"},
        # item-level description/qty omitted -- not needed to answer
        # "where is my order", only pulled if user asks about contents
    }

def check_refund_eligibility_projected(order_id: str):
    return {"order_id": order_id, "eligible": False, "reason": "in_transit_not_delivered"}

# --- Optimization 3: summarized step history instead of raw JSON replay ---
def summarize_step(step_name: str, result: dict) -> str:
    if step_name == "get_order_status":
        return f"order {result['order_id']}: {result['status']}"
    if step_name == "check_refund_eligibility":
        return f"refund eligible={result['eligible']} ({result['reason']})"
    return f"{step_name}: ok"

def build_optimized_context(user_query: str) -> dict:
    order = get_order_status_projected("ORD-14")
    refund = check_refund_eligibility_projected("ORD-14")

    # Optimization 2: system prompt marked separately so it can be a cache
    # breakpoint in the real Anthropic API call (cache_control: {"type": "ephemeral"})
    return {
        "system_cached": SYSTEM_PROMPT_LEAN,          # sent once, cached across steps/turns
        "step_history_summary": [                      # Optimization 3
            summarize_step("get_order_status", order),
            summarize_step("check_refund_eligibility", refund),
        ],
        "current_query": user_query,
    }


if __name__ == "__main__":
    ctx = build_optimized_context("Where is my order ORD-14 and can I get a refund on it?")
    text = json.dumps(ctx, ensure_ascii=False)
    with open("/home/claude/agent-pipeline-assignment/part1_token_optimization/_optimized_prompt.txt", "w") as f:
        f.write(text)
    print("chars:", len(text))
