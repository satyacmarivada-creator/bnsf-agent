"""BNSF shipment exceptions: SQLite storage, sample network data and the rules for ETAs, notices and cases.

All data here is fictional sample data for a demo. Times are stored as ISO strings and formatted in code,
so the model never does date or time arithmetic.
"""
import os
import random
import re
import sqlite3
import string
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(os.getenv("BNSF_DB", Path(__file__).parent / "data" / "bnsf.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    id             INTEGER PRIMARY KEY,
    name           TEXT NOT NULL,
    contact_name   TEXT NOT NULL,
    contact_email  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trains (
    id                   INTEGER PRIMARY KEY,
    symbol               TEXT NOT NULL UNIQUE,     -- e.g. M-KCKHOU
    origin               TEXT NOT NULL,
    destination          TEXT NOT NULL,
    route                TEXT NOT NULL,            -- subdivisions in order, comma separated
    scheduled_departure  TEXT NOT NULL,
    scheduled_arrival    TEXT NOT NULL,
    status               TEXT NOT NULL,            -- scheduled, en route, arrived
    current_location     TEXT NOT NULL DEFAULT '',
    current_sub          TEXT NOT NULL DEFAULT '', -- subdivision the train is on or about to enter
    delay_hours          INTEGER NOT NULL DEFAULT 0,  -- delay not caused by a service alert
    delay_reason         TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS shipments (
    id             INTEGER PRIMARY KEY,
    waybill        TEXT NOT NULL UNIQUE,
    car            TEXT NOT NULL UNIQUE,      -- reporting mark and number, e.g. TILX 284512
    customer_id    INTEGER NOT NULL REFERENCES customers(id),
    commodity      TEXT NOT NULL,
    origin         TEXT NOT NULL,
    destination    TEXT NOT NULL,
    train_id       INTEGER REFERENCES trains(id),
    planned_eta    TEXT NOT NULL,             -- arrival promised to the customer
    status         TEXT NOT NULL,             -- in transit, held, delivered
    hold_reason    TEXT NOT NULL DEFAULT '',
    hold_until     TEXT,
    delivered_at   TEXT
);
CREATE TABLE IF NOT EXISTS car_events (
    id        INTEGER PRIMARY KEY,
    car       TEXT NOT NULL,
    at        TEXT NOT NULL,
    location  TEXT NOT NULL,
    event     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS service_alerts (
    id              INTEGER PRIMARY KEY,
    subdivision     TEXT NOT NULL,
    kind            TEXT NOT NULL,     -- flooding, maintenance, ...
    description     TEXT NOT NULL,
    started         TEXT NOT NULL,
    expected_clear  TEXT NOT NULL,
    delay_hours     INTEGER NOT NULL   -- expected delay for a train that runs through it
);
CREATE TABLE IF NOT EXISTS notices (
    id          INTEGER PRIMARY KEY,
    code        TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    send_to     TEXT NOT NULL,
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    sent_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE TABLE IF NOT EXISTS cases (
    id          INTEGER PRIMARY KEY,
    code        TEXT NOT NULL UNIQUE,
    car         TEXT NOT NULL,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    priority    TEXT NOT NULL,
    issue       TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open',
    opened_at   TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
"""

CUSTOMERS = [
    ("Gulf Coast Polymers", "Maria Lopez", "logistics@gulfcoastpolymers.example"),
    ("Prairie Grain Cooperative", "Sam Becker", "shipping@prairiegrain.example"),
    ("Desert Sun Builders Supply", "Ken Watanabe", "receiving@desertsunbuilders.example"),
]

# Hours are relative to when the data is loaded, so the demo always looks current.
# (symbol, origin, destination, route, dep_h, arr_h, status, location, current_sub, delay_h, delay_reason)
TRAINS = [
    ("M-GALKCK", "Galesburg, IL", "Kansas City, KS (Argentine)", "Marceline Sub",
     -36, -14, "arrived", "Kansas City, KS (Argentine)", "", 0, ""),
    ("M-KCKHOU", "Kansas City, KS (Argentine)", "Houston, TX (Pearland)",
     "Emporia Sub, Red Rock Sub, Fort Worth Sub, Houston Sub",
     -8, 30, "en route", "Arkansas City, KS", "Red Rock Sub", 4, "crew rest at Emporia, KS"),
    ("M-KCKHO2", "Kansas City, KS (Argentine)", "Houston, TX (Pearland)",
     "Emporia Sub, Red Rock Sub, Fort Worth Sub, Houston Sub",
     14, 52, "scheduled", "Kansas City, KS (Argentine)", "Emporia Sub", 0, ""),
    ("M-KCKPHX", "Kansas City, KS (Argentine)", "Phoenix, AZ",
     "Emporia Sub, Panhandle Sub, Gallup Sub, Phoenix Sub",
     2, 46, "scheduled", "Kansas City, KS (Argentine)", "Emporia Sub", 0, ""),
    ("G-LINAMA", "Lincoln, NE", "Amarillo, TX", "Hastings Sub, Panhandle Sub",
     -10, 20, "en route", "McCook, NE", "Hastings Sub", 0, ""),
]

# (subdivision, kind, description, started_h, clear_h, delay_h)
ALERTS = [
    ("Red Rock Sub", "flooding",
     "High water over the main track near Perry, OK. Track out of service; trains held at Arkansas City, KS.",
     -10, 12, 14),
    ("Emporia Sub", "maintenance",
     "Scheduled rail replacement between Ottawa and Emporia, KS. Single-track operation.",
     -4, 20, 2),
]

# (waybill, car, customer index, commodity, origin, destination, train symbol, planned_eta_h,
#  status, hold_reason, hold_until_h, delivered_h, story)
SHIPMENTS = [
    ("WB-770101", "TILX 284512", 0, "Polyethylene pellets (covered hopper)", "Galesburg, IL",
     "Houston, TX (Pearland)", "M-KCKHOU", 30, "in transit", "", None, None, "on_kckhou"),
    ("WB-770102", "TILX 284530", 0, "Polyethylene pellets (covered hopper)", "Galesburg, IL",
     "Houston, TX (Pearland)", "M-KCKHOU", 30, "in transit", "", None, None, "on_kckhou"),
    ("WB-770103", "GATX 118205", 0, "Polypropylene pellets (covered hopper)", "Galesburg, IL",
     "Houston, TX (Pearland)", "M-KCKHO2", 30, "held",
     "bad-ordered at Argentine Yard: brake defect found on inspection", 6, None, "bad_order"),
    ("WB-770104", "UTLX 902233", 0, "Polyethylene pellets (covered hopper)", "Kansas City, KS (Argentine)",
     "Phoenix, AZ", "M-KCKPHX", 46, "in transit", "", None, None, "waiting_kckphx"),
    ("WB-770090", "TILX 284401", 0, "Polyethylene pellets (covered hopper)", "Galesburg, IL",
     "Houston, TX (Pearland)", None, -20, "delivered", "", None, -22, "delivered"),
    ("WB-880201", "BNSF 472310", 1, "Hard red winter wheat (covered hopper)", "Lincoln, NE",
     "Amarillo, TX", "G-LINAMA", 20, "in transit", "", None, None, "on_linama"),
    ("WB-880202", "BNSF 472311", 1, "Hard red winter wheat (covered hopper)", "Lincoln, NE",
     "Amarillo, TX", "G-LINAMA", 20, "in transit", "", None, None, "on_linama"),
    ("WB-990301", "TTZX 861004", 2, "Lumber (centerbeam flatcar)", "Kansas City, KS (Argentine)",
     "Phoenix, AZ", "M-KCKPHX", 46, "in transit", "", None, None, "waiting_kckphx"),
]

# Movement history per story: (hours from now, location, event)
STORIES = {
    "on_kckhou": [
        (-40, "Galesburg, IL", "Released by shipper, pulled from industry"),
        (-36, "Galesburg, IL", "Departed on train M-GALKCK"),
        (-14, "Kansas City, KS (Argentine)", "Arrived on train M-GALKCK"),
        (-8, "Kansas City, KS (Argentine)", "Departed on train M-KCKHOU"),
        (-3, "Emporia, KS", "Passed (train held 4 hours for crew rest)"),
        (-1, "Arkansas City, KS", "Held: Red Rock Sub closed by flooding"),
    ],
    "bad_order": [
        (-40, "Galesburg, IL", "Released by shipper, pulled from industry"),
        (-36, "Galesburg, IL", "Departed on train M-GALKCK"),
        (-14, "Kansas City, KS (Argentine)", "Arrived on train M-GALKCK"),
        (-12, "Kansas City, KS (Argentine)", "Bad-ordered: brake defect found on inspection"),
        (-11, "Kansas City, KS (Argentine)", "Set out to repair track; rebooked on train M-KCKHO2"),
    ],
    "waiting_kckphx": [
        (-20, "Kansas City, KS (Argentine)", "Released by shipper, placed in yard"),
        (-6, "Kansas City, KS (Argentine)", "Blocked for train M-KCKPHX"),
    ],
    "delivered": [
        (-70, "Galesburg, IL", "Released by shipper, pulled from industry"),
        (-60, "Kansas City, KS (Argentine)", "Arrived on train M-GALKCK"),
        (-26, "Houston, TX (Pearland)", "Arrived on train M-KCKHOU"),
        (-22, "Houston, TX (Pearland)", "Placed at customer, delivered"),
    ],
    "on_linama": [
        (-12, "Lincoln, NE", "Released by shipper, pulled from elevator"),
        (-10, "Lincoln, NE", "Departed on train G-LINAMA"),
        (-2, "McCook, NE", "Passed on train G-LINAMA"),
    ],
}


class RailError(ValueError):
    """A request that breaks a rule or names something that does not exist. The message is safe to show."""


@contextmanager
def connect():
    """One transaction: commits on success, rolls back on error, always closes."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _now() -> datetime:
    return datetime.now().replace(minute=0, second=0, microsecond=0)


def _at(hours: int | None, now: datetime) -> str | None:
    return None if hours is None else (now + timedelta(hours=hours)).isoformat(timespec="minutes")


def init_db(reset: bool = False, now: datetime | None = None) -> None:
    """Create tables and load sample data. reset=True reloads it relative to now, so the demo looks current."""
    now = now or _now()
    with connect() as conn:
        if reset:
            for table in ("cases", "notices", "car_events", "shipments", "service_alerts", "trains", "customers"):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]:
            return
        conn.executemany("INSERT INTO customers (name, contact_name, contact_email) VALUES (?,?,?)", CUSTOMERS)
        for (sym, org, dst, route, dep, arr, status, loc, sub, delay, why) in TRAINS:
            conn.execute(
                "INSERT INTO trains (symbol, origin, destination, route, scheduled_departure, scheduled_arrival, "
                "status, current_location, current_sub, delay_hours, delay_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (sym, org, dst, route, _at(dep, now), _at(arr, now), status, loc, sub, delay, why),
            )
        for (sub, kind, desc, start, clear, delay) in ALERTS:
            conn.execute(
                "INSERT INTO service_alerts (subdivision, kind, description, started, expected_clear, delay_hours) "
                "VALUES (?,?,?,?,?,?)", (sub, kind, desc, _at(start, now), _at(clear, now), delay))
        train_ids = {r["symbol"]: r["id"] for r in conn.execute("SELECT id, symbol FROM trains")}
        for (wb, car, cust, commodity, org, dst, train, eta, status, hold, hold_until, delivered, story) in SHIPMENTS:
            conn.execute(
                "INSERT INTO shipments (waybill, car, customer_id, commodity, origin, destination, train_id, "
                "planned_eta, status, hold_reason, hold_until, delivered_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (wb, car, cust + 1, commodity, org, dst, train_ids.get(train), _at(eta, now), status, hold,
                 _at(hold_until, now), _at(delivered, now)),
            )
            conn.executemany(
                "INSERT INTO car_events (car, at, location, event) VALUES (?,?,?,?)",
                [(car, _at(h, now), loc, ev) for (h, loc, ev) in STORIES[story]],
            )


# ---------- Formatting: done in code so the model never converts times ----------

def fmt_dt(value: str | datetime) -> str:
    d = datetime.fromisoformat(value) if isinstance(value, str) else value
    return f"{d:%a %b} {d.day}, {(d.hour % 12) or 12}:{d:%M} {'AM' if d.hour < 12 else 'PM'}"


def fmt_delay(hours: int) -> str:
    if hours <= 0:
        return "on time" if hours == 0 else f"{-hours} hours early"
    return f"{hours} hour{'s' if hours != 1 else ''} late"


# ---------- Lookups ----------

def _norm(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text).upper())


def list_customers() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM customers ORDER BY name")]


def resolve_customer(ref: str) -> dict:
    """Customer from a name or part of one, e.g. "Gulf Coast" or "prairie grain"."""
    words = [w for w in re.findall(r"[a-z0-9]+", str(ref).lower()) if w not in ("the", "inc", "co")]
    customers = list_customers()
    matches = [c for c in customers if words and all(w in c["name"].lower() for w in words)]
    if len(matches) == 1:
        return matches[0]
    names = ", ".join(c["name"] for c in (matches or customers))
    if not matches:
        raise RailError(f"No customer called '{ref}'. Customers are: {names}.")
    raise RailError(f"'{ref}' could mean several customers: {names}. Ask the user which one.")


def _shipment_row(conn: sqlite3.Connection, ref: str) -> sqlite3.Row:
    """Shipment from a car number ("TILX 284512", "tilx284512", "284512") or waybill ("WB-770101")."""
    key = _norm(ref)
    if not key:
        raise RailError("Give a car number such as TILX 284512 or a waybill number such as WB-770101.")
    rows = conn.execute("SELECT * FROM shipments").fetchall()
    matches = [r for r in rows if key in (_norm(r["car"]), _norm(r["waybill"]))]
    if not matches and key.isdigit():
        matches = [r for r in rows if _norm(r["car"]).endswith(key) or _norm(r["waybill"]).endswith(key)]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise RailError(f"No shipment found for car or waybill '{ref}'. Check the number with the user.")
    raise RailError(f"'{ref}' matches several cars: {', '.join(r['car'] for r in matches)}. Ask which one.")


def _train(conn: sqlite3.Connection, train_id: int | None) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM trains WHERE id = ?", (train_id,)).fetchone() if train_id else None


def _active_alerts(conn: sqlite3.Connection, now: datetime) -> list[sqlite3.Row]:
    t = now.isoformat(timespec="minutes")
    return conn.execute(
        "SELECT * FROM service_alerts WHERE started <= ? AND expected_clear > ? ORDER BY subdivision", (t, t)
    ).fetchall()


def _alert_view(a: sqlite3.Row) -> dict:
    return {
        "subdivision": a["subdivision"],
        "type": a["kind"],
        "description": a["description"],
        "since": fmt_dt(a["started"]),
        "expected_to_clear": fmt_dt(a["expected_clear"]),
        "expected_delay_per_train": f"{a['delay_hours']} hours",
    }


def service_alerts(subdivision: str = "", now: datetime | None = None) -> list[dict]:
    with connect() as conn:
        alerts = _active_alerts(conn, now or _now())
    want = subdivision.lower().replace("subdivision", "sub").strip()
    return [_alert_view(a) for a in alerts if want in a["subdivision"].lower()]


# ---------- ETA: the one place arrival times are calculated ----------

def _eta(conn: sqlite3.Connection, s: sqlite3.Row, now: datetime) -> dict:
    """Planned vs revised arrival for a shipment, with every reason for the difference."""
    planned = datetime.fromisoformat(s["planned_eta"])
    if s["status"] == "delivered":
        return {"status": "delivered", "planned_arrival": fmt_dt(planned),
                "delivered": fmt_dt(s["delivered_at"]), "delay": "none, delivered"}
    train = _train(conn, s["train_id"])
    reasons = []
    if s["status"] == "held":
        reasons.append(f"Car is held: {s['hold_reason']}. Repairs due {fmt_dt(s['hold_until'])}; "
                       f"rebooked on train {train['symbol']} departing {fmt_dt(train['scheduled_departure'])}.")
    revised = datetime.fromisoformat(train["scheduled_arrival"])
    if train["delay_hours"]:
        revised += timedelta(hours=train["delay_hours"])
        reasons.append(f"Train {train['symbol']} is {fmt_delay(train['delay_hours'])}: {train['delay_reason']}.")
    route = [r.strip() for r in train["route"].split(",")]
    remaining = route[route.index(train["current_sub"]):] if train["current_sub"] in route else route
    departs = datetime.fromisoformat(train["scheduled_departure"])
    for a in _active_alerts(conn, now):
        # An alert delays a train that has to cross that subdivision while the alert is still in effect.
        still_active = train["status"] == "en route" or datetime.fromisoformat(a["expected_clear"]) > departs
        if a["subdivision"] in remaining and still_active:
            revised += timedelta(hours=a["delay_hours"])
            reasons.append(f"{a['subdivision']} {a['kind']} adds about {a['delay_hours']} hours: {a['description']}")
    delay = round((revised - planned).total_seconds() / 3600)
    return {
        "status": s["status"],
        "planned_arrival": fmt_dt(planned),
        "revised_arrival": fmt_dt(revised),
        "delay": fmt_delay(delay),
        "delay_hours": delay,
        "reasons": reasons or ["No known delays."],
    }


def _shipment_view(conn: sqlite3.Connection, s: sqlite3.Row) -> dict:
    customer = conn.execute("SELECT name FROM customers WHERE id = ?", (s["customer_id"],)).fetchone()
    last = conn.execute(
        "SELECT * FROM car_events WHERE car = ? ORDER BY at DESC LIMIT 1", (s["car"],)).fetchone()
    train = _train(conn, s["train_id"])
    view = {
        "car": s["car"],
        "waybill": s["waybill"],
        "customer": customer["name"],
        "commodity": s["commodity"],
        "origin": s["origin"],
        "destination": s["destination"],
        "status": s["status"],
        "last_seen": f"{last['location']}, {fmt_dt(last['at'])}: {last['event']}" if last else "unknown",
    }
    if train and s["status"] != "delivered":
        view["train"] = (f"{train['symbol']} ({train['origin']} to {train['destination']}), {train['status']}"
                         + (f", now at {train['current_location']}" if train["status"] == "en route" else
                            f", departs {fmt_dt(train['scheduled_departure'])}"))
    if s["status"] == "held":
        view["hold"] = f"{s['hold_reason']} (repairs due {fmt_dt(s['hold_until'])})"
    e = _eta(conn, s, _now())
    if s["status"] == "delivered":
        view["arrival"] = f"delivered {e['delivered']}"
    else:
        view["arrival"] = f"planned {e['planned_arrival']}, now expected {e['revised_arrival']} ({e['delay']})"
        view["delay_reasons"] = e["reasons"]
    return view


def find_shipment(ref: str) -> dict:
    with connect() as conn:
        return _shipment_view(conn, _shipment_row(conn, ref))


def car_events(ref: str) -> dict:
    with connect() as conn:
        s = _shipment_row(conn, ref)
        rows = conn.execute("SELECT * FROM car_events WHERE car = ? ORDER BY at", (s["car"],)).fetchall()
    return {"car": s["car"], "events": [f"{fmt_dt(r['at'])} - {r['location']}: {r['event']}" for r in rows]}


def estimate_eta(ref: str, now: datetime | None = None) -> dict:
    with connect() as conn:
        s = _shipment_row(conn, ref)
        return {"car": s["car"], "destination": s["destination"], **_eta(conn, s, now or _now())}


def customer_cars(customer_ref: str, now: datetime | None = None) -> dict:
    """Every shipment of a customer that is not delivered yet, with its revised arrival."""
    customer = resolve_customer(customer_ref)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM shipments WHERE customer_id = ? AND status != 'delivered' ORDER BY car",
            (customer["id"],)).fetchall()
        cars, late = [], 0
        for s in rows:
            e = _eta(conn, s, now or _now())
            where = conn.execute("SELECT location FROM car_events WHERE car = ? ORDER BY at DESC LIMIT 1",
                                 (s["car"],)).fetchone()["location"]
            late += e["delay_hours"] > 0
            # One ready-made line per car: small models copy text more reliably than they combine fields.
            cars.append(f"{s['car']} to {s['destination']}: {s['status']} at {where}; "
                        f"planned {e['planned_arrival']}, now expected {e['revised_arrival']} ({e['delay']})")
    return {"customer": customer["name"], "cars_in_transit": len(cars), "cars_late": late, "cars": cars}


# ---------- Commitments: customer notices and cases ----------

def _code(prefix: str) -> str:
    return prefix + "-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))


def build_notice(car_refs: list[str], send_to: str = "", now: datetime | None = None) -> dict:
    """The full notice text, written from the data. Nothing is sent here."""
    if not car_refs:
        raise RailError("Name at least one car for the notice.")
    with connect() as conn:
        rows = []
        for ref in car_refs:
            s = _shipment_row(conn, ref)
            if s["car"] not in [r["car"] for r in rows]:
                rows.append(s)
        customer_ids = {s["customer_id"] for s in rows}
        if len(customer_ids) > 1:
            raise RailError("Those cars belong to different customers. Make one notice per customer.")
        customer = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (customer_ids.pop(),)).fetchone())
        lines, delayed = [], 0
        for s in rows:
            e = _eta(conn, s, now or _now())
            if s["status"] == "delivered":
                raise RailError(f"{s['car']} was already delivered on {e['delivered']}. Leave it out of the notice.")
            delayed += e["delay_hours"] > 0
            lines.append(f"- {s['car']} ({s['waybill']}) to {s['destination']}: planned {e['planned_arrival']}, "
                         f"now expected {e['revised_arrival']} ({e['delay']}).\n  Reason: {' '.join(e['reasons'])}")
    to = send_to.strip().lower() or customer["contact_email"]
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", to):
        raise RailError(f"'{send_to}' is not a valid email address.")
    subject = (f"Service update: {delayed} of your {len(rows)} car(s) delayed" if delayed
               else f"Service update for {len(rows)} car(s)")
    body = (f"Hello {customer['contact_name']},\n\nHere is the latest status of your shipments:\n\n"
            + "\n".join(lines)
            + "\n\nWe will update you if anything changes. Reply to this email with any questions.\n\n"
              "BNSF Customer Support")
    return {"customer_id": customer["id"], "customer": customer["name"], "to": to,
            "cars": [s["car"] for s in rows], "subject": subject, "body": body}


