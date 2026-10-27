# 验证样例 · RecallCoach

本文件给出可复现的验收步骤。所有数据均为虚构课程笔记，不涉及真实个人信息。

## 0. 前置条件

- PowerContext 服务已启动：`curl -s http://127.0.0.1:18880/health/ready` 返回 200
- 依赖已安装：`pip install -r requirements.txt`
- 嵌入模型已下载：`python scripts/fetch_model.py`
- 建议使用独立数据库目录，避免与正在运行的应用争用 seekdb 文件锁

## 1. 一键验收

```bash
python scripts/verify_demo.py --db /tmp/reviewcoach-verify --fresh --learner 验收同学 --days 5 --minutes 45
```

预期输出（节选）：

```text
[OK]   PowerContext 服务可访问
[OK]   创建/复用学习者 Scope
[OK]   示例资料写入 seekdb
[OK]   三门课程均已建立章节
[OK]   seekdb 混合检索命中相关内容
[OK]   回答包含检索证据与出处
[OK]   按课程过滤的混合检索生效
[OK]   根据资料生成自测题
[OK]   PowerContext 保存薄弱点与偏好
[OK]   记忆可被解析为学习画像
[OK]   PowerContext 召回记忆上下文
[OK]   薄弱点记忆影响出题顺序
[OK]   复习计划优先安排薄弱点
结果：13/13 项通过
```

报告写入 `docs/verification-report.json`（可用 `--report` 改路径）。

## 2. 初始数据

`data/samples/` 下有三份 Markdown 笔记：

| 课程 | 文件 | 知识块 | 章节示例 |
| --- | --- | --- | --- |
| 计算机网络 | 计算机网络.md | 10 | TCP 三次握手、拥塞控制、HTTP 与 HTTPS、DNS 解析 |
| 数据库系统 | 数据库系统.md | 9 | 事务与 ACID、隔离级别、索引与 B+ 树 |
| 操作系统 | 操作系统.md | 11 | 进程与线程、处理机调度、死锁、虚拟内存 |

## 3. 界面验收步骤

启动应用：`bash scripts/start_app.sh`，打开 <http://127.0.0.1:18881>。

1. **资料库**：右上角点击“载入示例资料”，应看到 3 份资料、30 个知识块、3 门课程。
2. **智能问答**：输入“为什么 TCP 需要三次握手，两次不够吗？”，点击提问。
   - 预期：回答包含三次握手的定义与“两次不够”的原因，并出现 `[1] [2]` 引用标记。
   - 预期：下方引用卡片显示课程、章节、融合距离与原文片段。
   - 预期：技术证据流出现 `seekdb 混合检索` 记录。
3. **自测训练**：选择 5 题并生成。
   - 预期：题目覆盖至少两门课程；如果已有薄弱点记忆，顶部会出现“PowerContext 记忆已参与出题”。
   - 点击“显示参考答案”，再点击“不会”或“有点模糊”。
   - 预期：卡片出现“已写入记忆：薄弱点｜……”与下次复习日期。
   - 完成全部题目后出现本轮小结。
4. **复习计划**：填写 5 天、45 分钟，点击生成。
   - 预期：首日优先出现刚才标记的薄弱章节，带“薄弱点优先”标签。
   - 预期：“PowerContext 本次提供给计划的记忆”列出薄弱点原文。
   - 预期：第二天/第三天的主题不重复。
5. **记忆中心**：应看到薄弱点、已掌握、复习偏好、进度与计划记录。
   - 预期：Scope 标识、记忆条数与列表一致。
6. **重启复用**：停止并重启 PowerContext 后刷新记忆中心，原有记忆仍应存在；再次生成计划仍会优先薄弱点。

## 4. 指定技术作用证据

### seekdb

- 知识写入：`app/seekdb_store.py` 的 `upsert_documents`，集合含 `VECTOR(512)` 与 IK 全文索引。
- 混合检索：`hybrid_search(query={"where_document": ...}, knn=..., rank={"rrf": ...})`，RRF 窗口 60。
- 可核对输出：回答的引用卡片、`retrieval.distances`、`/api/evidence` 中的 `seekdb` 事件。

### PowerContext

- 记忆写入：自测评分触发 `POST /v1/memory/remember`，kind 为 `weak_point` 或 `mastered`；会话结束写入 `progress`；计划写入 `preference` 与 `plan`。
- 记忆召回：提问与计划前调用 `POST /v1/context/prepare`；计划的“PowerContext 本次提供给计划的记忆”直接展示召回内容。
- 记忆复用：`make_quiz` 使用薄弱点调整出题顺序；`build_plan` 将薄弱章节排到首日。
- 可核对输出：`/api/memory/{learner}`、`/api/evidence` 中的 `powercontext` 事件。

## 5. 失败排查

| 现象 | 处理 |
| --- | --- |
| `无法连接 PowerContext` | 先启动服务，确认 `POWERCONTEXT_URL` |
| `无法打开 seekdb` | 应用可能正占用数据库；停止应用，或用 `--db` 指定新目录 |
| 启动即报 `ONNX 模型不可用` | 执行 `python scripts/fetch_model.py`；此时应用会回退到哈希向量 |
| 端口无法访问 | Windows 保留了部分端口；换端口或检查排除区间 |
| 计划没有优先薄弱点 | 确认自测评分已写入，且召回查询包含薄弱点章节名 |
