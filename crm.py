"""SQLite storage and the transactional boundaries of the lead workflow."""

import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from datetime import timedelta
from pathlib import Path


class EventBusy(Exception):
    """The sender can retry while another request processes this lead."""


class EventConflict(Exception):
    """This source event ID was already used for a different payload."""


class StorageUnavailable(Exception):
    """SQLite could not persist an operation within its retry budget."""


class StaleExpiry(Exception):
    """A clarification deadline changed after the due-lead query."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, source_identity TEXT,
    email TEXT, phone TEXT, qualification TEXT, decision TEXT,
    status TEXT NOT NULL DEFAULT 'New', owner TEXT NOT NULL DEFAULT 'automation',
    booking TEXT, clarification_deadline TEXT,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lead_identities (
    kind TEXT NOT NULL, value TEXT NOT NULL, lead_id INTEGER NOT NULL REFERENCES leads(id),
    PRIMARY KEY (kind, value)
);
CREATE TABLE IF NOT EXISTS events (
    source TEXT NOT NULL, event_id TEXT NOT NULL, fingerprint TEXT NOT NULL,
    lead_id INTEGER NOT NULL REFERENCES leads(id), claimed_until TEXT NOT NULL,
    received_at TEXT NOT NULL, result TEXT, PRIMARY KEY (source, event_id)
);
CREATE INDEX IF NOT EXISTS events_by_lead ON events(lead_id, claimed_until);
CREATE TABLE IF NOT EXISTS actions (
    lead_id INTEGER NOT NULL REFERENCES leads(id), action_key TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('message', 'booking')), details TEXT NOT NULL,
    slot_start TEXT UNIQUE, created_at TEXT NOT NULL, PRIMARY KEY (lead_id, action_key)
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY, lead_id INTEGER NOT NULL REFERENCES leads(id),
    kind TEXT NOT NULL, details TEXT NOT NULL, created_at TEXT NOT NULL
);
"""
ERROR_SCHEMA = """
CREATE TABLE IF NOT EXISTS errors (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, event_ref TEXT NOT NULL,
    stage TEXT NOT NULL, code TEXT NOT NULL, attempts INTEGER NOT NULL,
    created_at TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'exhausted'
)
"""
TRANSITIONS = {
    "New": {"Qualifying", "Handed Over", "Opted Out"},
    "Qualifying": {"Scored", "Handed Over", "Opted Out"},
    "Scored": {"Qualifying", "Booking", "Follow-up Sent", "Parked", "Handed Over", "Opted Out"},
    "Booking": {"Booked", "Handed Over", "Opted Out"},
    "Booked": {"Handed Over", "Opted Out"},
    "Follow-up Sent": {"Qualifying", "Handed Over", "Opted Out"},
    "Parked": {"Qualifying", "Handed Over", "Opted Out"},
    "Handed Over": {"Opted Out"},
    "Opted Out": set(),
}
MUTABLE = {"qualification", "decision", "owner", "email", "phone", "booking", "clarification_deadline"}
JSON_FIELDS = {"qualification", "decision", "booking"}
PRIORITY = {"Handed Over", "Opted Out"}
CLAIM_DURATION = timedelta(seconds=120)
MESSAGE_LIMIT = 4  # Lifetime cap per lead, which also bounds any rolling 24 hours.
BOOKING_FOLLOW_UPS = 2  # Confirmation prompt and receipt that follow a slot offer.


def _transaction(db_path, operation, *, error_only=False):
    for attempt in range(3):
        connection = None
        try:
            connection = sqlite3.connect(db_path, timeout=0.35)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            if not error_only:
                connection.executescript(SCHEMA)
            connection.execute(ERROR_SCHEMA)
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                return operation(connection)
        except sqlite3.OperationalError:
            if attempt < 2:
                time.sleep(0.05 * (attempt + 1))
        finally:
            if connection is not None:
                connection.close()
    raise StorageUnavailable("SQLite operation failed after three attempts")


