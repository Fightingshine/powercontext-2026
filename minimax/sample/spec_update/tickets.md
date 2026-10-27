# 工单查询更新规格

## TICKET-1 · status 多状态筛选
`ticket_app.service.list_tickets` 的 status 参数支持英文逗号分隔的状态字符串。
可用状态为 open、in_progress、done；多个状态取并集，去除两侧空白并去重。

## TICKET-2 · status 边界输入
status=None 不筛选。空字符串、空白、空片段、未知状态、非字符串均抛出 ValueError。

## TICKET-3 · pagination、offset 与 limit
ticket 按整数 id 升序排列，status 筛选发生在 pagination 之前。
新的最大 limit 为 50（取代原来的 100），默认 offset=0、limit=20。
offset 必须为非负整数，limit 必须为 0—50 的整数，不接受 bool。
这是规格变更检索样例，尚未要求 baseline 或参考实现通过新 limit 约束。

## TICKET-4 · test_regression 兼容约束
保持单状态、无筛选、空集合、排序及输入不变；修改仍应覆盖 tests/test_target.py 与 tests/test_regression.py。
