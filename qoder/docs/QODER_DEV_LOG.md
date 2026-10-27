# Qoder 开发记录 · RecallCoach

- 作品：RecallCoach · 期末复习教练
- 赛题：Build with Qoder——用 Qoder 做一个让学习、科研和工作更高效的项目
- 开发日期：2026-10-27
- 开发工具：Qoder Desktop（Agent 模式，主要开发工作均在 Qoder 会话中完成）
- Qoder 账号 UID：`01a17d63-8dbe-793b-87c5-e2cf4272d2ce`（用于核对站点归属与使用记录）
- 代码目录：`PowerContext/qoder/`
- 项目网站：https://recallcoach-xs3zjqanc1a.qoder.website （Qoder Sites，公开访问）

> 说明：仓库内的 `docs/screenshots/01-library.png` ~ `07-evidence.png` 是 Qoder 驱动浏览器验收时生成的应用截图；`docs/qoder/qoder-01-planning.png` 与 `docs/qoder/qoder-02-deploy-verification.png` 是 Qoder 对话过程的实拍截图。

## 1. 需求拆解（Qoder 完成）

原始需求：完成 Qoder 赛题，交付一个学习/科研提效项目，实际使用 seekdb 或 PowerContext（至少一种），并通过 Qoder Sites 发布公开项目网站。

Qoder 对题目的拆解：

1. 先核对赛题页面的验收标准、提交材料和技术要求，再决定项目形态。
2. 选择“期末复习教练”方向：导入课程资料 → 混合检索问答 → 自测 → 记忆薄弱点 → 生成复习计划。
3. 技术分工：seekdb 做知识存储与混合检索；PowerContext 做学习者记忆；二者都必须真实参与业务流程。
4. 交付物：可运行项目、运行说明、验证样例、Qoder 开发记录、项目网站。
5. 约束：不依赖付费模型；评委可以按说明在本机复现；不提交任何密钥。

## 2. 环境审计与修复（Qoder 完成）

Qoder 先检查了工作区中已有的 OceanBase 大赛环境：

- PowerContext 源码位于 `PowerContext/`，虚拟环境在 `~/.local/share/obobob/venv`。
- 发现 PowerContext 服务启动失败：`ModuleNotFoundError: No module named 'powercontext.cli.app'`。
- 排查发现 `PowerContext/src` 下只剩 `__pycache__`，`.py` 源文件缺失；`src/` 本身未纳入 Git。
- 在本仓库 Git 对象中找到版本对应的上游提交 `cab054dbf`（版本号 `1.4.1.dev0+gcab054dbf`），使用 `git archive cab054dbf src` 恢复 438 个源文件，未改动业务代码。
- 重启 PowerContext，`/health/ready` 返回 200，`scripts/check_powercontext.py` 的记忆写入与召回验证通过。

Qoder 还确认了：

- `pyseekdb` 支持嵌入式 `Client(path=...)`、`Schema`、HNSW 向量索引、IK 全文索引和 `hybrid_search`。
- 默认 bge 模型需要访问 Hugging Face，当前网络不可达；ModelScope 镜像可访问，最终下载 `Xenova/bge-small-zh-v1.5` 的量化 ONNX 模型（约 24 MB），在本地 CPU 推理。

## 3. 主要开发过程

### 3.1 搭建后端

Qoder 生成并迭代了以下模块：

| 文件 | 作用 |
| --- | --- |
| `app/config.py` | 路径、端口、集合名、环境变量 |
| `app/embedder.py` | bge-small-zh ONNX 推理，CLS pooling + L2 归一化；模型缺失时回退哈希向量 |
| `app/ingest.py` | Markdown/TXT/PDF 解析，按标题分章，按句子边界重叠切块 |
| `app/seekdb_store.py` | seekdb 集合创建、知识块 upsert、课程过滤、RRF 混合检索 |
| `app/memory.py` | PowerContext Scope、remember、list、prepare、上下文解析 |
| `app/coach.py` | 抽取式回答、引用、出题、薄弱点解析、复习计划排程 |
| `app/main.py` | FastAPI 路由、参数校验、错误提示 |

