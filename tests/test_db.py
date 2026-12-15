"""ETA, notice and case rules, tested directly against the database layer (no LLM involved)."""
from datetime import datetime

import pytest

import db

NOW = datetime(2026, 12, 15, 9, 0)


@pytest.fixture(autouse=True)
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    db.init_db(now=NOW)


def test_sample_data_loaded_once():
    db.init_db(now=NOW)
    assert len(db.list_customers()) == len(db.CUSTOMERS)


def test_reset_reloads_and_clears_cases():
    db.save_case(db.build_case("TILX 284512", "Customer asked for a status update.", now=NOW))
    db.init_db(reset=True, now=NOW)
    db.save_case(db.build_case("TILX 284512", "Customer asked for a status update.", now=NOW))  # no duplicate


@pytest.mark.parametrize("ref", ["TILX 284512", "tilx284512", "TILX-284512", "284512", "WB-770101", "wb770101"])
def test_car_and_waybill_lookup(ref):
    assert db.find_shipment(ref)["car"] == "TILX 284512"


def test_unknown_and_ambiguous_cars():
    with pytest.raises(db.RailError, match="No shipment"):
        db.find_shipment("ABCX 999999")
    with pytest.raises(db.RailError, match="several cars"):
        db.find_shipment("01")  # ends several car and waybill numbers
    with pytest.raises(db.RailError, match="Give a car number"):
        db.find_shipment("  ")


def test_flood_delays_car_on_train_held_at_the_flood():
    e = db.estimate_eta("TILX 284512", now=NOW)
    assert e["delay_hours"] == 18  # 4 h crew rest + 14 h Red Rock Sub flooding
    assert e["delay"] == "18 hours late"
    assert any("Red Rock Sub flooding" in r for r in e["reasons"])
    assert any("crew rest" in r for r in e["reasons"])
    assert not any("Emporia Sub" in r for r in e["reasons"])  # already past Emporia


def test_bad_ordered_car_misses_flood_but_hits_maintenance():
    e = db.estimate_eta("GATX 118205", now=NOW)
    # Rebooked on the next train: +22 h schedule, flood clears before it leaves, +2 h Emporia maintenance.
    assert e["delay_hours"] == 24
    assert e["reasons"][0].startswith("Car is held")
    assert any("Emporia Sub" in r for r in e["reasons"])
    assert not any("Red Rock" in r for r in e["reasons"])


def test_unaffected_and_delivered_cars():
    assert db.estimate_eta("BNSF 472310", now=NOW)["delay"] == "on time"
    assert db.estimate_eta("TILX 284401", now=NOW)["status"] == "delivered"


def test_cleared_alerts_are_ignored():
    later = datetime(2026, 12, 17, 9, 0)  # both alerts have cleared
    assert db.service_alerts(now=later) == []
    assert len(db.service_alerts(now=NOW)) == 2
    assert db.service_alerts("red rock", now=NOW)[0]["subdivision"] == "Red Rock Sub"


def test_customer_cars_skip_delivered_and_count_late():
    cars = db.customer_cars("gulf coast", now=NOW)
    assert cars["customer"] == "Gulf Coast Polymers"
    assert not any("TILX 284401" in line for line in cars["cars"])
    assert cars["cars_in_transit"] == 4 and cars["cars_late"] == 4
    assert cars["cars"][0] == ("GATX 118205 to Houston, TX (Pearland): held at Kansas City, KS (Argentine); "
                               "planned Wed Dec 16, 3:00 PM, now expected Thu Dec 17, 3:00 PM (24 hours late)")


def test_customer_lookup_errors():
    with pytest.raises(db.RailError, match="No customer"):
        db.resolve_customer("Acme")


def test_notice_written_from_data_to_contact_on_file():
    n = db.build_notice(["TILX 284512", "tilx 284530"], now=NOW)
    assert n["to"] == "logistics@gulfcoastpolymers.example"
    assert n["subject"] == "Service update: 2 of your 2 car(s) delayed"
    assert "Hello Maria Lopez" in n["body"] and "18 hours late" in n["body"]


def test_notice_rules():
    with pytest.raises(db.RailError, match="different customers"):
        db.build_notice(["TILX 284512", "BNSF 472310"], now=NOW)
    with pytest.raises(db.RailError, match="already delivered"):
        db.build_notice(["TILX 284401"], now=NOW)
    with pytest.raises(db.RailError, match="not a valid email"):
        db.build_notice(["TILX 284512"], send_to="maria at gcp", now=NOW)
    assert db.build_notice(["TILX 284512", "TILX 284512"], now=NOW)["cars"] == ["TILX 284512"]


def test_case_priority_from_delay():
    assert db.build_case("GATX 118205", "Car bad-ordered, customer needs it.", now=NOW)["priority"] == "high"
    assert db.build_case("TILX 284512", "Delayed by flooding on Red Rock Sub.", now=NOW)["priority"] == "medium"
    assert db.build_case("TTZX 861004", "Customer asked about arrival.", now=NOW)["priority"] == "low"
    assert db.priority_for(24) == "high" and db.priority_for(8) == "medium" and db.priority_for(7) == "low"


def test_one_open_case_per_car():
    db.save_case(db.build_case("TILX 284512", "Delayed by flooding on Red Rock Sub.", now=NOW))
    with pytest.raises(db.RailError, match="already has open case"):
        db.build_case("TILX 284512", "Delayed by flooding on Red Rock Sub.", now=NOW)
    with pytest.raises(db.RailError, match="Describe the issue"):
        db.build_case("TILX 284530", "late", now=NOW)
