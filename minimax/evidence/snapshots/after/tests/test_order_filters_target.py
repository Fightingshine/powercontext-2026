"""目标功能测试：订单列表按渠道筛选。

对应规格：SPEC-Q-003（按渠道筛选）、SPEC-Q-004（渠道取值归一化）、
SPEC-Q-005（多条件 AND 组合）。

验收要求：**修改前**同一组用例因目标行为未实现而失败；**修改后**全部通过。
测试集在修改前后保持一致，不允许通过删改断言让其通过。
"""

from __future__ import annotations

from orderhub.repository import OrderRepository


def test_list_orders_filters_by_channel(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders(channel="app")]
    assert order_ids == ["O-1003", "O-1001"]


def test_list_orders_channel_filter_normalizes_value(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders(channel="  APP  ")]
    assert order_ids == ["O-1003", "O-1001"]


def test_list_orders_channel_filter_combines_with_status(repository: OrderRepository) -> None:
    paid = repository.list_orders(channel="app", status="paid")
    assert [order.order_id for order in paid] == ["O-1003", "O-1001"]

    created = repository.list_orders(channel="app", status="created")
    assert created == []


def test_list_orders_channel_filter_combines_with_customer(repository: OrderRepository) -> None:
    orders = repository.list_orders(channel="app", customer_id="C-2")
    assert [order.order_id for order in orders] == ["O-1003"]


def test_list_orders_empty_channel_means_no_filter(repository: OrderRepository) -> None:
    assert len(repository.list_orders(channel="")) == 6
    assert len(repository.list_orders(channel="   ")) == 6


def test_list_orders_unknown_channel_returns_empty(repository: OrderRepository) -> None:
    assert repository.list_orders(channel="offline") == []
