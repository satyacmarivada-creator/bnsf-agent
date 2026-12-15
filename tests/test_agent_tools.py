"""The two-step confirm guard and the recipient grounding check in the agent's tools. No LLM involved."""
import pytest

import agent
import db


@pytest.fixture(autouse=True)
def fresh_state(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db()
    agent.PENDING.clear()
    agent.TURN = 1
    agent.agent.messages.clear()
    say("Notify Gulf Coast Polymers about TILX 284512 and TILX 284530")


def say(text, role="user"):
    agent.agent.messages.append({"role": role, "content": [{"text": text}]})


def sent_count():
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM notices").fetchone()[0]


def test_prepare_sends_nothing():
    n = agent.prepare_customer_notice("TILX 284512, TILX 284530")
    assert n["to"] == "logistics@gulfcoastpolymers.example" and "NOT SENT" in n["status"]
    assert sent_count() == 0


def test_send_in_same_turn_is_refused():
    n = agent.prepare_customer_notice("TILX 284512")
    assert "not confirmed yet" in agent.send_customer_notice(n["notice_id"])["error"]
    assert sent_count() == 0


def test_send_in_next_turn_sends_once():
    n = agent.prepare_customer_notice("TILX 284512 and TILX 284530")
    agent.TURN += 1
    sent = agent.send_customer_notice(n["notice_id"].lower())
    assert sent["status"] == "sent" and sent["notice_id"].startswith("NT-")
    assert "Nothing is waiting" in agent.send_customer_notice(n["notice_id"])["error"]
    assert sent_count() == 1


def test_invented_recipient_is_refused():
    r = agent.prepare_customer_notice("TILX 284512", send_to="customer@example.com")
    assert "never gave that email" in r["error"]


def test_recipient_the_user_typed_is_accepted():
    say("Send it to ops.team@gulfcoastpolymers.example instead")
    r = agent.prepare_customer_notice("TILX 284512", send_to="ops.team@gulfcoastpolymers.example")
    assert r["to"] == "ops.team@gulfcoastpolymers.example"


def test_case_needs_confirmation_in_later_turn():
    c = agent.prepare_case("GATX 118205", "Car bad-ordered at Argentine Yard; customer plant needs it.")
    assert c["priority"] == "high" and "customer_id" not in c
    assert "not confirmed yet" in agent.open_case(c["case_id"])["error"]
    agent.TURN += 1
    opened = agent.open_case(c["case_id"])
    assert opened["status"] == "open" and opened["case_id"].startswith("CS-")


def test_errors_come_back_as_messages():
    assert "No shipment" in agent.find_shipment("ABCX 1")["error"]
    assert "No customer" in agent.list_customer_cars("Acme")["error"]
    assert "Nothing is waiting" in agent.open_case("C99")["error"]
