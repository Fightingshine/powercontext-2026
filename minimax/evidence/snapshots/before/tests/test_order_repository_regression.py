"""回归测试：订单仓储既有行为（SPEC-Q-001、SPEC-Q-002）。

这些用例在本次代码修改之前和之后都必须通过。
"""

from __future__ import annotations

from orderhub.repository import OrderRepository


def test_list_orders_default_order_is_created_at_desc(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders()]
    assert order_ids == ["O-1006", "O-1005", "O-1004", "O-1003", "O-1002", "O-1001"]


def test_list_orders_filters_by_status(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders(status="paid")]
    assert order_ids == ["O-1003", "O-1001"]


def test_list_orders_filters_by_customer(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders(customer_id="C-2")]
    assert order_ids == ["O-1004", "O-1003"]


def test_list_orders_without_filters_returns_all(repository: OrderRepository) -> None:
    assert len(repository.list_orders()) == 6


def test_list_orders_unknown_status_returns_empty(repository: OrderRepository) -> None:
    assert repository.list_orders(status="not-a-status") == []


def test_get_order_returns_none_for_unknown_id(repository: OrderRepository) -> None:
    assert repository.get_order("O-9999") is None


def test_get_order_returns_matching_order(repository: OrderRepository) -> None:
    order = repository.get_order("O-1002")
    assert order is not None
    assert order.customer_id == "C-1"