def _event_transaction(db_path, operation, event, now, code):
    try:
        return _transaction(db_path, operation)
    except StorageUnavailable:
        try:
            record_error(db_path, event=event, stage="crm", code=code, attempts=3, now=now)
        except StorageUnavailable:
            # With both databases unavailable, the webhook response requests replay.
            pass
        raise


def _lead(connection, lead_id):
    row = connection.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    if row is None:
        raise EventConflict("Lead reference does not exist")
    data = dict(row)
    for field in JSON_FIELDS:
        data[field] = json.loads(data[field]) if data[field] else None
    return data


def contact_keys(event):
    email = (event.get("email") or "").strip().casefold()
    phone = re.sub(r"\D", "", event.get("phone") or "")
    keys = []
    if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        keys.append(("email", email))
    if 7 <= len(phone) <= 15:
        keys.append(("phone", phone))
    return keys


def _identities(connection, keys):
    return {
        row["lead_id"]
        for kind, value in keys
        for row in connection.execute(
            "SELECT lead_id FROM lead_identities WHERE kind = ? AND value = ?", (kind, value)
        )
    }


def _activity(connection, lead_id, kind, details, timestamp):
    connection.execute(
        "INSERT INTO activity(lead_id, kind, details, created_at) VALUES (?, ?, ?, ?)",
        (lead_id, kind, json.dumps(details, ensure_ascii=False), timestamp),
    )


def _transition(connection, lead, status, timestamp):
    previous = lead["status"]
    if status == previous:
        return
    if status not in TRANSITIONS[previous]:
        raise ValueError(f"Invalid lead transition from {previous} to {status}")
    connection.execute(
        "UPDATE leads SET status = ?, updated_at = ? WHERE id = ?",
        (status, timestamp, lead["id"]),
    )
    _activity(connection, lead["id"], "status", {"from": previous, "to": status}, timestamp)
    lead["status"] = status


def _cached(event):
    return {**json.loads(event["result"]), "duplicate": True}


