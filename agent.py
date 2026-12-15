"""BNSF shipment exception agent on AgentCore.

Answers "Where is my car, why is it late, and when will it arrive?", and can notify the customer and open a
case, each only after the user confirms.

LLM_PROVIDER=ollama (default) -> local model via Ollama, no AWS needed
LLM_PROVIDER=bedrock          -> Amazon Bedrock, needs AWS credentials
"""
import itertools
import os
import re
from datetime import datetime

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent, tool
from strands.hooks import (
    AfterModelCallEvent, AfterToolCallEvent, BeforeModelCallEvent, BeforeToolCallEvent, HookProvider,
)

import db

app = BedrockAgentCoreApp()
# Reload the sample data at every start so planned times and alerts are relative to now.
db.init_db(reset=os.getenv("BNSF_RESET_DATA", "1") == "1")


def _safe(fn, *args):
    try:
        return fn(*args)
    except db.RailError as e:
        return {"error": str(e)}


# ---------- Read-only tools ----------

@tool
def find_shipment(car_or_waybill: str) -> dict:
    """Find a shipment by car number or waybill: customer, commodity, origin, destination, status,
    where the car was last seen, and which train it is on.

    Args:
        car_or_waybill: A car number such as "TILX 284512" or a waybill number such as "WB-770101".
    """
    return _safe(db.find_shipment, car_or_waybill)


@tool
def get_car_events(car_or_waybill: str) -> dict:
    """Movement history of a car: every arrival, departure, hold and set-out, oldest first.

    Args:
        car_or_waybill: A car number such as "TILX 284512" or a waybill number.
    """
    return _safe(db.car_events, car_or_waybill)


@tool
def estimate_eta(car_or_waybill: str) -> dict:
    """Planned and revised arrival time of a car, how late it is, and every reason for the delay
    (train delays, service alerts on its route, car holds). Use this for any question about when or why.

    Args:
        car_or_waybill: A car number such as "TILX 284512" or a waybill number.
    """
    return _safe(db.estimate_eta, car_or_waybill)


@tool
def get_service_alerts(subdivision: str = "") -> list | dict:
    """Current service alerts (flooding, maintenance, outages) on the network.

    Args:
        subdivision: Optional subdivision name, e.g. "Red Rock Sub". Leave empty for all alerts.
    """
    return db.service_alerts(subdivision) or {"result": "No active service alerts match."}


@tool
def list_customer_cars(customer: str) -> dict:
    """All cars of a customer that are not delivered yet, each with planned and revised arrival and delay.
    Use this to find which of a customer's cars are affected by a delay.

    Args:
        customer: The customer name, e.g. "Gulf Coast Polymers".
    """
    return _safe(db.customer_cars, customer)


# ---------- Actions: two steps, the second only in a later user message ----------
# The first step returns exactly what will happen; the second only works in a LATER user message.
# So the user always sees the notice or case and confirms before anything is sent or opened.
# This rule is enforced here in code, not just in the prompt.

TURN = 0          # increases with every user message
PENDING = {}      # id -> (turn it was created, details)
_ids = itertools.count(1)


def _pending_from_earlier_turn(key: str) -> tuple[dict | None, str | None]:
    if key not in PENDING:
        return None, "Nothing is waiting for confirmation under that id. Start again from the first step."
    turn, details = PENDING[key]
    if turn == TURN:
        return None, ("The user has not confirmed yet. Show them the draft and ask them to confirm. "
                      "Confirmation is only accepted in their next message.")
    return details, None


def _user_text() -> str:
    """Everything the user typed, lowercased. Tool results and the agent's words are excluded."""
    return " ".join(c["text"] for m in agent.messages if m["role"] == "user"
                    for c in m["content"] if "text" in c).lower()


def check_grounded_recipient(send_to: str) -> None:
    """A different recipient than the customer's contact on file must be one the user typed.
    Small models invent addresses such as customer@example.com."""
    if send_to.strip() and send_to.strip().lower() not in _user_text():
        raise db.RailError(
            "The user never gave that email address. Leave send_to empty to use the customer's contact on file, "
            "or ask the user for the address. Never make up an address.")


def _split_cars(cars: str) -> list[str]:
    return [c.strip() for c in re.split(r"[,;\n]| and ", cars) if c.strip()]


@tool
def prepare_customer_notice(cars: str, send_to: str = "") -> dict:
    """Step 1 of notifying a customer: write a delay notice for one or more of their cars. Nothing is sent yet.
    The notice text, times and reasons are written by the system from the data.
    Show the draft to the user and ask them to confirm. Then call send_customer_notice in the next turn.

    Args:
        cars: Car numbers, comma separated, e.g. "TILX 284512, TILX 284530". All must belong to one customer.
        send_to: Leave empty to use the customer's contact on file. Only set it if the user typed an address.
    """
    try:
        check_grounded_recipient(send_to)
        notice = db.build_notice(_split_cars(cars), send_to)
    except db.RailError as e:
        return {"error": str(e)}
    notice_id = f"N{next(_ids)}"
    PENDING[notice_id] = (TURN, notice)
    return {"notice_id": notice_id, "to": notice["to"], "subject": notice["subject"], "body": notice["body"],
            "status": "NOT SENT YET - show the draft and ask the user to confirm"}


@tool
def send_customer_notice(notice_id: str) -> dict:
    """Step 2: send a notice prepared by prepare_customer_notice. Only call this after the user said yes.

    Args:
        notice_id: The notice_id returned by prepare_customer_notice, e.g. "N1".
    """
    key = notice_id.strip().upper()
    notice, problem = _pending_from_earlier_turn(key)
    if problem:
        return {"error": problem}
    del PENDING[key]
    return db.save_notice(notice)


