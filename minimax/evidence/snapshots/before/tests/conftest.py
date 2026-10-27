"""pytest 公共夹具：从种子数据构造订单仓储。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from orderhub.models import Order
from orderhub.repository import OrderRepository
from orderhub.service import OrderService

SEED_PATH = Path(__file__).resolve().parents[1] / "data" / "seed_orders.json"


def load_orders() -> list[Order]:
    """读取种子订单。"""
    raw = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    return [
        Order(
            order_id=item["order_id"],
            customer_id=item["customer_id"],
            channel=item["channel"],
            status=item["status"],
            amount_cents=item["amount_cents"],
            created_at=datetime.fromisoformat(item["created_at"]),
        )
        for item in raw
    ]


@pytest.fixture()
def orders() -> list[Order]:
    return load_orders()


@pytest.fixture()
def repository(orders: list[Order]) -> OrderRepository:
    return OrderRepository(orders)


@pytest.fixture()
def service(repository: OrderRepository) -> OrderService:
    return OrderService(repository)
