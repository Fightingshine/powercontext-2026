# 开发任务上下文

- 任务编号：T-001
- 任务描述：订单列表查询需要支持按渠道（channel）筛选；渠道取值比较前要归一化；与状态、客户等筛选条件按 AND 组合。
- 业务工程：orderhub
- 生成时间：2026-10-28T05:05:59+08:00

## 一、适用的规格条目

### SPEC-Q-005 多条件组合筛选
- 来源：`specs/SPEC-order-query.md`
- 规则：`status`、`customer_id` 与 `channel` 多个筛选条件同时给出时按 AND 组合，全部满足的订单才返回。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_filters_target.py

### SPEC-Q-003 订单列表按渠道筛选
- 来源：`specs/SPEC-order-query.md`
- 规则：`OrderRepository.list_orders` 必须支持 `channel` 过滤参数；未提供 `channel` 时返回全部渠道的订单；当 `channel` 为空字符串或仅含空白时，等价于未提供该筛选条件。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_filters_target.py

### SPEC-Q-004 渠道取值归一化
- 来源：`specs/SPEC-order-query.md`
- 规则：`channel` 参与比较前必须去除首尾空白并转为小写；`channel` 为空字符串或仅含空白时，等价于未提供该筛选条件。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_filters_target.py

### SPEC-Q-002 订单列表按状态筛选
- 来源：`specs/SPEC-order-query.md`
- 规则：`OrderRepository.list_orders` 支持 `status` 过滤参数；`status` 为 None 时不按状态过滤。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_repository_regression.py

### SPEC-Q-001 订单列表默认排序
- 来源：`specs/SPEC-order-query.md`
- 规则：`OrderRepository.list_orders` 未显式指定排序时，返回结果按 `created_at` 倒序（最新在前）。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_repository_regression.py

### SPEC-Q-006 渠道筛选与排序的先后关系
- 来源：`specs/SPEC-order-query.md`
- 规则：渠道筛选只影响"哪些订单被选中"，不改变选中结果的排序；排序仍按 `created_at` 倒序。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_filters_target.py

## 二、需要修改的代码

### `src/orderhub/repository.py` 第 23-45 行 —— OrderRepository.list_orders
- 选中方式：规格条目声明的『相关符号』

```python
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
                or order.channel.strip().lower() == normalized_channel
            )
        ]
        selected.sort(key=lambda order: order.created_at, reverse=True)
        return selected
```

### `src/orderhub/repository.py` 第 1-10 行 —— <module>
- 选中方式：同文件其余定义（补齐上下文）

```python
"""订单仓储：订单检索与持久化。

规格来源：``specs/SPEC-order-query.md``。
"""

from __future__ import annotations

from typing import Iterable

from .models import Order
```

### `src/orderhub/repository.py` 第 13-19 行 —— OrderRepository
- 选中方式：同文件其余定义（补齐上下文）

```python
class OrderRepository:
    """内存订单仓储，模拟订单库中的查询行为。

    当前实现覆盖 SPEC-Q-001、SPEC-Q-002、SPEC-Q-003、SPEC-Q-004、SPEC-Q-005：
    默认按创建时间倒序、支持按状态、客户与渠道筛选，多个条件按 AND 组合。
    """

```

### `src/orderhub/repository.py` 第 20-21 行 —— OrderRepository.__init__
- 选中方式：同文件其余定义（补齐上下文）

```python
    def __init__(self, orders: Iterable[Order] | None = None) -> None:
        self._orders: list[Order] = list(orders or [])
```

### `src/orderhub/repository.py` 第 47-52 行 —— OrderRepository.get_order
- 选中方式：同文件其余定义（补齐上下文）

```python
    def get_order(self, order_id: str) -> Order | None:
        """按订单号取回订单；不存在时返回 None。"""
        for order in self._orders:
            if order.order_id == order_id:
                return order
        return None
```

### `src/orderhub/repository.py` 第 54-60 行 —— OrderRepository.replace
- 选中方式：同文件其余定义（补齐上下文）

```python
    def replace(self, order: Order) -> None:
        """用同订单号的新记录覆盖旧记录（状态流转使用）。"""
        for index, existing in enumerate(self._orders):
            if existing.order_id == order.order_id:
                self._orders[index] = order
                return
        raise KeyError(f"订单不存在: {order.order_id}")
```