def reserve_event(db_path, event_dict, now, *, chat_input=None):
    """Persist a source event and reserve its canonical lead for processing."""
    stamp, expires = now.isoformat(), (now + CLAIM_DURATION).isoformat()
    source, event_id = event_dict["source"], event_dict["event_id"]
    fingerprint = hashlib.sha256(
        json.dumps(
            {key: value for key, value in event_dict.items() if key != "priority"},
            sort_keys=True, ensure_ascii=False,
        ).encode()
    ).hexdigest()
    priority = event_dict.get("priority")

    def reserve(connection):
        existing = connection.execute(
            "SELECT * FROM events WHERE source = ? AND event_id = ?", (source, event_id)
        ).fetchone()
        contact_ids = source_ids = set()
        contacts = contact_keys(event_dict)
        source_identity = event_dict.get("source_identity")
        source_keys = [(source, source_identity)] if source_identity else []
        conflict = False
        if existing:
            if existing["fingerprint"] != fingerprint:
                raise EventConflict("Source event ID already exists with a different payload")
            if existing["result"]:
                return {"cached": _cached(existing)}
            if existing["claimed_until"] > stamp:
                raise EventBusy("Source event is already processing")
            lead_id = existing["lead_id"]
            if not event_id.startswith("internal:"):
                conflict = bool(_identities(connection, [*source_keys, *contacts]) - {lead_id})
        elif event_id.startswith("internal:"):
            lead_id = event_dict.get("internal_lead_id")
            lead = _lead(connection, lead_id)
            if lead["source"] != source:
                raise EventConflict("Internal event source does not match its lead")
            deadline = event_id.split(":", 3)[-1]
            if lead["status"] != "Qualifying" or lead["clarification_deadline"] != deadline:
                raise StaleExpiry("Clarification is no longer due")
        else:
            contact_ids = _identities(connection, contacts)
            source_ids = _identities(connection, source_keys)
            matched = source_ids | contact_ids
            conflict = len(matched) > 1
            if len(matched) == 1 or source_ids:
                lead_id = next(iter(source_ids or matched))
            else:
                lead_id = connection.execute(
                    "INSERT INTO leads(source, source_identity, email, phone, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (source, source_identity, None if conflict else event_dict.get("email"),
                     None if conflict else event_dict.get("phone"), stamp, stamp),
                ).lastrowid
                _activity(connection, lead_id, "created", {"source": source}, stamp)
            if not conflict:
                connection.executemany(
                    "INSERT OR IGNORE INTO lead_identities(kind, value, lead_id) VALUES (?, ?, ?)",
                    [(kind, value, lead_id) for kind, value in [*source_keys, *contacts]],
                )
                connection.execute(
                    "UPDATE leads SET email=COALESCE(email, ?), phone=COALESCE(phone, ?) WHERE id=?",
                    (event_dict.get("email"), event_dict.get("phone"), lead_id),
                )
        lead = _lead(connection, lead_id)
        if priority not in PRIORITY and connection.execute(
            "SELECT 1 FROM events WHERE lead_id=? AND result IS NULL AND claimed_until>?",
            (lead_id, stamp),
        ).fetchone():
            raise EventBusy("Another event for this lead is already processing")
        if priority in PRIORITY:
            targets = {lead_id}
            # An ambiguous opt-out suppresses every matching identity until human review.
            if priority == "Opted Out" and conflict:
                targets |= contact_ids | source_ids
            for target in targets:
                row = lead if target == lead_id else _lead(connection, target)
                if row["status"] != "Opted Out":
                    _transition(connection, row, priority, stamp)
                    connection.execute(
                        "UPDATE leads SET owner=?, clarification_deadline=NULL WHERE id=?",
                        ("sales-review" if priority == "Handed Over" else row["owner"], target),
                    )
            lead = _lead(connection, lead_id)
        if existing:
            connection.execute(
                "UPDATE events SET claimed_until=? WHERE source=? AND event_id=?",
                (expires, source, event_id),
            )
        else:
            connection.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, NULL)",
                (source, event_id, fingerprint, lead_id, expires, stamp),
            )
            if chat_input is not None:
                _activity(connection, lead_id, "incoming", {
                    "source": source, "event_id": event_id, "text": chat_input,
                }, stamp)
        return {"lead": lead, "identity_conflict": conflict}

    return _event_transaction(db_path, reserve, event_dict, now, "reservation_write_failed")