def save_notice(notice: dict) -> dict:
    """'Sends' a notice. In the demo this records it in the notices table; production would email it."""
    code = _code("NT")
    with connect() as conn:
        conn.execute("INSERT INTO notices (code, customer_id, send_to, subject, body) VALUES (?,?,?,?,?)",
                     (code, notice["customer_id"], notice["to"], notice["subject"], notice["body"]))
    return {"notice_id": code, "sent_to": notice["to"], "subject": notice["subject"], "status": "sent"}


def priority_for(delay_hours: int) -> str:
    """Case priority is a business rule, so it is decided here and never by the model."""
    return "high" if delay_hours >= 24 else "medium" if delay_hours >= 8 else "low"


def build_case(car_ref: str, issue: str, now: datetime | None = None) -> dict:
    issue = issue.strip()
    if len(issue) < 10:
        raise RailError("Describe the issue in a sentence so the case is useful.")
    with connect() as conn:
        s = _shipment_row(conn, car_ref)
        open_case = conn.execute(
            "SELECT code FROM cases WHERE car = ? AND status = 'open'", (s["car"],)).fetchone()
        if open_case:
            raise RailError(f"{s['car']} already has open case {open_case['code']}. Do not open another one.")
        e = _eta(conn, s, now or _now())
        customer = conn.execute("SELECT * FROM customers WHERE id = ?", (s["customer_id"],)).fetchone()
    return {"car": s["car"], "waybill": s["waybill"], "customer_id": customer["id"],
            "customer": customer["name"], "delay": e["delay"], "priority": priority_for(e.get("delay_hours", 0)),
            "issue": issue}


def save_case(case: dict) -> dict:
    code = _code("CS")
    with connect() as conn:
        dup = conn.execute("SELECT code FROM cases WHERE car = ? AND status = 'open'", (case["car"],)).fetchone()
        if dup:
            raise RailError(f"{case['car']} already has open case {dup['code']}.")
        conn.execute("INSERT INTO cases (code, car, customer_id, priority, issue) VALUES (?,?,?,?,?)",
                     (code, case["car"], case["customer_id"], case["priority"], case["issue"]))
    return {"case_id": code, "car": case["car"], "customer": case["customer"], "priority": case["priority"],
            "status": "open"}


def catalog() -> str:
    """Customers and trains, for the system prompt, so the model uses exact names."""
    with connect() as conn:
        trains = conn.execute("SELECT symbol, origin, destination FROM trains ORDER BY symbol").fetchall()
    return ("Customers:\n" + "\n".join(f"  - {c['name']}" for c in list_customers())
            + "\nTrains:\n" + "\n".join(f"  - {t['symbol']}: {t['origin']} to {t['destination']}" for t in trains))
