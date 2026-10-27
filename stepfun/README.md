# Local Lens · 本地知镜

StepFun 赛题作品：浏览器本地中文向量化、seekdb 原生混合检索与性能对照实验。

## 快速启动

需要 Node.js 22.22.2+、Python 3.9+、curl、Docker Compose，以及最新版 Chrome / Edge。全部服务只监听本机。

```bash
cd stepfun
npm ci
npm run models
npm run db:up
npm run build
npm start
```

打开 <http://127.0.0.1:8790>，点击“试试示例知识库”，随后检索。也可创建知识库并导入 UTF-8 TXT / Markdown。选择“兼容模式 · WASM”可在当前设备实际执行 CPU / INT8 推理。“自动”优先 WebGPU / FP16，不可用或初始化失败时自动降级至 WASM / INT8。

数据库启动会生成权限为 0600 的 `.env`，使用随机密码；不需要任何云端模型 API Key。专用 Compose 项目为 `oceanbase2026-stepfun`，MySQL 端口 `127.0.0.1:28813`，使用独立持久卷。`npm run db:stop` 仅停止此项目，不删除数据。应用退出使用 Ctrl-C。

可用 `npm run dev` 开发；性能测试应使用 `npm run build && npm start` 的生产构建。默认监听端口可以在 `.env` 中修改，数据库连接也可指向兼容的本地 seekdb 1.4 服务。

## 使用与边界

- 文档向量、查询向量都在浏览器 Web Worker 中计算。Node 服务不导入推理运行时、不调用云端推理，也不生成预计算答案。
- 仅模型首次获取需要访问公开 Hugging Face；下载后模型与 ONNX Runtime 资产均由本机服务提供。页面运行不依赖 CDN。
- 模型为固定提交的 `Xenova/bge-small-zh-v1.5`，512 维、CLS 池化、L2 归一化。查询添加 BGE 中文检索指令；文档不加指令。生产默认 WebGPU 批大小 8，WASM 批大小 1；选择依据是附带实测中的同精度批处理对照。来源、版本、实际字节数、SHA-256 见 `model-manifest.json`。
- INT8 与 FP16 是上游公开 ONNX 变体；本项目选择并验证上游变体，不声称自行训练或量化模型。下载脚本固定 revision，支持分段续传，并对模型校验上游 LFS SHA-256。
- 每个知识库对应独立 seekdb 集合，含 512 维余弦距离 HNSW 索引和中文 ngram 全文索引。通过 `seekdb@1.4.0` 的 `hybridSearch()` 调用数据库 `DBMS_HYBRID_SEARCH.GET_SQL` 与 RRF；不在浏览器或 Node 中拼接两路排名。
- 文本按 420 个字符分块、60 字符重叠。每批最多 500 段，单文件最多 300,000 字节。导入必须为严格 UTF-8，拒绝空文本与包含 NUL 的二进制数据。
- 同一知识库内按文件名更新，稳定分块 ID 防止重复导入；同名文件缩短后清理多余旧分块。不同路径的同名文件应先改名。
- 写入后显式刷新索引，并经真实索引查询确认新内容可见；超时明确返回失败，不把未就绪当作导入成功。
- 集合身份存于 seekdb，当前选择存于浏览器 localStorage。连续导入与切换期间控件锁定；异步查询回写前复核集合 ID。
- 创建、切换或更新知识库时清除旧结果及旧查询计时，包括“试试示例知识库”入口。首次查询从模型准备之前开始计时，界面单列模型准备时间。
- 服务使用同源检查、请求大小限制及参数校验。本作品面向单机使用，不提供公网多用户认证。

## 测试与实测复现

```bash
npm test
node scripts/verify_api.mjs
```

前者校验输入契约，后者连接真实 seekdb，覆盖增量、去重、文件替换、索引可见性、原文回查与集合隔离。API 测试使用合成向量，只证明数据库行为；浏览器实际推理证据另行提供。

