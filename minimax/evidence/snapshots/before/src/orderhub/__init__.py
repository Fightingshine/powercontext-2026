"""orderhub：订单履约业务工程的最小可运行实现。

本包是本次赛题的"业务工程"：它有明确的规格（``specs/``）、可运行的源码
（``src/orderhub/``）和自动化测试（``tests/``）。赛题要求的局部修改
（订单列表按渠道筛选）落在 ``orderhub.repository.OrderRepository.list_orders``。
"""

from .models import Channel, Order, OrderStatus
from .repository import OrderRepository
from .service import OrderService

__all__ = ["Channel", "Order", "OrderRepository", "OrderService", "OrderStatus"]
__version__ = "1.0.0"
