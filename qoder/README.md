# RecallCoach · 期末复习教练

> Qoder × OceanBase 2026 生态赛题作品 · 用 seekdb + PowerContext 做一个越用越懂你的复习教练。
>
> 项目网站：https://recallcoach-xs3zjqanc1a.qoder.website （Qoder Sites，公开访问）

RecallCoach 把课程笔记、讲义和复习提纲变成一个可检索、会记忆的知识库：

- **seekdb** 负责知识块的存储与检索：本地中文向量（bge-small-zh）+ IK 全文索引 + RRF 混合排序 + 课程过滤。
- **PowerContext** 负责学习者记忆：薄弱点、已掌握知识点、复习进度、每日时长/冲刺天数偏好；每次提问、自测、排计划前都会召回并复用。
- 前端是一个本地 Web 应用：资料导入、带出处的问答、自测训练、复习计划、记忆中心、技术证据流。

项目不调用任何外部模型 API，嵌入模型在本地 CPU 上通过 ONNX Runtime 推理。

![资料库](docs/screenshots/01-library.png)

## 1. 解决的问题

期末复习时，资料散落在 PPT、笔记和聊天记录里：找知识点要来回翻文件，错题过后就忘，复习计划凭感觉排。RecallCoach 用两件事改善这个流程：

1. **找得到**：把资料切块写入 seekdb，提问时同时做语义向量与关键词全文召回，回答直接给出原文出处。
2. **记得住**：自测时标记“模糊/不会”，PowerContext 记录薄弱点；下次出题优先覆盖它们，复习计划把这些章节排在前面。

## 2. 核心功能

| 功能 | 说明 | 使用的技术 |
| --- | --- | --- |
| 资料导入 | 上传 Markdown/TXT/PDF 或粘贴笔记，按标题自动分章、切块 | seekdb 写入 |
| 智能问答 | 混合检索 Top 候选，抽取原文句子组织回答，附引用卡片与融合距离 | seekdb HNSW + IK 全文 + RRF |
| 自测训练 | 从资料生成填空/回忆题，自评“掌握/模糊/不会” | seekdb 检索 + 规则出题 |
| 记忆中心 | 展示薄弱点、已掌握、偏好、进度；全部来自 PowerContext | PowerContext 原子记忆 |
| 复习计划 | 按薄弱点优先、每日时长与冲刺天数排日程；偏好会自动复用 | PowerContext 记忆召回 |
| 技术证据流 | 展示最近的 seekdb 检索与 PowerContext 读写记录 | 便于评审核对 |

## 3. 架构

```text
浏览器 (app/templates + static)
        │ JSON / FormData
        ▼
FastAPI (app/main.py)
        ├── app/ingest.py         PDF/Markdown 解析、标题分章、重叠切块
        ├── app/embedder.py       bge-small-zh-v1.5 ONNX（512 维，本地 CPU）
        ├── app/seekdb_store.py   study_chunks 集合：VECTOR(512) + FULLTEXT(IK)
        ├── app/coach.py          抽取式回答、出题、复习计划、记忆解析
        └── app/memory.py         PowerContext HTTP：Scope / remember / prepare
        ▼
seekdb 嵌入式引擎 (~/.local/share/obobob/runtime/review-coach/seekdb)
PowerContext 服务 (http://127.0.0.1:18880)
```

### 技术分工

- **seekdb**：知识块的持久化与混合检索。集合 `study_chunks` 包含 `VECTOR(512)`、`DOCUMENT`、`METADATA`，建立 HNSW cosine 向量索引与 IK 中文全文索引；查询使用 `hybrid_search` 的 RRF 融合，并支持 `course` 元数据过滤。回答中的引用、融合距离、检索模式都直接来自 seekdb 返回结果。
- **PowerContext**：学习者 Scope 与原子记忆。每次自测评分写入 `weak_point` / `mastered`，会话结束写入 `progress`，生成计划时写入 `preference` / `plan`；提问与排计划前调用 `/v1/context/prepare` 召回相关记忆。记忆写入后即使服务重启仍可召回，下一次出题顺序与计划优先级会随记忆变化。
- **Qoder**：本项目的需求拆解、编码、调试、验证与站点发布均在 Qoder 中完成，开发记录见 [docs/QODER_DEV_LOG.md](docs/QODER_DEV_LOG.md)。

