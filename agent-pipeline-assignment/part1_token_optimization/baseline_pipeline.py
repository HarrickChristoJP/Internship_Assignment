"""
BASELINE (naive) agent pipeline.

Pattern: every step re-sends the ENTIRE conversation history, ALL raw tool
outputs in full, and a long few-shot-heavy system prompt -- on every single
LLM call in the agent loop. This is the #1 cause of ~100K-input-token agents:
it's not one huge prompt, it's the SAME growing context re-sent N times per
query as the agent takes multiple steps (plan -> call tool -> call tool ->
synthesize -> respond).
"""

import json

# --- Simulated "expensive" system prompt: long, verbose, many few-shot examples ---
SYSTEM_PROMPT_VERBOSE = """You are a highly capable autonomous research and support agent for
Acme Corp. You have access to the following tools: search_knowledge_base, get_order_status,
get_customer_profile, get_shipping_info, create_support_ticket, send_email, escalate_to_human,
check_refund_eligibility, get_product_catalog, get_inventory_status. You must always think step
by step before acting. Always be polite, professional, and empathetic. Never make up information.
Always cite the tool result you used. Here are ten examples of ideal behavior:

Example 1: User asks about order status. Agent calls get_order_status, receives full order JSON,
explains status in plain English, offers to help further.
Example 2: User asks for a refund. Agent calls check_refund_eligibility, receives eligibility
JSON, explains policy, if eligible creates a ticket.
Example 3: User complains about late shipping. Agent calls get_shipping_info, receives carrier
tracking JSON, explains delay, offers goodwill discount if severely delayed.
Example 4: User asks a product question. Agent calls get_product_catalog, receives full catalog
entry, answers only the relevant part of the question.
Example 5: User is angry and wants a human. Agent calls escalate_to_human immediately.
Example 6: User asks a knowledge base question. Agent calls search_knowledge_base, receives top
5 articles in full, synthesizes an answer citing the most relevant one.
Example 7: User reports a defective item. Agent calls check_refund_eligibility and
create_support_ticket, then send_email with a confirmation.
Example 8: User asks about inventory / restock. Agent calls get_inventory_status, receives full
warehouse-level JSON across all regions, tells user expected restock date.
Example 9: User asks a multi-part question. Agent calls multiple tools in sequence, keeping the
full JSON of every prior tool call in context for every subsequent step.
Example 10: User says thank you. Agent responds warmly and asks if anything else is needed.

... (imagine ~150 more lines of policy, tone guidance, and edge-case examples) ...
"""

# --- Simulated raw tool outputs (typically over-fetched: full objects, not fields needed) ---
def fake_tool_call(name):
    if name == "get_customer_profile":
        return {
            "customer_id": "CUST-88213",
            "name": "Priya Raman",
            "email": "priya.raman@example.com",
            "phone": "+91-9xxxxxxxxx",
            "address_history": [{"line1": "..." , "line2": "...", "city": "Chennai", "changed_on": d} for d in range(1, 15)],
            "order_history": [{"order_id": f"ORD-{i}", "date": "2026-0{}-01".format((i%9)+1),
                                "items": [{"sku": f"SKU-{j}", "name": "Product " + str(j),
                                           "price": 499 + j, "qty": 1, "description": "A" * 200}
                                          for j in range(5)],
                                "status": "delivered", "total": 2500 + i} for i in range(1, 20)],
            "loyalty_tier": "Gold",
            "support_ticket_history": [{"ticket_id": f"TCK-{i}", "notes": "N" * 300} for i in range(10)],
        }
    if name == "get_order_status":
        return {"order_id": "ORD-14", "status": "in_transit",
                "items": [{"sku": f"SKU-{j}", "name": "Product " + str(j), "price": 499 + j,
                           "qty": 1, "description": "A" * 200} for j in range(5)],
                "timeline": [{"event": e, "ts": "2026-07-2{}T00:00:00Z".format(i), "details": "D"*150}
                             for i, e in enumerate(["placed", "packed", "shipped", "in_transit"])]}
    if name == "search_knowledge_base":
        return [{"title": f"Article {i}", "body": "Lorem ipsum " * 400, "score": 0.9 - i * 0.05}
                for i in range(5)]
    return {}

def build_full_context_prompt(user_query: str) -> str:
    """This is what actually gets sent to the model at EACH step in baseline mode:
    full system prompt + full raw dump of every tool call made so far + full history."""
    customer_profile = fake_tool_call("get_customer_profile")
    order_status = fake_tool_call("get_order_status")
    kb_results = fake_tool_call("search_knowledge_base")

    context = {
        "system": SYSTEM_PROMPT_VERBOSE,
        "customer_profile_full_dump": customer_profile,
        "order_status_full_dump": order_status,
        "kb_results_full_dump": kb_results,
        "conversation_history": [
            {"role": "user", "content": user_query}
        ],
    }
    return json.dumps(context, ensure_ascii=False)


if __name__ == "__main__":
    prompt = build_full_context_prompt("Where is my order ORD-14 and can I get a refund on it?")
    with open("/home/claude/agent-pipeline-assignment/part1_token_optimization/_baseline_prompt.txt", "w") as f:
        f.write(prompt)
    print("chars:", len(prompt))
