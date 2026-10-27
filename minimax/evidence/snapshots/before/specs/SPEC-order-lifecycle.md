# SPEC-order-lifecycle 订单履约规格

## SPEC-L-001 订单状态流转白名单
- 规则：订单只能按白名单流转；终态（`completed`、`cancelled`）不再接受任何状态变更。
- 相关符号：OrderService.advance
- 相关测试：tests/test_order_service_regression.py

## SPEC-L-002 金额以整数分表示
- 规则：订单金额使用整数分存储与计算，不使用浮点数。
- 相关符号：OrderService.advance
- 相关测试：tests/test_order_service_regression.py

## SPEC-L-003 未知订单必须报错
- 规则：对不存在的订单执行状态变更时抛出 `KeyError`。
- 相关符号：OrderService.advance
- 相关测试：tests/test_order_service_regression.py
