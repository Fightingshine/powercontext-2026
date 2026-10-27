# 回声档案：23:17

一场可以回溯的九分钟调查。玩家在雨夜博物馆调查藏品转移事件：每次移动、询问和调查都有明确时间成本，时间归零后可回溯，已发现的证据会保留。找到名字不能直接通关；玩家必须亲自取得三类互相支持的记录，再提出指认。

作品对应 OceanBase 2026 **Dify × OceanBase / Just for Fun** 赛题。交互入口使用 Dify 原生 Chatflow，核心编排由 Dify 完成，seekdb 实际保存并查询游戏资料、玩家进度和逐回合记录。

## 技术分工

```mermaid
flowchart LR
  U[玩家 / Dify 聊天界面] --> C[Dify Code：理解行动、编码请求]
  C --> H[Dify HTTP：提交行动]
  H --> R[规则与证据服务]
  R --> S[(seekdb：线索、进度、幂等回执)]
  H --> F[Dify Code：提取确定事实]
  F --> L[Dify HTTP：调用 DeepSeek API]
  L --> A[Dify Code：检查氛围文本并组合回答]
  A --> U
```

- **Dify 1.18.0**：输入处理、两次 HTTP 调用、重试与故障降级、叙事输入控制、最终回答。交付完整 Chatflow DSL，无第三方 Dify 插件。
- **seekdb**：`echo_evidence` 保存证据原文，`echo_players` 保存玩家状态，`echo_turns` 保存请求哈希和完整回执。每次行动都通过真实 SQL 查询已发现证据，同一事务更新进度和回执。服务重启后继续从数据库读取。
- **Python / FastAPI**：只负责游戏领域规则与数据库事务，提供有界 HTTP 接口。它不代替 Dify 调用模型或呈现整场对话。
- **DeepSeek / deepseek-flash**：通过官方 Chat Completions API 生成一句现场氛围。模型使用非思考模式，每次最多输出160 tokens。它不决定取证、时间、嫌疑人或胜负。事实和状态始终由规则服务输出。模型响应只读取最终正文，思考内容不展示。

## 环境与启动

需要 Docker Compose 2.24.4+、Python 3.12+、可用的 DeepSeek API Key，以及 Dify 容器访问 `https://api.deepseek.com` 的 HTTPS 网络。完整本地环境会下载官方 Dify 和 seekdb 镜像，需预留磁盘空间；本机实际验证版本和镜像摘要见 `evidence/`。

在本目录执行：

```bash
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -r requirements-dev.txt
```

