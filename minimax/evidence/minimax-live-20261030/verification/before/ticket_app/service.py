"""Ticket query baseline: one status, stable ordering and pagination."""

VALID_STATUSES = frozenset({"open", "in_progress", "done"})


def list_tickets(tickets, *, status=None, offset=0, limit=20):
    """Return copied tickets in id order, optionally for one exact status."""
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if type(limit) is not int or not 0 <= limit <= 100:
        raise ValueError("limit must be an integer from 0 to 100")
    if status is not None and (not isinstance(status, str) or status not in VALID_STATUSES):
        raise ValueError("unknown status")
    selected = [ticket for ticket in tickets if status is None or ticket["status"] == status]
    selected.sort(key=lambda ticket: ticket["id"])
    return [dict(ticket) for ticket in selected[offset : offset + limit]]