关键设计：

- 知识块 metadata 为 `{course, chapter, source, chunk_index}`；集合使用 `VECTOR(512)` + `DOCUMENT` + IK 全文索引，HNSW cosine。
- 检索使用 `hybrid_search(query={"where_document": 查询}, knn={向量}, rank={"rrf": {...}})`；课程过滤同时作用于全文与向量分支。
- 回答不调用生成模型，而是从命中的原文句子中按查询词重叠度、定义句特征与“为什么/原因”意图打分，最多选三句并附 `[n]` 引用，保证可核对。
- 自测题从章节术语与定义句中抽取填空/回忆题；薄弱点章节在出题顺序中优先。
- 复习计划按“薄弱点 → 未掌握 → 其他”排序，每日容量由分钟数推算（30 分钟 1 章、60 分钟 2 章、90 分钟 3 章），并写入 PowerContext 偏好供下次复用。

### 3.2 搭建前端

Qoder 生成了单页界面（原生 HTML/CSS/JS，无构建步骤）：

- 左侧学习者与导航，右侧五个功能区；暖色纸张质感、深绿侧栏。
- 资料库：文件上传、粘贴文本、示例资料一键导入、课程统计。
- 智能问答：问题输入、课程过滤、回答、引用卡片、检索轨迹、记忆笔记。
- 自测训练：生成题目、参考答案、三档自评、记忆写入反馈、会话小结。
- 复习计划：天数/分钟、按记忆优先的日程卡片、PowerContext 返回的记忆原文。
- 记忆中心：薄弱点、已掌握、偏好、进度、计划与 Scope 标识。
- 技术证据流抽屉：展示 seekdb 检索与 PowerContext 读写的最近记录。

### 3.3 调试与修复记录

| 问题 | Qoder 的处理 |
| --- | --- |
| PowerContext 源文件缺失、服务无法启动 | 从 Git 对象恢复对应提交的 `src/`，重启并验证 |
| pyseekdb 默认嵌入维度 384 与 512 维模型冲突 | 显式设置 `embedding_function=None`，由应用提供向量 |
| `hybrid_search` 传字典 `where_document` 触发递归错误 | 改用字符串全文条件，并补充课程元数据过滤 |
| 重叠切块从句子中间开始，回答出现“户端在第三次…” | 改为按完整句子重叠，并在分块时带上章节标题 |
| 出题术语抽取出现“处理机调度是”“需要注意的” | 非贪婪定义句匹配 + 前后缀过滤 + 章节术语优先 |
| 薄弱点记忆没有影响出题 | 调整候选块排序：薄弱章节先进入出题池，验证从 12/13 修到 13/13 |
| 计划页显示“记忆上下文 empty” | 用薄弱点章节名构造召回查询，`prepare` 返回 ready |
| 计划出现重复薄弱点 | 解析记忆时按课程/章节/细节去重 |
| Windows 无法访问 8899 | 端口落在 Windows 保留区间，改用 18881 |
| 系统 curl 发送中文 JSON 被转码 | 改用 UTF-8 文件发送；浏览器前端不受影响 |
| 截图脚本点击后页面滚动，小结不可见 | 截图前 `scroll_into_view_if_needed()` |

### 3.4 验证与截图

最终端到端验证：13/13 通过，首次加载嵌入模型约 9.5 秒，`external_model_calls: 0`。

```text
[OK] PowerContext 服务可访问
[OK] 创建/复用学习者 Scope
[OK] 示例资料写入 seekdb
[OK] 三门课程均已建立章节
[OK] seekdb 混合检索命中相关内容
[OK] 回答包含检索证据与出处
[OK] 按课程过滤的混合检索生效
[OK] 根据资料生成自测题
[OK] PowerContext 保存薄弱点与偏好
[OK] 记忆可被解析为学习画像
[OK] PowerContext 召回记忆上下文
[OK] 薄弱点记忆影响出题顺序
[OK] 复习计划优先安排薄弱点
```

截图由 Qoder 编写的 `scripts/capture_screenshots.py` 驱动本机 Edge（Playwright channel=msedge）完成：

