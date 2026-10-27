"""Fixed target cases: ticket status unions and pagination after filtering."""

import json
from pathlib import Path

import pytest
from ticket_app.service import list_tickets

DATA = json.loads((Path(__file__).resolve().parent.parent / "data/tickets.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("open,done", [1, 2, 4, 5, 6]),
        ("done,in_progress", [2, 3, 5]),
        ("open,in_progress,done", [1, 2, 3, 4, 5, 6]),
        (" open , done ", [1, 2, 4, 5, 6]),
        ("open,open,done,open", [1, 2, 4, 5, 6]),
        (" done ", [2, 5]),
    ],
)
def test_status_union(status, expected):
    assert [ticket["id"] for ticket in list_tickets(DATA, status=status)] == expected


def test_filter_before_pagination():
    result = list_tickets(DATA, status="open,done", offset=1, limit=2)
    assert [ticket["id"] for ticket in result] == [2, 4]


@pytest.mark.parametrize("status", ["", " ", "open,,done", ",open", "done,", "OPEN", "closed", 7, []])
def test_invalid_status(status):
    with pytest.raises(ValueError):
        list_tickets(DATA, status=status)