在界面“性能实验”点击“运行完整实验”，并保持该标签页位于前台：固定 24 篇中文文本、12 条单相关文档标注查询，按五个配置顺序运行，每个配置预热后测量三轮。报告包含资源请求/响应体传输、模型加载、首次推理、文档吞吐、数据库写入与刷新、查询向量化、seekdb 检索、结果展示的端到端延迟以及 Recall@5 / nDCG@5。`startupQuery` 另测新 Worker 首次查询，包含模型准备；常规 `endToEndMs` 为预热查询。显示重复测量中位数，质量指标对全部查询取均值；原始逐轮与逐查询数据保存到 `artifacts/raw/`，也可在界面下载 JSON。

模型读取来自本机 HTTP 或浏览器缓存，因此不能把这里的模型加载时间当成互联网冷下载耗时。实验数据位于 `src/fixtures.ts`，没有模型答案回放，也不把小型公开开发集结果视为通用中文检索结论。性能受硬件、浏览器、后台负载和缓存状态影响。

`npm ci` 使用项目 `.npmrc` 的 `legacy-peer-deps=true`：当前 SDK 的可选服务端 embedding peer 链包含 npm 不支持的 workspace 协议。本作品显式禁用自动 embedding，并传入浏览器生成的向量，无需该插件；没有修改 SDK 或数据库源码。

## 源码结构

- `src/embedding.worker.ts`：本地模型运行、后端选择、批处理与进度。
- `src/engine.ts`：浏览器 Worker 通信、分块与稳定 ID。
- `src/main.ts` / `src/style.css`：知识库、导入、查询和性能实验界面。
- `src/benchmark.ts` / `src/fixtures.ts`：可复现性能与检索质量实验。
- `server/database.mjs`：seekdb 集合、原生混合检索与索引刷新。
- `server/validation.mjs` / `server/index.mjs`：请求校验及本地 HTTP 服务。
- `scripts/download_models.py` / `scripts/runtime.py`：固定模型获取与独立数据库启动。

## 比赛提交

本实现基于官方 `2026-competition-ecosystem`，作品资产均在 `stepfun/`。提交队伍仓库 HTTPS URL、包含本目录的实际分支及完整 commit；附技术说明和复现步骤。模型、依赖、运行数据与 `.env` 不入 Git，按上述命令获取。正式平台成绩以平台结果为准，本地验收不等于正式得分。

官方题面：<https://oceanbase.yuque.com/org-wiki-obtech-vh7w9r/hc3pio/kw9wfx4bu9pyvat9>

## 自动降级故障验收

```bash
PORT=8791 STEPFUN_TEST_BLOCK_FP16=1 npm start
```

打开 <http://127.0.0.1:8791> 并保持“自动”后端。此临时服务仅故意对 FP16 模型返回 HTTP 503，应用必须明确提示自动降级，并通过真实 WASM / INT8 完成文档和查询向量化。退出后关闭此服务；正式服务不要设置该环境变量。这是模型初始化失败的端到端故障注入，不声称测试设备物理缺少 GPU。没有 GPU API 或缺少 FP16 能力的选择分支另有单元测试。证据见 `artifacts/fallback-verification.json` 和截图。

模型加载前检查 HTTP 状态和预期文件长度；模型获取脚本负责上游 SHA-256 校验。每次重新加载重建 Worker，避免失败或精度切换后复用受损会话。已加载的 Worker 在连续导入和查询之间复用，模型文件使用普通 HTTP 缓存，不把错误响应持久化为模型缓存。


## 交付证据