从 [DeepSeek 开放平台](https://platform.deepseek.com/)创建 API Key，账户须有可用余额。API 使用按账户实际调用计费。作品不需要本地模型服务、模型权重、Embedding 或 Rerank 配置。

```bash
bash scripts/start.sh
```

该脚本创建独立 Compose 项目：作品为 `oceanbase2026-echo`，Dify 为 `oceanbase2026-dify`，不修改其他比赛服务。seekdb 数据保存于作品专用 Docker 卷。服务端口只绑定本机：Dify `8780`，作品后端 `8787`，seekdb `28812`。`.env` 和 `.runtime/access.local.json` 自动生成，包含本地私有凭据，禁止提交。

启动脚本自动生成本地 `.env`。在其中填写 `DEEPSEEK_API_KEY`，其余默认值为：

```dotenv
DEEPSEEK_API_KEY=填写你自己的密钥
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
```

不要把真实 Key 发到聊天、写入 DSL 或上传仓库。配置脚本只在内存中读取 Key 并写入 Dify 的秘密环境变量；规则后端容器不接收模型 Key。也可通过当前进程的同名环境变量提供配置，优先级高于 `.env`。脚本只允许官方 HTTPS 域名，支持根地址或 `/v1` 前缀。

待 `http://localhost:8780/console/api/setup` 可访问后，执行：

```bash
python scripts/configure_dify.py
python scripts/verify_deepseek.py
```

配置脚本仅操作专用本地 Dify：初始化本地管理员、导入 DSL、填入本地后端令牌与 DeepSeek 秘密变量、发布到本地实例，并在 `.runtime/access.local.json` 保存登录信息、Dify 应用 API Key 和实际游玩地址。重复执行会更新同一应用。密钥未填写时拒绝发布，避免把固定氛围文本误当作 API 接入成功。已有其他 Dify 环境时，请使用下方手动导入步骤，避免套用本地初始化脚本。

`verify_deepseek.py` 实际调用一次官方 API，验证鉴权、最终正文与模型格式。HTTP 401 表示鉴权失败，402 表示余额不足，429 表示请求受限；错误不会被记为模型验证通过。

## 在已有 Dify 中导入

1. 导入 `dsl/echo-archive.chatflow.yml`，应用类型为 Chatflow。
2. 设置应用环境变量：`ECHO_API_URL` 为规则服务地址；秘密变量 `ECHO_API_TOKEN` 与作品 `.env` 一致；`DEEPSEEK_BASE_URL` 为 `https://api.deepseek.com`；`DEEPSEEK_MODEL` 为 `deepseek-flash`；秘密变量 `DEEPSEEK_API_KEY` 填写自己的 Key。
3. 保留 HTTP 节点的错误处理与重试配置。规则节点重试复用 `sys.workflow_run_id`，避免重试扣两次时间。
4. 确认 Dify API、worker 和 SSRF 代理能解析、连接后端，并可通过 HTTPS 访问 DeepSeek 官方 API。示例只为 `echo-api` 配置内部域名允许列表，其他部署填写实际后端域名。
5. 在调试界面输入“开始”，核对节点执行轨迹后发布。在原生聊天页面游玩。

模型调用由 HTTP Request 节点直接完成，不需要在 Dify 模型供应商页面重复配置，也不需要安装模型插件。

若 Dify Cloud 无法访问本机服务，需要自行部署可达的后端及模型服务，或使用本交付的本地 Dify 环境。不得将 `localhost` 当作云端可以访问的个人电脑地址。

## 玩法与样例

输入一条行动即可。支持“请前往 展厅”等简单前缀，每轮最多执行一个行动；复杂组合输入会被拒绝且不扣时间。

| 行动 | 行为 |
| --- | --- |
| 开始、查看 | 查看当前状态，不扣时间 |
| 前往 门厅／展厅／档案室／机房 | 移动消耗1分钟；档案室需要口令 |
| 询问 林岚／苏青／周航 | 人物须在当前地点，首次询问消耗1分钟 |
| 调查 展柜／监控／值班表／调拨单／供电日志 | 目标须在当前地点，首次调查消耗2分钟 |
| 笔记、地图、帮助、提示 | 不扣时间；笔记只显示已经取得的证据 |
| 回溯 | 回到门厅和23:08，保留已发现证据及口令 |
| 指认 人名 | 证据不全不受理；证据齐全后消耗1分钟并据规则判定 |
| 重新开局 | 重置当前档案的玩法进度，旧回合仍保留在审计表 |

完整验收路线、失败情景及重置方法见 [验收样例](VALIDATION.md)。通关路线包含剧情答案，首次体验可先不阅读。

同一 Dify 终端用户、同一“档案代号”会读取同一份持久进度，允许开新会话续玩。不同终端用户隔离。网页匿名身份由 Dify 浏览器端管理；清除浏览器存储或换设备可能得到新的终端用户身份。API 调用时使用稳定的 `user` 值即可验证跨会话恢复。

## 测试与验证

```bash
PYTHONPATH=. python -m pytest tests/test_game.py tests/test_deepseek.py -q
python scripts/verify_deepseek.py
python scripts/verify_dify.py
```

真实 seekdb 集成测试使用随机生成的专用测试数据库，结束后删除该测试数据库，不使用玩家档案库：

```bash
set -a
source .env
set +a
SEEKDB_HOST=127.0.0.1 SEEKDB_PORT=28812 SEEKDB_PASSWORD="$SEEKDB_ROOT_PASSWORD" \
  ECHO_TEST_DB=1 PYTHONPATH=. python -m pytest tests/test_seekdb.py -q
```

`verify_dify.py` 调用已发布的 Dify API，完整执行两轮调查并检查通关结果、至少一次真实 AI 氛围正文，再用同一用户的新会话确认续玩。它不会将后端直接调用或模拟数据标为 Dify 验证。真实运行证据保存到 `evidence/`，不含凭据。

修改节点源码后，用 `python scripts/build_dsl.py` 重新生成 DSL，再重新导入、发布及验证。提交文件中的秘密变量为空，评审按说明配置。

## 交付与边界

本目录包含 DSL、规则服务源码、原创案情数据、固定直接依赖、Compose 配置、初始化和验证脚本及实际运行证据。无需额外知识库文件、自定义 Dify 插件或独立前端。

这是单案件作品，采用明确命令交互；不声称支持任意自然语言推理判卷。模型无法访问未发现证据和完整解答。模型调用失败或输出不符合氛围约束时使用固定氛围文本，真实调查结果仍可展示；后端提交结果不明时明确提示先核对进度。

本地运行与验收通过不等于取得比赛分数。Dify 题的创意、趣味和体验权重以组织方后续规则及正式评审为准。

## 来源

- [Dify 正式题面](https://oceanbase.yuque.com/org-wiki-obtech-vh7w9r/hc3pio/lhfslihtnnb8yqh6)
- [Dify 1.18.0 源码](https://github.com/langgenius/dify/tree/1.18.0)与[Compose 部署说明](https://docs.dify.ai/en/self-host/deploy/quick-start/docker-compose)
- [Dify HTTP Request 节点](https://docs.dify.ai/en/cloud/use-dify/nodes/http-request)
- [seekdb 官方仓库](https://github.com/oceanbase/seekdb)
- [DeepSeek 官方调用方式](https://api-docs.deepseek.com/)与[Chat Completions 协议](https://api-docs.deepseek.com/api/create-chat-completion)

案情、人物、线索文本与本作品规则为本项目编写，均为虚构。Dify 节点结构参照官方固定版本的测试 fixture 与节点数据模型，未复用第三方游戏 DSL。Dify、seekdb 的许可及 DeepSeek API 的服务条款分别适用；本交付不重新分发官方镜像或模型权重。
