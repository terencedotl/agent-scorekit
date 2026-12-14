"""Independently verify whole-read eligibility and serialized FreeHand feedback."""

from harness_score.core import boolean, fields, number, require, sha


def inspect_read(action):
    """Derive the exclusion from bounded observations before checking the observer's claim."""
    data = action["read"]
    flags = ("nested", "success", "timed", "plain", "structured", "whole")
    fields(data, (*flags, "declared", "effective", "eligible", "exclusion"))
    for key in flags:
        boolean(data[key])
    require(data["success"] != boolean(action["error"]), "Contradictory read result")
    declared, effective = data["declared"], data["effective"]
    for shape in ([declared] if effective is None else [declared, effective]):
        fields(shape, ("offset", "limit"))
        require(set(shape.values()) <= {"omitted", "null", "pagination", "invalid"}, "Unknown pagination")
    checks = [(not data["nested"], "nested"), (set(declared.values()) <= {"omitted", "null"}, "declared_range"),
              (data["success"], "failed"), (effective is not None, "missing_execution"),
              (effective and set(effective.values()) == {"omitted"}, "effective_range"),
              (data["timed"], "missing_duration"), (data["plain"], "not_plain_text"),
              (data["structured"], "structured_mismatch"), (data["whole"], "incomplete")]
    reason = next((name for valid, name in checks if not valid), None)
    require(data["eligible"] is (reason is None) and data["exclusion"] == reason, "Misclassified read")
    return {"call": sha(action["id"]), **data}


def inspect_batches(actions, batches):
    """Consider only the declared final tool while preserving the previous whole read."""
    remaining = {sha(a["id"]): a for a in actions}
    require(len(remaining) == len(actions), "Reused tool call")
    reads, candidates = [], {}
    for index, batch in enumerate(batches, 1):
        fields(batch, ("order", "last", "last_whole", "candidate", "exchange"))
        order = batch["order"]
        require(number(batch["exchange"], integer=True) == index and type(order) is list and order
                and batch["last"] == order[-1], "Unbound batch")
        last = None
        for key in order:
            require(key in remaining, "Repeated or orphaned tool")
            action = remaining.pop(key)
            if action["tool"] == "read":
                reads.append(inspect_read(action))
                if reads[-1]["eligible"]:
                    last = key
        chosen = last if last == order[-1] else None
        require(batch["last_whole"] == last and batch["candidate"] == chosen, "Wrong final tool")
        if chosen:
            candidates[chosen] = index
    require(not remaining, "Missing declaration order")
    return reads, candidates


def assess(*, model, ready, actions, batches, run, meters, wires, receipts):
    """Check one settled RPC run using only digests, flags and independent transport receipts.

    A missing receipt remains unknown. A confirmed rejection differs from an absent
    serialized copy. An incomplete run can still expose individual read observations.
    """
    target = "openai-codex/" + model
    modes = ready.get("modes", [])
    granted = (ready.get("flag") == "feedback:" + target and ready.get("bound_once") is True
               and ready.get("loaded") == ["F"] and ready.get("transport") == "sse" and len(modes) == 1
               and all(modes[0].get(k) == v for k, v in dict(action="on", feedback="eligible",
                                                           target=target, source="flag").items()))
    reads, candidates = inspect_batches(actions, batches)
    providers = {a["id"]: sha(a["provider_id"]) for a in actions}
    require(len(set(providers.values())) == len(actions), "Ambiguous wire tool identity")
    notes = {}
    for note in meters:
        fields(note, ("call", "provider", "copy"))
        key = sha(note["call"])
        require(key not in notes and providers.get(key) == sha(note["provider"]) and sha(note["copy"]),
                "Unbound or duplicate preparation")
        notes[key] = note
    count = accepted = exchange = 0
    responses, delivered, links = set(), set(), []
    rejected = False
    require(len(wires) == len(receipts), "Missing request position")
    for index, (wire, receipt) in enumerate(zip(wires, receipts), 1):
        body, encoded = sha(wire["body_sha256"]), sha(wire["wire_sha256"])
        if not number(wire["retry"], integer=True, high=3):
            exchange += 1
        else:
            require(index > 1 and wires[index - 2]["wire_sha256"] == encoded, "Changed retry")
        copies = wire["notes"]
        require(number(wire["serialized_copies"], integer=True) == len(copies)
                and len({n["call"] for n in copies}) == len(copies), "Wrong copy count")
        for prepared in wire["prepared_notes"]:
            require(notes.get(prepared["call"]) == prepared, "Unknown preparation")
        for note in copies:
            require(note in wire["prepared_notes"] and candidates.get(note["call"], exchange) < exchange,
                    "Unlinked or premature note")
        count += len(copies)
        confirmed = None
        if receipt is not None:
            require(number(receipt["attempt"], integer=True) == index and receipt["body_sha256"] == body
                    and receipt["wire_sha256"] == encoded, "Stale receipt")
            response = receipt.get("response_sha256")
            if response is not None:
                require(sha(response) not in responses, "Duplicate response")
                responses.add(response)
            if receipt["status"] == "completed":
                require(response and receipt["backend_model"] == model and receipt["http"] == 200
                        and number(receipt["bytes_sent"], low=1, integer=True) == wire["byte_count"],
                        "Wrong response identity")
                accepted += len(copies)
                delivered.update(n["call"] for n in copies)
                confirmed = True
            elif copies and receipt.get("http") in (400, 403, 422):
                rejected, confirmed = True, False
        links.append(dict(body_sha256=body, wire_sha256=encoded, notes=copies, accepted=confirmed,
                          response_sha256=receipt.get("response_sha256") if receipt else None))
    verified = any(link["accepted"] is True and (link["notes"] or not count) for link in links)
    if not granted:
        status = "inactive"
    elif not run:
        status = "unobserved"
    elif run["feedback"] != "eligible" or run["shortened"] is not True or not all(w["shortened"] is True for w in wires):
        status = "inactive"
    elif number(run["prepared"], integer=True) != len(notes) or notes.keys() - candidates.keys():
        status = "inconsistent"
    elif not candidates:
        status = "no_opportunity"
    elif not notes:
        status = "missed"
    elif not count:
        status = "prepared_only"
    elif delivered:
        status = "delivered" if delivered == candidates.keys() else "partial_delivery"
    else:
        status = "delivery_rejected" if rejected else "serialized_only"
    return dict(status=status, granted=granted, shortened=run.get("shortened") if run else None,
                text_candidates=len(candidates), reads=reads, batches=batches, prepared=len(notes),
                payload_notes=number(run["payloadNotes"], integer=True) if run else None,
                serialized_copies=count, delivered_copies=accepted if verified else None,
                confirmed_notes=len(delivered) if verified else None, links=links)