- `output/pdf/stepfun-technical-note.pdf`：一页技术说明。
- `artifacts/browser-benchmark.json` / `performance-summary.json`：最终代码的完整五配置、三轮浏览器测量。
- `artifacts/edge-browser-benchmark.json` / `edge-performance-summary.json`：真实 Edge 的完整五配置、三轮测量。
- `artifacts/edge-no-webgpu-benchmark.json`：真实禁用 WebGPU 后的 Edge 三配置、三轮测量；两组 GPU 配置按预期报无 adapter 并跳过。
- `artifacts/edge-gpu-disabled-diagnostics.txt` / `edge-webgpu-unavailable-verification.txt`：浏览器真实报告 WebGPU Disabled 后，以自动后端完成文档导入与查询；没有修改网页或 Worker 的 GPU API。`edge-gpu-restored-diagnostics.txt` 证明测试后已恢复图形设置。
- `artifacts/chrome-cold-query-verification.json` / `chrome-sample-switch-verification.json` / `edge-sample-switch-verification.txt`：两处代码修复的真实浏览器回归。
- `artifacts/clean-install-verification.json` / `model-hash-verification.json`：独立目录依赖安装、测试和构建；七个固定模型/配置资产重新校验。
- `artifacts/session-isolation-benchmark.json`：独立 Worker、修复重复向量可见性之前的完整实测，单独保留。
- `artifacts/initial-session-benchmark.json`：早期复用会话的测量，单独保留；不能与最终隔离 Worker 的测量混合作为公平对照。
- `artifacts/precision-inspection.json`：直接解析 ONNX 元数据，确认 FP32 / FP16 / INT8 的实际张量类型；不是模型推理。
- `artifacts/database-native-hybrid.json`：真实数据库生成的 SQL、EXPLAIN、索引结构。
- `artifacts/duplicate-vector-before-fix.txt`：14 个相同向量分块在修复前触发 HTTP 503，修复后新增回归检查通过。
- `artifacts/api-verification.json`、`persistence-verification.json`、`browser-state-verification.json`：集成、实际重启与界面集合隔离证据。
- `artifacts/screenshots/`：WebGPU 原文检索、真实文件导入、自动 WASM 降级、性能表截图。

本轮 Chrome 测量中，FP16 / WebGPU 文档吞吐相对同后端、同 batch 8 的 FP32 变化 +29.4%，预热端到端查询延迟变化 +0.6%（正值为变慢）；WASM INT8 的 batch 8 吞吐相对 batch 1 变化 -2.0%。Edge 的相同精度对照分别为吞吐 +46.0%、预热延迟 -18.6%。同一浏览器内部比较，不能把两次测试的跨浏览器差异归因于单项优化。所有配置质量均为 Recall@5=1.000、nDCG@5≈0.905；本开发集上量化前后变化为零。默认 WASM batch 1、WebGPU batch 8；保留所有原始数据，不把小型开发集当作通用保证。

模型精度处理可复现为：下载固定上游 ONNX 变体并校验 SHA-256，运行时显式选择 `dtype: fp16` 或 `q8`，保持池化、维度和归一化一致。`python3 scripts/inspect_precision.py` 可确认 FP32 与 FP16 分别有 69 个对应类型的初始化张量；INT8 变体含 INT8/UINT8 张量及 DynamicQuantizeLinear/MatMulInteger 节点，同时保留部分 FP32 张量，不能称作全部参数均为八位。

浏览器实测为 Chrome 156.0.8078.47 与微软官方稳定 Edge 156.0.4314.50，均在 macOS 27.0.1 上完成完整矩阵。Edge 通过原生文件选择器导入公开验收 TXT。Edge 关闭图形加速并通过 `edge://restart` 重启后，在 `edge://gpu` 确认 WebGPU Disabled，再验证默认自动模式下的真实 WASM 导入和查询；测试后已恢复图形设置并重启。机器仍有物理 GPU，不能称作物理无 GPU 设备测试。

本轮总计 39 个测量轮次、468 次预热查询与 13 次包含模型准备的首次查询。数据库和应用实际重启后，浏览器重新向量化查询找回原文。完整题面映射和已知边界见 [逐项验收](ACCEPTANCE.md)。`python3 scripts/verify_evidence.py` 只检查已保存证据的一致性，不会重新执行浏览器推理。源码、依赖和本地材料齐备，尚未推送或正式提测，不能据此保证 20 分。