- `docs/screenshots/01-library.png` 资料库
- `docs/screenshots/02-ask.png` 带出处问答
- `docs/screenshots/03-quiz.png` 自测题
- `docs/screenshots/04-quiz-summary.png` 自测小结与记忆写入
- `docs/screenshots/05-plan.png` 薄弱点优先的复习计划
- `docs/screenshots/06-memory.png` 记忆中心
- `docs/screenshots/07-evidence.png` 技术证据流

## 4. Qoder 对话与开发证据截图

以下截图记录了在 Qoder Desktop 中完整推进项目的关键证据：

### 4.1 赛题需求拆解与技术选型规划
![Qoder 需求拆解与规划](qoder/qoder-01-planning.png)
- **过程记录**：在 Qoder 中对大赛生态题进行系统性拆解，规划 seekdb 知识块混合检索与 PowerContext 学习者上下文记忆的分工，明确无外网依赖本地闭环的架构路线。

### 4.2 Qoder Agent 协同编码、站点发布与全自动验收
![Qoder 开发、发布与验收](qoder/qoder-02-deploy-verification.png)
- **过程记录**：
  1. **代码生成与调试**：Qoder 自动化编辑前端与站点页面（`site/index.html`、`site/script.js`、`site/favicon.svg` 等，累计编辑 4 个文件 +1,072 行）。
  2. **站点公开部署**：Qoder 调用 Sites 管理工具完成 `RecallCoach - 期末复习教练`（`recallcoach-xs3zjqanc1a.qoder.website`）的草稿构建与公开发布。
  3. **自动化端到端验收**：通过 Qoder 终端驱动测试脚本，完成 13/13 项端到端验收（包括 seekdb 混合检索、引用标注、PowerContext 记忆写入与出题偏好优先级排程）。
  4. **身份核验一致**：左下角账户与团队队长（刘耀）一致，模型选用 DeepSeek-Flash 高，右侧任务清晰记录 PowerContext 与 seekdb 接口接入全过程。

## 5. Qoder 在开发中的作用

- **需求拆解**：读取赛题页面，提炼验收标准、技术分工与提交材料。
- **环境修复**：定位 PowerContext 源码缺失，利用本地 Git 对象恢复，并验证服务与 API。
- **编码**：生成后端 8 个模块、前端 3 个文件、示例数据、脚本与文档；随后根据运行结果迭代修正。
- **调试**：处理 seekdb Schema 维度、hybrid_search 参数、分块边界、术语抽取、记忆召回、端口保留区间等问题。
- **验证**：编写并运行 13 项端到端检查，驱动浏览器完成主流程并截图。
- **交付**：生成运行说明、验证样例、提交材料清单，并使用 Qoder Sites 发布项目网站。

## 6. 站点发布记录

- 发布方式：Qoder Sites
- 可见范围：任何人都可访问（未登录直接打开验证通过）
- 发布网址：https://recallcoach-xs3zjqanc1a.qoder.website
- 站点源码：`qoder/site/`（与提交到仓库的版本一致）

## 7. 关键对话摘录

以下为本次 Qoder 会话中的关键请求与产出摘要：

1. 用户：完成 Qoder 赛题（附赛题链接），方向选择“期末复习教练”，网站直接创建并发布。
   - Qoder：读取赛题页面，整理验收标准；检查工作区环境；拆解任务。
2. Qoder：修复 PowerContext 源码缺失；验证 seekdb 混合检索、ONNX 嵌入、PowerContext 记忆 API。
3. Qoder：实现后端与前端；导入三门课程示例；运行端到端验收。
4. Qoder：修正分块、术语抽取、薄弱点出题顺序、计划记忆召回等问题；验收 13/13。
5. Qoder：驱动浏览器完成资料库、问答、自测、计划、记忆、证据流主流程并截图。
6. Qoder：编写 README、验证样例、本开发记录与提交材料；发布 Qoder Sites 网站。

（材料已完整补充：Qoder 账号 UID `01a17d63-8dbe-793b-87c5-e2cf4272d2ce`，对话与开发证据见第 4 节。）
