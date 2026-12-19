import re
import time
from datetime import datetime, timedelta, timezone

import crm
from qualify import (
    EMAIL, INJECTION, MODEL, QUALIFICATION_VERSION, NormalizedEvent, Qualification, QualificationFailure,
    extract_qualification, guardrails, message_phones, redact_text, safe_message,
)

SIGNALS = {
    "budget": {"confirmed": 25, "discussed": 10},
    "timeline": {"urgent": 20, "defined": 10},
    "authority": {"decision_maker": 15, "involved": 5},
}
ROUTE_STATUS = {
    "clarify": "Qualifying", "booking": "Booking", "booked": "Booked",
    "warm_followup": "Follow-up Sent", "park": "Parked", "handover": "Handed Over",
    "opt_out": "Opted Out",
}
ADVANCES = {
    "budget": {("discussed", "confirmed"), ("none", "discussed"), ("none", "confirmed")},
    "authority": {("involved", "decision_maker")},
}
UNSCORED = {"scored": False, "score": None, "tier": None, "signals": {}}
SLOT_CHOICE = re.compile(r"(?:(?:i'?ll take|i choose|i pick|let'?s do) )?(?:(?:option|slot) )?([ab])(?: please)?")
CONFIRMATION = re.compile(r"(?:yes )?(?:please )?confirm(?:ed)?(?: (?:it|that|(?:option |slot )?([ab])))?(?: please)?")
ACKNOWLEDGEMENT = re.compile(r"(?:ok(?:ay)?|thanks|thank you|great|sounds good|see you)(?: (?:thanks|thank you))?")
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def score_lead(qualification):
    q = qualification
    supported_fit = bool(q.evidence.get("service_fit"))
    fit = 40 if q.need and q.service_fit == "in_scope" and supported_fit and q.evidence.get("need") else 0
    signals = {"fit": fit}
    for field, weights in SIGNALS.items():
        signals[field] = weights.get(getattr(q, field), 0) if q.evidence.get(field) else 0
    points = sum(signals.values())
    out_of_scope = supported_fit and q.service_fit == "out_of_scope"
    blocked = q.budget == "none" or q.authority == "none" or q.timeline == "exploratory"
    hot = fit and points >= 75 and sum(signals[field] > 0 for field in SIGNALS) >= 2 and not blocked
    known = sum(getattr(q, field) != "unknown" and bool(q.evidence.get(field)) for field in SIGNALS)
    confidence = 0.90 if out_of_scope else round(0.62 + 0.10 * known, 2) if fit else 0.30
    tier = "Cold" if out_of_scope or points < 40 else "Hot" if hot else "Warm"
    reason = "Explicitly out of scope" if out_of_scope else f"Service fit {fit}/40, budget {signals['budget']}/25, timeline {signals['timeline']}/20, decision authority {signals['authority']}/15"
    if blocked and tier == "Warm":
        reason += ". An explicit buying constraint prevents Hot"
    return {"scored": True, "score": points, "tier": tier, "signals": signals, "reason": reason, "confidence": confidence, "provisional": False}


def merge_qualification(previous, new):
    merged = previous.model_dump()
    defaults = Qualification()
    conflicts = []
    for field, value in new.model_dump(exclude={"evidence", "opt_out", "sensitive"}).items():
        if value == getattr(defaults, field):
            continue
        old_value = merged[field]
        if isinstance(old_value, str) and isinstance(value, str) and old_value.casefold() == value.casefold():
            continue
        if field == "need" and old_value:
            # Free-text summaries often restate a project. Preserve the first
            # validated description and use categorical fit to spot a change.
            continue
        # A lead may move its timeline in either direction; the latest statement wins.
        if old_value != getattr(defaults, field) and field != "timeline" and (old_value, value) not in ADVANCES.get(field, ()):
            if field in {"company", "location"} and (old_value.casefold() in value.casefold() or value.casefold() in old_value.casefold()):
                continue
            conflicts.append(field)
            continue
        merged[field] = value
        if field in new.evidence:
            merged["evidence"][field] = new.evidence[field]
    return Qualification(**merged), conflicts


def message_action(lead_id, template, body):
    return {"key": f"{lead_id}:{template}", "kind": "message", "template": template, "body": body}


def readable(slot):
    local = datetime.fromisoformat(slot).astimezone(IST)
    return f"{local.day} {local:%B %Y} at {local.hour % 12 or 12}:{local:%M %p} IST"


def simulate_delivery(action):
    return action


def booking_reply(message):
    """Recognize a slot choice, confirmation or acknowledgement. Anything else needs a person."""
    text = " ".join(re.sub(r"[^\w\s']", " ", message.casefold()).split())
    if match := SLOT_CHOICE.fullmatch(text):
        return "choose", match[1].upper()
    if match := CONFIRMATION.fullmatch(text):
        return "confirm", match[1] and match[1].upper()
    if ACKNOWLEDGEMENT.fullmatch(text):
        return "acknowledge", None
    return None


