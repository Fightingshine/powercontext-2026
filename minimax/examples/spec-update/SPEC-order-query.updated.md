# SPEC-order-query 订单查询规格

规格驱动开发（SDD）条目格式：每条规格包含唯一编号、规则正文、涉及符号与相关测试。
上下文模块依赖这三个字段把规格、代码和测试关联起来。

## SPEC-Q-001 订单列表默认排序
- 规则：`OrderRepository.list_orders` 未显式指定排序时，返回结果按 `created_at` 倒序（最新在前）。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_repository_regression.py

## SPEC-Q-002 订单列表按状态筛选
- 规则：`OrderRepository.list_orders` 支持 `status` 过滤参数；`status` 为 None 时不按状态过滤。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_repository_regression.py

## SPEC-Q-003 订单列表按渠道筛选
- 规则：`OrderRepository.list_orders` 必须支持 `channel` 过滤参数；未提供 `channel` 时返回全部渠道的订单；当 `channel` 为空字符串或仅含空白时，等价于未提供该筛选条件。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_filters_target.py

## SPEC-Q-004 渠道取值归一化
- 规则：`channel` 参与比较前必须去除首尾空白并转为小写；`channel` 为空字符串或仅含空白时，等价于未提供该筛选条件。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_filters_target.py

## SPEC-Q-005 多条件组合筛选
- 规则：`status`、`customer_id` 与 `channel` 多个筛选条件同时给出时按 AND 组合，全部满足的订单才返回。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_filters_target.py

## SPEC-Q-006 渠道筛选与排序的先后关系
- 规则：渠道筛选只影响"哪些订单被选中"，不改变选中结果的排序；排序仍按 `created_at` 倒序。
- 相关符号：OrderRepository.list_orders
- 相关测试：tests/test_order_filters_target.py
