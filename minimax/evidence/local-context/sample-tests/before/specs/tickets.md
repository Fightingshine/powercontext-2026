# 工单查询有效规格

## TICKET-1 · status 多状态筛选
`ticket_app.service.list_tickets` 的 status 参数扩展为英文逗号分隔的状态字符串。
可用状态为 open、in_progress、done。多个状态按并集筛选，忽略两侧空白并去重。
例如 status=" open,done,open " 应返回 open 或 done 的所有 ticket，再执行 pagination。

## TICKET-2 · status 边界输入
status=None 表示不筛选。status 为空字符串、仅有空白、包含空片段或未知状态时抛出 ValueError。
例如 "open,,done"、",open"、"done,"、"OPEN"、"closed" 均为非法输入，不做大小写转换。
非字符串且非 None 的 status 也抛出 ValueError。

## TICKET-3 · pagination、offset 与 limit
ticket 必须按整数 id 升序排列，status 筛选发生在 pagination 之前。
offset 为非负整数，limit 为 0—100 的整数，bool 不作为整数接受；非法参数抛出 ValueError。
默认 offset=0、limit=20，limit=0 返回空列表。

## TICKET-4 · test_regression 兼容约束
保持 status=None、单个合法状态、空集合、越界 offset、排序及分页行为。
不得修改输入 ticket 列表或 ticket 字典；返回的字典应为独立浅拷贝。
数据位于 data/tickets.json，目标测试 tests/test_target.py，回归测试 tests/test_regression.py。
不得修改测试断言、样例数据或 CLI 协议使测试通过。