def finish_event(db_path, event_dict, now, *, result, updates, actions, audit):
    """Commit the lead decision, simulated side effects and replay result together."""
    stamp = now.isoformat()
    source, event_id = event_dict["source"], event_dict["event_id"]

    def finish(connection):
        event = connection.execute(
            "SELECT * FROM events WHERE source=? AND event_id=?", (source, event_id)
        ).fetchone()
        if event is None:
            raise EventConflict("Cannot finish an event without a reservation")
        if event["result"]:
            return _cached(event)
        if event["claimed_until"] != (now + CLAIM_DURATION).isoformat():
            raise EventBusy("Event reservation was superseded")
        lead = _lead(connection, event["lead_id"])
        if lead["updated_at"] > stamp and lead["status"] not in PRIORITY and result["status"] not in PRIORITY:
            raise EventBusy("A newer event already updated this lead")
        status, decision = result["status"], dict(result["decision"])
        changes = dict(updates)
        pending = actions
        # A priority event can take effect while a normal event awaits the model.
        if lead["status"] in PRIORITY and status != lead["status"] and status != "Opted Out":
            status = lead["status"]
            route = "opt_out" if status == "Opted Out" else "handover"
            decision = dict(lead["decision"] or decision) | {
                "route": route, "reason": "Lead already blocked from automated outreach",
            }
            changes = {"decision": decision, "clarification_deadline": None}
            pending = []
        elif status in PRIORITY:
            pending = []
            changes["clarification_deadline"] = None
        keys = contact_keys(changes)
        if keys and _identities(connection, keys) - {lead["id"]}:
            if status != "Opted Out":
                status = "Handed Over"
                decision |= {"route": "handover", "reason": "Conflicting contact identities"}
                changes |= {"owner": "sales-review", "clarification_deadline": None}
                pending = []
            for key in ("email", "phone"):
                changes.pop(key, None)
        elif keys:
            connection.executemany(
                "INSERT OR IGNORE INTO lead_identities(kind, value, lead_id) VALUES (?, ?, ?)",
                [(kind, value, lead["id"]) for kind, value in keys],
            )
        action_keys = {
            row["action_key"] for row in connection.execute(
                "SELECT action_key FROM actions WHERE lead_id=?", (lead["id"],)
            )
        }
        fresh = [action for action in pending if action["key"] not in action_keys]
        outgoing = sum(action["kind"] == "message" for action in fresh)
        if outgoing:
            sent = connection.execute(
                "SELECT COUNT(*) FROM actions WHERE lead_id=? AND kind='message'", (lead["id"],)
            ).fetchone()[0]
            offering = any(action.get("template") == "offer" for action in fresh)
            follow_ups = BOOKING_FOLLOW_UPS if offering else 0
            if sent + outgoing + follow_ups > MESSAGE_LIMIT:
                if offering or result["decision"].get("route") in {"booking", "booked"}:
                    status = "Handed Over"
                    decision |= {"route": "handover", "reason": "Not enough automated messages left to complete booking"}
                    changes = {"decision": decision, "owner": "sales-review", "clarification_deadline": None}
                else:
                    status = lead["status"]
                    decision |= {"route": "rate_limited", "reason": "Automated message limit reached"}
                    changes = {"decision": decision, "clarification_deadline": None}
                fresh = []
        booked_slots = [action["slot_start"] for action in fresh if action["kind"] == "booking"]
        if any(
            slot <= stamp or connection.execute("SELECT 1 FROM actions WHERE slot_start=?", (slot,)).fetchone()
            for slot in booked_slots
        ):
            status = "Handed Over"
            decision |= {"route": "handover", "reason": "Simulated slot no longer available"}
            changes |= {"owner": "sales-review", "clarification_deadline": None}
            fresh = []
        if status in {"Scored", "Booking", "Follow-up Sent", "Parked"} and lead["status"] != status:
            if lead["status"] in {"New", "Follow-up Sent", "Parked"}:
                _transition(connection, lead, "Qualifying", stamp)
            if lead["status"] == "Qualifying":
                _transition(connection, lead, "Scored", stamp)
        _transition(connection, lead, status, stamp)
        if not changes.keys() <= MUTABLE:
            raise ValueError("Unknown CRM lead update field")
        changes["decision"] = decision
        for field in JSON_FIELDS & changes.keys():
            changes[field] = json.dumps(changes[field], ensure_ascii=False) if changes[field] is not None else None
        columns = ", ".join(f"{field}=?" for field in changes)
        connection.execute(
            f"UPDATE leads SET {columns}, updated_at=? WHERE id=?",
            (*changes.values(), stamp, lead["id"]),
        )
        for action in fresh:
            connection.execute(
                "INSERT INTO actions VALUES (?, ?, ?, ?, ?, ?)",
                (lead["id"], action["key"], action["kind"], json.dumps(action, ensure_ascii=False),
                 action.get("slot_start") if action["kind"] == "booking" else None, stamp),
            )
            if action["kind"] == "booking":
                _activity(connection, lead["id"], "booking", action, stamp)
        _activity(connection, lead["id"], "processed", {
            **audit, "source": source, "event_id": event_id, "decision": decision, "actions": [
                {key: action[key] for key in ("key", "kind", "template", "slot_id") if key in action}
                for action in fresh
            ],
        }, stamp)
        final = {
            **result, "lead_id": lead["id"], "status": status, "decision": decision,
            "qualification": _lead(connection, lead["id"])["qualification"],
            "actions": fresh, "duplicate": False,
        }
        connection.execute(
            "UPDATE events SET result=? WHERE source=? AND event_id=?",
            (json.dumps(final, ensure_ascii=False), source, event_id),
        )
        return final

    return _event_transaction(db_path, finish, event_dict, now, "result_write_failed")


