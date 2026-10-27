# orderhub —— 订单履约业务工程

`sddctx` 上下文模块的修改对象。一个可运行、有测试、带规格的最小业务工程。

## 结构

```text
orderhub/
├── specs/                       SDD 规格（规格条目的来源）
│   ├── SPEC-order-query.md      订单查询规格（SPEC-Q-001 ~ SPEC-Q-005）
│   └── SPEC-order-lifecycle.md  订单履约规格（SPEC-L-001 ~ SPEC-L-003）
├── src/orderhub/
│   ├── models.py                领域模型：Order / OrderStatus / Channel
│   ├── repository.py            订单仓储：list_orders / get_order / replace / all_orders
│   └── service.py               履约服务：advance / cancel / search
├── tests/
│   ├── conftest.py              夹具：从 data/seed_orders.json 构造仓储
│   ├── test_order_filters_target.py        目标功能测试（本次新增功能的验收）
│   ├── test_order_repository_regression.py 仓储回归测试
│   └── test_order_service_regression.py    履约回归测试
└── data/seed_orders.json        种子数据（6 条订单）
```

## 运行

```bash
cd business
python -m pytest -v
```

`pyproject.toml` 里配了 `pythonpath = ["src"]`，无需额外安装即可跑测试。
如需以包方式安装：`pip install -e .`。

## 本次修改

给 `OrderRepository.list_orders` 增加 `channel` 筛选参数（SPEC-Q-003 / SPEC-Q-004 / SPEC-Q-005）。

* 修改前：`tests/test_order_filters_target.py` 6 条全部失败，
  原因是 `TypeError: unexpected keyword argument 'channel'`；
* 修改后：6 条全部通过，14 条相关回归测试保持通过。

## 规格条目格式

```markdown
## SPEC-Q-003 订单列表按渠道筛选
- 规则：<行为要求>
- 相关符号：<Class.method 或函数名>
- 相关测试：<tests/ 下的路径>
```

"相关符号"与"相关测试"是上下文模块把规格、代码、测试串起来的依据。
