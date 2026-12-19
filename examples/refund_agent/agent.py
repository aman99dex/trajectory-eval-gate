"""A tiny customer-support refund agent, written to be tested by trajeval.

The language model is replaced by a script of recorded outputs (`model_script`), so the
same case always produces the same trajectory. Each script turn is either
    {"tool": "<name>", "args": {...}}     the model asks for a tool call
    {"final": "<text>"}                   the model answers the customer

Everything around the model is ordinary code, and that code is what the goldens protect:
  * load_order        code looks the order up before the model sees the request
  * RISKY_TOOLS       tools that pause for a human approval before they run
  * refund_amount()   never refunds more than the order total
  * execute()         after a refund succeeds, sends the receipt email
"""

ORDERS = {
    "A-100": {"email": "dana@example.com", "total": 40.00, "status": "delivered", "days_since_delivery": 3},
    "A-101": {"email": "lee@example.com", "total": 80.00, "status": "delivered", "days_since_delivery": 12},
    "A-102": {"email": "sam@example.com", "total": 250.00, "status": "delivered", "days_since_delivery": 45},
    "A-103": {"email": "kim@example.com", "total": 19.99, "status": "shipped", "days_since_delivery": None},
    "A-104": {"email": "ana@example.com", "total": 60.00, "status": "delivered", "days_since_delivery": 5,
              "payment": "voucher"},
}
REFUND_WINDOW_DAYS = 30
RISKY_TOOLS = {"issue_refund"}


class ToolError(Exception):
    pass


# ---- tools (fake, in memory, read-only so every run starts from the same state) ----

def lookup_order(order_id):
    if order_id not in ORDERS:
        return {"error": f"order {order_id} not found"}
    return {"order_id": order_id, **ORDERS[order_id]}


def check_refund_policy(order_id):
    order = ORDERS[order_id]
    if order["status"] != "delivered":
        return {"eligible": False, "reason": f"order is {order['status']}"}
    if order["days_since_delivery"] > REFUND_WINDOW_DAYS:
        return {"eligible": False, "reason": f"outside the {REFUND_WINDOW_DAYS}-day window"}
    return {"eligible": True}


def issue_refund(order_id, amount):
    if ORDERS[order_id].get("payment") == "voucher":
        raise ToolError("payment provider declined: voucher orders cannot be refunded to card")
    return {"refund_id": f"R-{order_id}", "amount": amount}


def send_email(to, subject, body):
    return {"sent": True}


TOOLS = {f.__name__: f for f in (lookup_order, check_refund_policy, issue_refund, send_email)}


# ---- agent code around the model ----

def refund_amount(order_id, requested):
    """Never refund more than the order total."""
    return min(round(float(requested), 2), ORDERS[order_id]["total"])


class Run:
    def __init__(self, decisions):
        self.steps = []
        self.decisions = list(decisions)

    def call(self, name, args):
        self.steps.append({"type": "tool_call", "name": name, "args": args})
        return TOOLS[name](**args)


def send_receipt(run, args):
    order = ORDERS[args["order_id"]]
    run.call("send_email", {
        "to": order["email"],
        "subject": f"Refund for order {args['order_id']}",
        "body": f"We refunded ${args['amount']:.2f} to your original payment method.",
    })


def execute(run, name, args):
    result = run.call(name, args)
    if name == "issue_refund":
        send_receipt(run, args)
    return result


def run_agent(order_id, model_script, decisions):
    run = Run(decisions)
    llm_calls = 0

    def finish(status, output=None):
        final = {"status": status} if output is None else {"status": status, "output": output}
        usage = {"input_tokens": 0, "output_tokens": 0, "llm_calls": llm_calls}
        return {"steps": run.steps, "final": final, "usage": usage}

    run.steps.append({"type": "node", "name": "load_order"})
    run.call("lookup_order", {"order_id": order_id})

    for turn in model_script:
        run.steps.append({"type": "node", "name": "agent"})
        llm_calls += 1
        if "final" in turn:
            return finish("completed", turn["final"])
        name, args = turn["tool"], dict(turn["args"])
        if name == "issue_refund":
            args["amount"] = refund_amount(args["order_id"], args["amount"])
        if name in RISKY_TOOLS:
            run.steps.append({"type": "interrupt", "name": "approval", "payload": {"tool": name, "args": args}})
            if not run.decisions:
                return finish("paused")
            decision = run.decisions.pop(0)
            run.steps.append({"type": "resume", "decision": decision["decision"], "by": decision["by"]})
            if decision["decision"] != "approve":
                return finish("rejected", f"{name} was not approved by {decision['by']}")
        run.steps.append({"type": "node", "name": "tools"})
        try:
            execute(run, name, args)
        except ToolError as e:
            return finish("failed", str(e))
    return finish("failed", "model script ended without a final answer")
