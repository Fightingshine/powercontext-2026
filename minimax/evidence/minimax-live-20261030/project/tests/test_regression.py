"""Existing ticket query behavior that a multi-status change must preserve."""

import copy
import json
from pathlib import Path

import pytest
from ticket_app.service import list_tickets

DATA = json.loads((Path(__file__).resolve().parent.parent / "data/tickets.json").read_text(encoding="utf-8"))


def test_unfiltered_order():
    assert [row["id"] for row in list_tickets(DATA)] == [1, 2, 3, 4, 5, 6]


@pytest.mark.parametrize(("status", "expected"), [("open", [1, 4, 6]), ("done", [2, 5]), ("in_progress", [3])])
def test_single_status(status, expected):
    assert [row["id"] for row in list_tickets(DATA, status=status)] == expected


def test_pagination():
    assert [row["id"] for row in list_tickets(DATA, offset=2, limit=2)] == [3, 4]


def test_empty_and_out_of_range():
    assert list_tickets([]) == []
    assert list_tickets(DATA, offset=100) == []
    assert list_tickets(DATA, limit=0) == []


def test_input_and_output_are_independent():
    original = copy.deepcopy(DATA)
    result = list_tickets(DATA)
    result[0]["status"] = "changed"
    assert DATA == original


@pytest.mark.parametrize(
    "kwargs",
    [
        {"offset": -1},
        {"offset": 0.5},
        {"offset": True},
        {"limit": -1},
        {"limit": 101},
        {"limit": 1.5},
        {"limit": False},
    ],
)
def test_invalid_pagination(kwargs):
    with pytest.raises(ValueError):
        list_tickets(DATA, **kwargs)
