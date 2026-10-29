VALID_STATUSES = {"open", "in_progress", "done"}


def list_tickets(tickets, *, status=None, offset=0, limit=20):
    """Return copied tickets in id order, optionally for one or more statuses."""
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if type(limit) is not int or not 0 <= limit <= 100:
        raise ValueError("limit must be an integer from 0 to 100")

    statuses = None
    if status is not None:
        if not isinstance(status, str):
            raise ValueError("unknown status")
        statuses = set()
        for part in status.split(","):
            part = part.strip()
            if not part or part not in VALID_STATUSES:
                raise ValueError("unknown status")
            statuses.add(part)

    selected = [
        ticket
        for ticket in tickets
        if statuses is None or ticket["status"] in statuses
    ]
    selected.sort(key=lambda ticket: ticket["id"])
    return [dict(ticket) for ticket in selected[offset : offset + limit]]