## 4. 运行说明

### 4.1 环境要求

- Linux（推荐 WSL2 Ubuntu 20.04+）或 macOS，Python 3.12
- 已安装并能够启动 [PowerContext](https://github.com/oceanbase/powercontext) 服务（HTTP API 可用）
- `seekdb` 通过 `pyseekdb` 嵌入式引擎使用，无需额外数据库进程
- 首次运行需联网下载一次嵌入模型（约 24 MB），之后完全离线

### 4.2 安装依赖

在本目录（`qoder/`）执行：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

如果使用本届大赛的本地环境，可以直接复用已有虚拟环境：

```bash
/home/liuyao/.local/share/obobob/venv/bin/python -m pip install -r requirements.txt
```

### 4.3 启动 PowerContext

按 PowerContext 官方说明启动服务，默认地址 `http://127.0.0.1:18880`。在本届大赛提供的本地环境中：

```powershell
Set-Location 'E:\Documents\GitHub\obobob'
.\dev.ps1 start
```

或在 WSL 中：

```bash
bash /mnt/e/Documents/GitHub/obobob/scripts/dev.sh start
curl -s http://127.0.0.1:18880/health/ready
```

如果 PowerContext 使用其它地址，请设置：

```bash
export POWERCONTEXT_URL=http://127.0.0.1:18880
```

### 4.4 下载嵌入模型（仅首次）

```bash
python scripts/fetch_model.py
```

脚本从 ModelScope 下载 `Xenova/bge-small-zh-v1.5` 的 `onnx/model_quantized.onnx` 与分词配置，保存到 `assets/models/bge-small-zh-v1.5/`（该目录不提交到 Git）。下载失败时可手动从 Hugging Face 镜像获取同名文件放入该目录。

### 4.5 导入示例资料

```bash
python scripts/ingest_samples.py --fresh
```

示例包含计算机网络、数据库系统、操作系统三门课程，共 30 个知识块。也可以启动应用后在页面右上角点击“载入示例资料”。

### 4.6 启动应用

```powershell
# Windows PowerShell：脚本会转到 WSL 中启动（seekdb/PowerContext 运行在 WSL）
.\scripts\start_app.ps1
```

```bash
# Linux / macOS
bash scripts/start_app.sh
# 或直接启动
python -m uvicorn app.main:app --host 127.0.0.1 --port 18881
```

浏览器打开 <http://127.0.0.1:18881>。默认端口 `18881`；如需修改：

```bash
PORT=18900 bash scripts/start_app.sh
```

> 不要把服务绑定到 `0.0.0.0`。应用没有账户体系，只适合本机学习使用。Windows 下如果端口无法访问，请换一个未被系统保留的端口（`netsh interface ipv4 show excludedportrange protocol=tcp`）。

### 4.7 数据目录

默认：

```text
~/.local/share/obobob/runtime/review-coach/
├── seekdb/          # seekdb 数据（知识块与向量）
└── scopes.json      # 学习者名称到 PowerContext Scope 的映射
```

可用环境变量覆盖：

| 变量 | 作用 |
| --- | --- |
| `RECALLCOACH_DATA` | 数据根目录 |
| `RECALLCOACH_SEEKDB` | seekdb 数据目录 |
| `RECALLCOACH_MODEL` | 嵌入模型目录 |
| `POWERCONTEXT_URL` | PowerContext 服务地址 |

删除数据目录会清空本地知识库；PowerContext 中的记忆位于其自身的数据目录，需要按 PowerContext 的方式清理。

## 5. 验证样例

一键验证（需要 PowerContext 已启动；如果应用正在运行，请先停止，或使用 `--db` 指定另一个目录）：

```bash
python scripts/verify_demo.py --db /tmp/reviewcoach-verify --fresh
```

验证覆盖 13 项检查：PowerContext 连通、Scope 创建、示例数据写入、三门课程章节、混合检索命中、回答与引用、课程过滤、出题、记忆写入与解析、上下文召回、薄弱点影响出题、薄弱点优先排入计划。完整步骤与预期结果见 [docs/VERIFICATION.md](docs/VERIFICATION.md)，最近一次报告见 [docs/verification-report.json](docs/verification-report.json)。

本项目最近一次验收结果：

```text
结果：13/13 项通过（首次加载嵌入模型约 10s，重复运行约 5s）
external_model_calls: 0
```

## 6. 界面预览

| | |
| --- | --- |
| ![问答](docs/screenshots/02-ask.png) | ![自测](docs/screenshots/03-quiz.png) |
| ![计划](docs/screenshots/05-plan.png) | ![记忆](docs/screenshots/06-memory.png) |

## 7. HTTP API 摘要

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/status` | seekdb/PowerContext/嵌入模型状态 |
| POST | `/api/seed` | 写入示例资料 |
| POST | `/api/materials/text` | 导入粘贴文本 |
| POST | `/api/materials/file` | 导入 Markdown/TXT/PDF |
| GET | `/api/materials` | 课程、资料、知识块统计 |
| POST | `/api/ask` | 混合检索问答（带引用与记忆上下文） |
| POST | `/api/quiz` | 生成自测题（薄弱点优先） |
| POST | `/api/quiz/grade` | 保存自评结果到 PowerContext |
| POST | `/api/session/summary` | 保存一次自测的进度记忆 |
| POST | `/api/plan` | 生成复习计划（召回记忆与偏好） |
| GET | `/api/memory/{learner}` | 记忆画像与明细 |
| GET | `/api/evidence` | 最近的技术证据流 |

## 8. 目录结构

```text
qoder/
├── app/                     # FastAPI 应用
│   ├── main.py              # 路由与业务流程
│   ├── seekdb_store.py      # seekdb 集合、写入、混合检索
│   ├── embedder.py          # bge-small-zh ONNX 嵌入
│   ├── memory.py            # PowerContext HTTP 客户端
│   ├── coach.py             # 抽取式回答/出题/计划
│   ├── ingest.py            # 解析与分块
│   ├── templates/index.html
│   └── static/              # 样式与前端逻辑
├── data/samples/            # 三门课程示例笔记
├── scripts/
│   ├── fetch_model.py       # 下载本地嵌入模型
│   ├── ingest_samples.py    # 导入示例资料
│   ├── verify_demo.py       # 端到端验收
│   ├── start_app.sh         # 启动脚本
│   └── capture_screenshots.py
├── docs/                    # 开发记录、验证报告、截图
├── site/                    # Qoder Sites 展示网站源码（已发布）
├── requirements.txt
└── SUBMISSION.md            # 提交材料清单
```

## 9. 已知限制

- 回答是抽取式组织，不调用生成式大模型；它保证每句话都能回到原文，但不会像 LLM 一样自由改写。
- 出题基于定义句与章节术语的规则抽取，题型为填空与回忆；题目质量受资料写法影响。
- 讨论、代码与数学公式较多的资料，分块与全文检索效果会下降。
- 单机单用户设计；PowerContext 与本应用都只监听本机回环地址。
- PDF 仅做文本抽取，扫描版 PDF 需要先 OCR。

## 10. 隐私与凭据

- 不收集遥测，不调用外部模型 API；嵌入在本地 CPU 完成。
- 示例学习者与记忆均为虚构数据；使用真实资料时请注意本地数据目录的访问权限。
- 仓库与文档中不包含 API Key、密码或访问令牌。