### `src/orderhub/repository.py` 第 62-64 行 —— OrderRepository.all_orders
- 选中方式：同文件其余定义（补齐上下文）

```python
    def all_orders(self) -> list[Order]:
        """返回全部订单（按创建时间倒序）。"""
        return sorted(self._orders, key=lambda order: order.created_at, reverse=True)
```

### `src/orderhub/models.py` 第 23-29 行 —— Channel
- 选中方式：任务描述直接检索的补充候选

```python
class Channel(str, Enum):
    """下单渠道取值。"""

    APP = "app"
    WEB = "web"
    MINI_PROGRAM = "mini_program"
    OPEN_API = "open_api"
```

### `src/orderhub/models.py` 第 1-10 行 —— <module>
- 选中方式：任务描述直接检索的补充候选

```python
"""订单履约领域模型：订单、状态与渠道。

规格来源：``specs/SPEC-order-lifecycle.md``。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
```

## 三、用于验证的测试

### `tests/test_order_filters_target.py` 第 1-12 行 —— <module>
- 选中方式：规格条目声明的『相关测试』

```python
"""目标功能测试：订单列表按渠道筛选。

对应规格：SPEC-Q-003（按渠道筛选）、SPEC-Q-004（渠道取值归一化）、
SPEC-Q-005（多条件 AND 组合）。

验收要求：**修改前**同一组用例因目标行为未实现而失败；**修改后**全部通过。
测试集在修改前后保持一致，不允许通过删改断言让其通过。
"""

from __future__ import annotations

from orderhub.repository import OrderRepository
```

### `tests/test_order_filters_target.py` 第 15-17 行 —— test_list_orders_filters_by_channel
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_filters_by_channel(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders(channel="app")]
    assert order_ids == ["O-1003", "O-1001"]
```

### `tests/test_order_filters_target.py` 第 20-22 行 —— test_list_orders_channel_filter_normalizes_value
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_channel_filter_normalizes_value(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders(channel="  APP  ")]
    assert order_ids == ["O-1003", "O-1001"]
```

### `tests/test_order_filters_target.py` 第 25-30 行 —— test_list_orders_channel_filter_combines_with_status
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_channel_filter_combines_with_status(repository: OrderRepository) -> None:
    paid = repository.list_orders(channel="app", status="paid")
    assert [order.order_id for order in paid] == ["O-1003", "O-1001"]

    created = repository.list_orders(channel="app", status="created")
    assert created == []
```

### `tests/test_order_filters_target.py` 第 33-35 行 —— test_list_orders_channel_filter_combines_with_customer
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_channel_filter_combines_with_customer(repository: OrderRepository) -> None:
    orders = repository.list_orders(channel="app", customer_id="C-2")
    assert [order.order_id for order in orders] == ["O-1003"]
```

### `tests/test_order_filters_target.py` 第 38-40 行 —— test_list_orders_empty_channel_means_no_filter
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_empty_channel_means_no_filter(repository: OrderRepository) -> None:
    assert len(repository.list_orders(channel="")) == 6
    assert len(repository.list_orders(channel="   ")) == 6
```

### `tests/test_order_filters_target.py` 第 43-44 行 —— test_list_orders_unknown_channel_returns_empty
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_unknown_channel_returns_empty(repository: OrderRepository) -> None:
    assert repository.list_orders(channel="offline") == []
```

### `tests/test_order_repository_regression.py` 第 1-8 行 —— <module>
- 选中方式：规格条目声明的『相关测试』

```python
"""回归测试：订单仓储既有行为（SPEC-Q-001、SPEC-Q-002）。

这些用例在本次代码修改之前和之后都必须通过。
"""

from __future__ import annotations

from orderhub.repository import OrderRepository
```

### `tests/test_order_repository_regression.py` 第 11-13 行 —— test_list_orders_default_order_is_created_at_desc
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_default_order_is_created_at_desc(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders()]
    assert order_ids == ["O-1006", "O-1005", "O-1004", "O-1003", "O-1002", "O-1001"]
```

### `tests/test_order_repository_regression.py` 第 16-18 行 —— test_list_orders_filters_by_status
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_filters_by_status(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders(status="paid")]
    assert order_ids == ["O-1003", "O-1001"]
```

### `tests/test_order_repository_regression.py` 第 21-23 行 —— test_list_orders_filters_by_customer
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_filters_by_customer(repository: OrderRepository) -> None:
    order_ids = [order.order_id for order in repository.list_orders(customer_id="C-2")]
    assert order_ids == ["O-1004", "O-1003"]
