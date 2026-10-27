"""Handwritten reference for testing the sample; not a MiniMax-generated change."""

VALID_STATUSES = frozenset({"open", "in_progress", "done"})


def list_tickets(tickets, *, status=None, offset=0, limit=20):
    """Return copied tickets, filtering by a comma-separated union before pagination."""
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if type(limit) is not int or not 0 <= limit <= 100:
        raise ValueError("limit must be an integer from 0 to 100")
    statuses = None
    if status is not None:
        if not isinstance(status, str):
            raise ValueError("status must be a string or None")
        statuses = {part.strip() for part in status.split(",")}
        if not statuses or not statuses <= VALID_STATUSES:
            raise ValueError("unknown or empty status")
    selected = [ticket for ticket in tickets if statuses is None or ticket["status"] in statuses]
    selected.sort(key=lambda ticket: ticket["id"])
    return [dict(ticket) for ticket in selected[offset : offset + limit]]