def conversation(db_path, source, identity):
    """Read the committed conversation for a linked identity in one SQLite snapshot."""
    if not Path(db_path).is_file():
        return None
    with closing(sqlite3.connect(db_path, timeout=0.35)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        if not connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='lead_identities'"
        ).fetchone():
            return None
        ids = _identities(connection, [(source, identity)])
        if not ids:
            return None
        lead = _lead(connection, ids.pop())
        actions = {
            row["action_key"]: json.loads(row["details"])
            for row in connection.execute("SELECT action_key, details FROM actions WHERE lead_id=?", (lead["id"],))
        }
        turns = []
        received = set()
        for row in connection.execute(
            "SELECT kind, details, created_at FROM activity "
            "WHERE lead_id=? AND kind IN ('incoming', 'processed') ORDER BY id",
            (lead["id"],),
        ):
            details = json.loads(row["details"])
            event_key = (details.get("source"), details.get("event_id"))
            turn = {"timestamp": row["created_at"], "source": event_key[0], "event_id": event_key[1]}
            if row["kind"] == "incoming":
                received.add(event_key)
                turns.append(turn | {"text": details["text"], "route": None, "actions": []})
                continue
            # The fallback resolves old activity summaries that preceded stored action keys.
            delivered = [
                actions.get(item.get("key") or f"{lead['id']}:{item.get('template', 'booking')}")
                for item in details.get("actions", [])
            ]
            result = {
                "route": details.get("decision", {}).get("route"),
                "actions": [action for action in delivered if action is not None],
            }
            if (event_key in received and turns
                    and (turns[-1]["source"], turns[-1]["event_id"]) == event_key):
                turns[-1].update(result)
            else:
                text = "" if event_key in received else details.get("input", "")
                turns.append(turn | result | {"text": text})
        return {
            "lead_id": lead["id"], "status": lead["status"], "decision": lead["decision"],
            "qualification": lead["qualification"], "turns": turns,
        }


def due_leads(db_path, now):
    return _transaction(db_path, lambda connection: [
        dict(row) for row in connection.execute(
            "SELECT id, source, source_identity, email, phone, clarification_deadline FROM leads"
            " WHERE status='Qualifying' AND clarification_deadline<=? ORDER BY id", (now.isoformat(),)
        )
    ])


def available_slots(db_path, slots):
    return _transaction(db_path, lambda connection: {
        name: start for name, start in slots.items()
        if not connection.execute("SELECT 1 FROM actions WHERE slot_start=?", (start,)).fetchone()
    })


def record_error(db_path, *, event, stage, code, attempts, now):
    """Store sanitized terminal failure metadata, even when the primary file is unavailable."""
    event_ref = hashlib.sha256(str(event.get("event_id", "")).encode()).hexdigest()[:16]
    source = event.get("source")
    source = source if source in {"instagram", "website"} else "internal"
    # The caller supplies category identifiers. Reject arbitrary error messages and payload data.
    stage, code = (
        value if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,47}", value) else "unknown"
        for value in (stage, code)
    )

    def store(connection):
        connection.execute(
            "INSERT INTO errors(source,event_ref,stage,code,attempts,created_at) VALUES (?,?,?,?,?,?)",
            (source, event_ref, stage, code, attempts, now.isoformat()),
        )

    try:
        _transaction(db_path, store, error_only=True)
    except StorageUnavailable:
        _transaction(Path(f"{db_path}.errors.sqlite3"), store, error_only=True)