```

### `tests/test_order_repository_regression.py` 第 26-27 行 —— test_list_orders_without_filters_returns_all
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_without_filters_returns_all(repository: OrderRepository) -> None:
    assert len(repository.list_orders()) == 6
```

### `tests/test_order_repository_regression.py` 第 30-31 行 —— test_list_orders_unknown_status_returns_empty
- 选中方式：规格条目声明的『相关测试』

```python
def test_list_orders_unknown_status_returns_empty(repository: OrderRepository) -> None:
    assert repository.list_orders(status="not-a-status") == []
```

### `tests/test_order_repository_regression.py` 第 34-35 行 —— test_get_order_returns_none_for_unknown_id
- 选中方式：规格条目声明的『相关测试』

```python
def test_get_order_returns_none_for_unknown_id(repository: OrderRepository) -> None:
    assert repository.get_order("O-9999") is None
```

### `tests/test_order_repository_regression.py` 第 38-41 行 —— test_get_order_returns_matching_order
- 选中方式：规格条目声明的『相关测试』

```python
def test_get_order_returns_matching_order(repository: OrderRepository) -> None:
    order = repository.get_order("O-1002")
    assert order is not None
    assert order.customer_id == "C-1"
```

## 四、任务状态（来自 PowerContext）

- 任务编号：T-001
- 标题：订单列表按渠道筛选
- 已完成事项：已把 orderhub 的规格、源码与测试导入 seekdb 索引；已按任务描述检索出适用规格条目与相关代码、测试；已用 MiniMax 生成的补丁实现 SPEC-Q-003 / SPEC-Q-004 / SPEC-Q-005；目标功能测试 6 条全部通过；相关回归测试 14 条全部通过
- 待办事项：（无）
- 已有验证结果：
  - `python -m pytest tests/test_order_filters_target.py` → 退出码 0（6 passed）
  - `python -m pytest tests/test_order_repository_regression.py` → 退出码 0（7 passed）
  - `python -m pytest tests/test_order_service_regression.py` → 退出码 0（7 passed）

## 五、PowerContext 准备的历史上下文

- {"code_refs": ["src/orderhub/repository.py:OrderRepository.list_orders"], "done": ["已把 orderhub 的规格、源码与测试导入 seekdb 索引", "已按任务描述检索出适用规格条目与相关代码、测试"], "spec_refs": ["SPEC-Q-003", "SPEC-Q-004", "SPEC-Q-005"], "task_id": "T-001", "test_refs": ["tests/test_order_filters_target.py", "tests/test_order_repository_regression.py"], "title": "订单列表按渠道筛选", "todo": ["用 MiniMax 完成 OrderRepository.list_orders 的渠道筛选改造", "运行目标功能测试与相关回归测试", "把验证结果写回任务状态"], "updated_at": "2026-10-28T05:05:32+08:00", "validation": []}
- {"code_refs": ["src/orderhub/repository.py:OrderRepository.list_orders"], "done": ["已把 orderhub 的规格、源码与测试导入 seekdb 索引", "已按任务描述检索出适用规格条目与相关代码、测试", "已用 MiniMax 生成的补丁实现 SPEC-Q-003 / SPEC-Q-004 / SPEC-Q-005", "目标功能测试 6 条全部通过", "相关回归测试 14 条全部通过"], "spec_refs": ["SPEC-Q-003", "SPEC-Q-004", "SPEC-Q-005"], "task_id": "T-001", "test_refs": ["tests/test_order_filters_target.py", "tests/test_order_repository_regression.py"], "title": "订单列表按渠道筛选", "todo": [], "updated_at": "2026-10-28T05:05:51+08:00", "validation": [{"command": "python -m pytest tests/test_order_filters_target.py", "exit_code": 0, "result": "6 passed"}, {"command": "python -m pytest tests/test_order_repository_regression.py", "exit_code": 0, "result": "7 passed"}, {"command": "python -m pytest tests/test_order_service_regression.py", "exit_code": 0, "result": "7 passed"}]}

## 六、执行要求

1. 只修改上面第二节列出的代码文件，不要改动测试文件。
2. 修改必须满足第一节的每一条规格规则。
3. 输出使用 `<<<FILE: 相对路径>>>` 包裹的完整文件内容。
4. 不确定的地方不要猜，先说明需要确认什么。