def booking_step(lead, booking, now, message, db_path):
    """Return the route, booking state, actions and any handover reason."""
    lead_id = lead["id"]
    if not booking:
        tomorrow = (now + timedelta(days=1)).replace(hour=14, minute=0, second=0, microsecond=0)
        slots = crm.available_slots(db_path, {"A": tomorrow.isoformat(), "B": (tomorrow + timedelta(hours=2)).isoformat()})
        if not slots:
            return "handover", None, [], "No configured simulated slots remain available"
        booking = {"slots": slots, "selected": None}
        options = " or ".join(f"{slot_id} for {readable(start)}" for slot_id, start in slots.items())
        body = f"Simulated Google Meet consultation. Reply {options}."
        return "booking", booking, [message_action(lead_id, "offer", body)], None
    # The event is already reserved against the canonical lead. A linked
    # identity can continue the booking, regardless of its source.
    reply = booking_reply(message)
    if reply is None:
        return "handover", booking, [], "Booking reply needs a person"
    kind, slot_id = reply
    selected = booking["selected"]
    if kind == "choose" and not selected and slot_id in booking["slots"]:
        booking["selected"] = slot_id
        body = f"You selected slot {slot_id} on {readable(booking['slots'][slot_id])}. Reply CONFIRM to book it."
        return "booking", booking, [message_action(lead_id, "confirm", body)], None
    if slot_id and (selected or kind == "choose") and slot_id != selected:
        return "handover", booking, [], "Changed or unavailable slot choice"
    if kind == "confirm" and selected:
        slot = booking["slots"][selected]
        if datetime.fromisoformat(slot) <= now:
            return "handover", booking, [], "Selected simulated slot has expired"
        booked = {"key": f"{lead_id}:booking", "kind": "booking", "slot_id": selected, "slot_start": slot}
        receipt = message_action(lead_id, "receipt",
                                 f"Your consultation has been booked for {readable(slot)}. "
                                 "A team member will connect with you at the scheduled time.")
        return "booked", booking, [booked, receipt], None
    return "booking", booking, [], None