@tool
def prepare_case(car_or_waybill: str, issue: str) -> dict:
    """Step 1 of opening a customer service case for a car. Nothing is opened yet.
    Priority is set by the system from the delay. Show the case to the user and ask them to confirm.
    Then call open_case in the next turn.

    Args:
        car_or_waybill: The car number or waybill the case is about.
        issue: One or two sentences describing the problem, using only facts from the tools.
    """
    try:
        case = db.build_case(car_or_waybill, issue)
    except db.RailError as e:
        return {"error": str(e)}
    case_id = f"C{next(_ids)}"
    PENDING[case_id] = (TURN, case)
    return {"case_id": case_id, **{k: v for k, v in case.items() if k != "customer_id"},
            "status": "NOT OPENED YET - ask the user to confirm"}


@tool
def open_case(case_id: str) -> dict:
    """Step 2: open a case prepared by prepare_case. Only call this after the user said yes.

    Args:
        case_id: The case_id returned by prepare_case, e.g. "C2".
    """
    key = case_id.strip().upper()
    case, problem = _pending_from_earlier_turn(key)
    if problem:
        return {"error": problem}
    try:
        opened = db.save_case(case)
    except db.RailError as e:
        return {"error": str(e)}
    del PENDING[key]
    return opened


TOOLS = [find_shipment, get_car_events, estimate_eta, get_service_alerts, list_customer_cars,
         prepare_customer_notice, send_customer_notice, prepare_case, open_case]


def system_prompt() -> str:
    now = datetime.now()
    return f"""You are the shipment exceptions assistant for BNSF Railway customer support.
You help support staff find where a customer's railcar is, explain why it is late, give the revised arrival
time, find other affected cars, notify the customer and open a case.

It is now {db.fmt_dt(now)}, {now.year}. All dates in tool results are in {now.year} unless they say otherwise;
never write a year yourself.

{db.catalog()}

Rules:
- Use the tools for all shipment, train, alert and arrival information. Never invent car numbers, trains,
  times, delays, reasons, email addresses or case numbers.
- For "where" questions call find_shipment. For "when" or "why" questions call estimate_eta.
  For "what else is affected" call list_customer_cars. For alerts call get_service_alerts.
- Show car lines, locations, times, delays and reasons exactly as the tools return them. Copy them; never
  reword, combine or calculate them yourself.
- Notifying a customer: when the user asks, call prepare_customer_notice right away (it sends nothing).
  Show the user the recipient, subject and body, and ask "Shall I send it?".
  Only after the user says yes, call send_customer_notice.
- Opening a case: when the user asks, call prepare_case right away (it opens nothing). Show the case and
  priority, and ask "Shall I open it?".
  Only after the user says yes, call open_case and give the case id.
- To confirm, the user only needs to say yes. Never ask the user for a notice id or case id.
- If a tool returns an error, explain it plainly and say what you need.
- For questions unrelated to rail shipments, say briefly that you can only help with shipment questions.
- Keep answers short and clear. Use a short list or table when showing several cars."""


def build_model():
    if os.getenv("LLM_PROVIDER", "ollama") == "bedrock":
        from strands.models import BedrockModel
        return BedrockModel(model_id=os.getenv("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-5-20250929-v1:0"))
    from strands.models.ollama import OllamaModel
    return OllamaModel(
        host=os.getenv("OLLAMA_HOST", "http://localhost:11434"),
        model_id=os.getenv("OLLAMA_MODEL", "qwen2.5:3b"),
        temperature=0.1,                 # steadier tool use
        options={"num_ctx": 16384},      # Ollama defaults to 4096 tokens, which drops the system prompt mid-chat
    )


# ---------- Tracing: records each step of the agent loop ----------

class Tracer(HookProvider):
    """Records each step of the agent loop: model calls and tool calls."""

    def __init__(self):
        self.steps = []

    def log(self, line):
        self.steps.append(line)
        print("[trace]", line, flush=True)

    def register_hooks(self, registry, **kwargs):
        registry.add_callback(BeforeModelCallEvent, lambda e: self.log("LLM call ->"))
        registry.add_callback(AfterModelCallEvent, self.after_model)
        registry.add_callback(BeforeToolCallEvent, self.before_tool)
        registry.add_callback(AfterToolCallEvent, self.after_tool)

    def after_model(self, e):
        if e.stop_response:
            text = " ".join(c["text"] for c in e.stop_response.message["content"] if "text" in c)
            self.log(f"LLM done  <- stop_reason={e.stop_response.stop_reason} text={text[:80]!r}")
        else:
            self.log(f"LLM error <- {e.exception}")

    def before_tool(self, e):
        found = "" if e.selected_tool else "  (UNKNOWN TOOL)"
        self.log(f"TOOL call -> {e.tool_use['name']}({e.tool_use['input']}){found}")

    def after_tool(self, e):
        out = " ".join(c.get("text", "") for c in e.result.get("content", []))
        self.log(f"TOOL done <- {e.tool_use['name']} status={e.result.get('status')} result={out[:160]!r}")


tracer = Tracer()
agent = Agent(model=build_model(), tools=TOOLS, system_prompt=system_prompt(), hooks=[tracer])


@app.entrypoint
def invoke(payload):
    global TURN
    if payload.get("reset"):  # start a new conversation
        agent.messages.clear()
        PENDING.clear()
        return {"result": "New conversation started.", "trace": []}
    TURN += 1
    tracer.steps = []
    agent.system_prompt = system_prompt()  # keeps "now" correct on a long-running server
    result = agent(payload.get("prompt", "Hello"))
    return {"result": str(result), "trace": tracer.steps}


if __name__ == "__main__":
    app.run()  # serves POST /invocations and GET /ping on :8080
