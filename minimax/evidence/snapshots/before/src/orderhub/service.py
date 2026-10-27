"""订单履约服务：状态流转与订单查询入口。

规格来源：``specs/SPEC-order-lifecycle.md``。
"""

from __future__ import annotations

from dataclasses import replace

from .models import Order, OrderStatus
from .repository import OrderRepository

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    OrderStatus.CREATED.value: {OrderStatus.PAID.value, OrderStatus.CANCELLED.value},
    OrderStatus.PAID.value: {OrderStatus.SHIPPED.value, OrderStatus.CANCELLED.value},
    OrderStatus.SHIPPED.value: {OrderStatus.COMPLETED.value},
    OrderStatus.COMPLETED.value: set(),
    OrderStatus.CANCELLED.value: set(),
}


class OrderService:
    """订单履约服务。"""

    def __init__(self, repository: OrderRepository) -> None:
        self._repository = repository

    def advance(self, order_id: str, target_status: str) -> Order:
        """把订单推进到目标状态；非法流转抛 ValueError，未知订单抛 KeyError。"""
        order = self._repository.get_order(order_id)
        if order is None:
            raise KeyError(f"订单不存在: {order_id}")
        if target_status not in ALLOWED_TRANSITIONS.get(order.status, set()):
            raise ValueError(f"订单状态不能从 {order.status} 变更为 {target_status}")
        updated = replace(order, status=target_status)
        self._repository.replace(updated)
        return updated

    def cancel(self, order_id: str) -> Order:
        """取消订单。"""
        return self.advance(order_id, OrderStatus.CANCELLED.value)

    def search(self, **criteria: str | None) -> list[Order]:
        """按条件检索订单（透传给仓储）。"""
        return self._repository.list_orders(**criteria)  # type: ignore[arg-type]
