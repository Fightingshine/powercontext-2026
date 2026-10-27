"""订单履约领域模型：订单、状态与渠道。

规格来源：``specs/SPEC-order-lifecycle.md``。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class OrderStatus(str, Enum):
    """订单状态机允许的状态取值。"""

    CREATED = "created"
    PAID = "paid"
    SHIPPED = "shipped"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class Channel(str, Enum):
    """下单渠道取值。"""

    APP = "app"
    WEB = "web"
    MINI_PROGRAM = "mini_program"
    OPEN_API = "open_api"


@dataclass(frozen=True)
class Order:
    """一条订单记录。

    金额统一使用整数分表示（SPEC-L-002），避免浮点误差。
    """

    order_id: str
    customer_id: str
    channel: str
    status: str
    amount_cents: int
    created_at: datetime
