"""回归测试：订单履约状态流转（SPEC-L-001、SPEC-L-002、SPEC-L-003）。

这些用例在本次代码修改之前和之后都必须通过。
"""

from __future__ import annotations

import pytest

from orderhub.models import OrderStatus
from orderhub.service import OrderService


def test_advance_paid_to_shipped(service: OrderService) -> None:
    updated = service.advance("O-1001", OrderStatus.SHIPPED.value)
    assert updated.status == OrderStatus.SHIPPED.value


def test_advance_rejects_illegal_transition(service: OrderService) -> None:
    with pytest.raises(ValueError):
        service.advance("O-1001", OrderStatus.COMPLETED.value)


def test_completed_order_is_terminal(service: OrderService) -> None:
    with pytest.raises(ValueError):
        service.advance("O-1005", OrderStatus.CANCELLED.value)


def test_cancel_created_order(service: OrderService) -> None:
    updated = service.cancel("O-1002")
    assert updated.status == OrderStatus.CANCELLED.value


def test_cancelled_order_is_terminal(service: OrderService) -> None:
    with pytest.raises(ValueError):
        service.advance("O-1006", OrderStatus.PAID.value)


def test_advance_unknown_order_raises_key_error(service: OrderService) -> None:
    with pytest.raises(KeyError):
        service.advance("O-9999", OrderStatus.PAID.value)


def test_amount_is_stored_as_integer_cents(repository) -> None:
    order = repository.get_order("O-1001")
    assert order is not None
    assert isinstance(order.amount_cents, int)
    assert order.amount_cents == 12900
