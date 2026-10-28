"""订单仓储：订单检索与持久化。

规格来源：``specs/SPEC-order-query.md``。
"""

from __future__ import annotations

from typing import Iterable

from .models import Order


class OrderRepository:
    """内存订单仓储，模拟订单库中的查询行为。

    当前实现覆盖 SPEC-Q-001、SPEC-Q-002、SPEC-Q-003、SPEC-Q-004、SPEC-Q-005：
    默认按创建时间倒序，支持按状态、客户与渠道筛选，多个条件按 AND 组合。
    """

    def __init__(self, orders: Iterable[Order] | None = None) -> None:
        self._orders: list[Order] = list(orders or [])

    def list_orders(
        self,
        status: str | None = None,
        customer_id: str | None = None,
        channel: str | None = None,
    ) -> list[Order]:
        """按状态、客户与渠道筛选订单，默认按创建时间倒序返回。"""
        normalized_channel = channel.strip().lower() if channel is not None else None
        if not normalized_channel:
            normalized_channel = None

        selected = [
            order
            for order in self._orders
            if (status is None or order.status == status)
            and (customer_id is None or order.customer_id == customer_id)
            and (
                normalized_channel is None
                or str(order.channel).strip().lower() == normalized_channel
            )
        ]
        selected.sort(key=lambda order: order.created_at, reverse=True)
        return selected

    def get_order(self, order_id: str) -> Order | None:
        """按订单号取回订单；不存在时返回 None。"""
        for order in self._orders:
            if order.order_id == order_id:
                return order
        return None

    def replace(self, order: Order) -> None:
        """用同订单号的新记录覆盖旧记录（状态流转使用）。"""
        for index, existing in enumerate(self._orders):
            if existing.order_id == order.order_id:
                self._orders[index] = order
                return
        raise KeyError(f"订单不存在: {order.order_id}")

    def all_orders(self) -> list[Order]:
        """返回全部订单（按创建时间倒序）。"""
        return sorted(self._orders, key=lambda order: order.created_at, reverse=True)