def process_event(event, *, db_path, prompt_version="v3", now=None, demo_chat=False):
    now = now or datetime.now(timezone.utc)
    raw = event.model_dump()
    expires = event.event_id.startswith("internal:expiry:")
    if expires:
        raw["internal_lead_id"] = int(event.event_id.split(":")[2])
    message = safe_message(event.message)
    priority = guardrails(event.message) or guardrails(message)
    if not event.email:
        emails = {address.casefold() for address in EMAIL.findall(message)}
        if len(emails) == 1:
            raw["email"] = emails.pop()
    if not event.phone:
        phones = message_phones(message)
        if len(phones) == 1:
            raw["phone"] = phones.pop()
    valid_contact = dict(crm.contact_keys(raw))
    raw.update(email=valid_contact.get("email"), phone=valid_contact.get("phone"))
    if priority:
        raw["priority"] = priority
    chat_input = ("[sensitive content withheld]" if priority else redact_text(event.message)) if demo_chat and not expires else None
    reservation = crm.reserve_event(db_path, raw, now, chat_input=chat_input)
    if "cached" in reservation:
        return reservation["cached"]
    lead = reservation["lead"]
    current = lead["status"]
    previous = Qualification.model_validate(lead.get("qualification") or {})
    q = previous
    extracted = None
    booking = lead.get("booking")
    deadline = lead.get("clarification_deadline")
    usage = {"model": MODEL, "calls": 0, "input_tokens": 0, "output_tokens": 0, "unknown_calls": 0, "bypassed": True}
    actions = []
    override = None
    if current == "Opted Out" or priority == "Opted Out":
        override = ("opt_out", "Opt-out requested", "guardrail")
    elif priority == "Handed Over" or reservation.get("identity_conflict"):
        override = ("handover", "Sensitive or conflicting identity requires review", "guardrail")
    elif current == "Handed Over":
        override = ("handover", "Lead already assigned for human review", "guardrail")
    elif not expires and event.message and not message:
        override = ("handover", "No qualification evidence remains after removing instructions", "guardrail")
    elif not expires and not (current in {"Booked", "Booking"} and booking_reply(message)):
        try:
            question = (lead.get("decision") or {}).get("question") if current == "Qualifying" else None
            extracted, usage = extract_qualification(
                event.model_copy(update={"message": message}), prompt_version=prompt_version, question=question
            )
            conflicts = []
            if current not in {"Booked", "Booking"}:
                q, conflicts = merge_qualification(previous, extracted)
            if extracted.opt_out:
                override = ("opt_out", "Opt-out detected in lead message", "guardrail")
            elif extracted.sensitive or conflicts:
                reason = f"Conflicting fields require review ({', '.join(conflicts)})" if conflicts else "Sensitive lead message"
                override = ("handover", reason, "guardrail")
        except QualificationFailure as exc:
            usage = exc.usage
            crm.record_error(db_path, event=raw, stage="qualification", code=str(exc), attempts=usage["calls"], now=now)
            override = ("handover", "Qualification unavailable", "unavailable")

    decision = score_lead(q)
    lead_id = lead["id"]
    extracted_contact = dict(crm.contact_keys({"email": q.email, "phone": q.phone}))
    email = lead.get("email") or extracted_contact.get("email") or raw.get("email")
    phone = lead.get("phone") or extracted_contact.get("phone") or raw.get("phone")
    missing = []
    if not q.need:
        missing.append("What project or service do you need help with?")
    if q.budget == q.timeline == "unknown":
        missing.append("What budget or timeline do you have in mind?")
    elif q.timeline == "urgent" and q.budget == q.authority == "unknown":
        missing.append("Is there an approved budget for the project?")
    if override:
        route, reason, kind = override
        # An override never invents a tier: keep an earlier score, otherwise stay unscored.
        prior = lead.get("decision") or UNSCORED
        decision = {**prior, "reason": reason, "provisional": True,
                    "confidence": 0.0 if prior.get("scored", True) else None,
                    "override": prior.get("override") or kind}
    elif current == "Booked":
        route = "booked"
        if not INJECTION.search(event.message) and not booking_reply(message):
            route, decision["reason"] = "handover", "Message after booking needs a person"
    elif current == "Booking":
        if INJECTION.search(event.message):
            route = "booking"
        else:
            route, booking, actions, note = booking_step(lead, booking, now, message, db_path)
            if note:
                decision["reason"] = note
    elif q.service_fit == "out_of_scope":
        route = "park"
    elif missing and decision["tier"] != "Hot" and not expires and (deadline is None or datetime.fromisoformat(deadline) > now):
        route = "clarify"
        decision["question"] = (lead.get("decision") or {}).get("question") or " ".join(missing)
        if deadline is None:
            deadline = (now + timedelta(hours=24)).isoformat()
            actions = [message_action(lead_id, "clarify", " ".join(missing))]
    elif decision["confidence"] < 0.55:
        route = "handover"
        decision["provisional"] = True
        decision["reason"] = "Insufficient evidence after qualification"
    elif decision["tier"] == "Hot":
        route, booking, actions, note = booking_step(lead, None, now, message, db_path)
        if note:
            decision["reason"] = note
    elif decision["tier"] == "Warm":
        route = "warm_followup"
        category = next((name for name in ("CRM", "website", "app", "automation", "software") if re.search(rf"\b{name}s?\b", q.need, re.I)), "technology")
        actions = [message_action(lead_id, "warm", f"Thanks for getting in touch about your {category} project. What would you like to accomplish first?")]
    else:
        route = "park"

    if actions and not (crm.contact_keys({"email": email, "phone": phone}) or event.source_identity):
        route, actions = "handover", []
        decision["reason"] = "No usable reply channel"
    for attempt in range(1, 4):
        try:
            actions = [simulate_delivery(action) if action["kind"] == "message" else action for action in actions]
            break
        except (OSError, TimeoutError):
            if attempt == 3:
                crm.record_error(db_path, event=raw, stage="delivery", code="simulated_delivery_failed", attempts=attempt, now=now)
                route, actions = "handover", []
                decision["reason"] = "Simulated delivery failed"
            else:
                time.sleep(0.05 * attempt)
    decision["route"] = route
    data = q.model_dump()
    result = {"lead_id": lead_id, "status": ROUTE_STATUS[route], "qualification": data, "decision": decision, "actions": [], "usage": usage, "duplicate": False}
    updates = {"qualification": data, "decision": decision, "owner": "sales-review" if route == "handover" else lead.get("owner") or "automation", "email": email, "phone": phone, "booking": booking, "clarification_deadline": deadline if route == "clarify" else None}
    audit_output = None
    audit_input = "[sensitive content withheld]" if override else redact_text(message)[:300]
    if extracted is not None:
        audit_output = extracted.model_dump(exclude={"email", "phone", "evidence", "company", "location"})
        audit_output["need"] = redact_text(extracted.need) if extracted.need and not override else None
    for detail in {q.company, q.location, getattr(extracted, "company", None), getattr(extracted, "location", None)}:
        if detail:
            audit_input = re.sub(re.escape(detail), "[redacted]", audit_input, flags=re.I)
            if audit_output and audit_output["need"]:
                audit_output["need"] = re.sub(re.escape(detail), "[redacted]", audit_output["need"], flags=re.I)
    audit = {"input": audit_input, "output": audit_output, "decision": decision, "model": MODEL, "prompt_version": prompt_version, "qualification_version": QUALIFICATION_VERSION, "model_bypassed": usage.get("bypassed", False)}
    if "discarded_fields" in usage:
        audit["discarded_fields"] = usage["discarded_fields"]
    return crm.finish_event(db_path, raw, now, result=result, updates=updates, actions=actions, audit=audit)


def process_due(*, db_path, prompt_version="v3", now=None):
    now = now or datetime.now(timezone.utc)
    results = []
    for lead in crm.due_leads(db_path, now):
        event = NormalizedEvent(
            source=lead["source"], event_id=f"internal:expiry:{lead['id']}:{lead['clarification_deadline']}",
            source_identity=lead.get("source_identity"), message="", email=lead.get("email"), phone=lead.get("phone"),
        )
        try:
            results.append(process_event(event, db_path=db_path, prompt_version=prompt_version, now=now))
        except (crm.StaleExpiry, crm.EventBusy):
            continue
    return results
