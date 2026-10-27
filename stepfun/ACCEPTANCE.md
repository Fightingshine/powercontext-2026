# StepFun 官方题面逐项验收

核验时间：2026-10-27T15:25:08.390808+00:00。官方题面：[阶跃星辰](https://oceanbase.yuque.com/org-wiki-obtech-vh7w9r/hc3pio/kw9wfx4bu9pyvat9)，总分 20。

本报告区分本地验收与正式评分。表中通过表示实现和本地证据已核对，不代表主办方已判分。图片属于可选扩展，未列为必做缺口。

| 题面条目 | 验收内容 | 本地结论 | 实现或证据 |
|---|---|---|---|
| 2.1 | 文本导入、分块、本地向量化、结果与原文 | 通过 | Edge 原生 TXT 上传、原文 STARLENS-2026；edge-webgpu-verification.txt |
| 2.2.1 | 文档与查询均在浏览器运行 | 通过 | embedding.worker.ts；Chrome/Edge/无 WebGPU 三组真实报告 |
| 2.2.2 | 公开模型、来源、版本 | 通过 | model-manifest.json；固定 revision 和七个资产的 SHA-256 |
| 2.2.3 | INT8/FP16 处理、实际体积和质量比较 | 通过 | 上游公开变体；precision-inspection.json；两浏览器各配置质量一致 |
| 2.2.4 | WebGPU 优先，WASM 自动降级并提示 | 通过 | 实际禁用 WebGPU + HTTP 503 初始化失败，两条端到端路径均通过 |
| 2.3.1 | seekdb-js 保存向量、原文和元数据 | 通过 | seekdb@1.4.0；真实结构及索引：database-native-hybrid.json |
| 2.3.2 | 数据库执行全文与向量融合 | 通过 | hybridSearch → DBMS_HYBRID_SEARCH；RRF 及数据库生成 SQL/EXPLAIN |
| 2.3.3 | 写入后刷新并确保新内容可查 | 通过 | 真实导入和索引路径检查；14 个相同向量回归通过 |
| 2.3.4 | 增量、集合、会话及切换一致性 | 通过 | 11 项数据库检查；Chrome/Edge 示例切换清空旧结果及旧计时；实际重启恢复 |
| 2.4 | 基础优化与前后实测 | 通过 | 同浏览器控制精度/后端/批大小；FP16 GPU 吞吐提升，退化指标也如实保留 |
| 2.5 | Chrome/Edge 现代浏览器 | 通过 | Chrome 156.0.8078.47、微软官方稳定 Edge 156.0.4314.50，完整矩阵均通过 |
| 2.5 | 无云端推理、无预计算回放、使用 seekdb | 通过 | Worker 本地资源记录、源码审查、真实 ONNX 推理与数据库执行计划 |
| 3.2.1 | 固定设备、数据集与配置 | 通过 | Mac17,2 / 32 GiB / macOS 27.0.1；24 文本 / 12 查询，模型及配置入原始 JSON |
| 3.2.2 | 同口径模型体积和压缩比 | 通过 | ONNX + 同组配置/tokenizer；FP16 1.988x，INT8 3.897x |
| 3.2.3 | 量化前后质量指标与变化 | 通过 | Recall@5=1.000、nDCG@5≈0.905；同一开发集上变化为零 |
| 3.2.4 | 资源、加载、导入、刷新、查询分阶段计时 | 通过 | resourceTimings 含请求/响应/传输字段；首次查询从模型准备前计时 |
| 3.2.5 | 首次/预热分开、重复与中位数 | 通过 | 13 次包含模型准备的新 Worker 查询；39 轮、468 次预热查询，保留原始数据 |
| 3.2.6 | 实际 WebGPU 可用/不可用环境 | 通过 | Edge GPU 诊断 Disabled；adapter=null；自动 WASM 导入及查询；设置已恢复 |
| 4.1 | 本地可运行应用、数据库启动与配置 | 通过 | README、独立 Compose、独立目录 npm ci/test/build、实际服务启动与重启 |
| 4.2 | 源码、依赖、模型获取、结构和复现数据 | 通过 | 全部位于 stepfun/；固定锁文件、模型校验脚本、fixtures 与原始报告 |
| 4.3 | 一页技术说明 | 通过 | output/pdf/stepfun-technical-note.pdf；确认一页，已渲染检查 |

## 两处修复的回归

1. 在自建库检索到验收原文后点击示例入口，Chrome 和 Edge 均清空旧结果；Chrome 同时确认旧计时数据删除。更新同库内容后也失效旧结果。
2. 页面重载后直接查询已有库，计时从模型准备之前开始。chrome-cold-query-verification.json 保存首次查询各阶段；性能报告另列 startupQuery，预热指标不混入首次请求。

## 测试与边界

- 单元 8/8、真实数据库集成 11/11；独立目录 npm ci --offline / npm test / npm run build 均通过。
- Chrome 正常 15 轮，Edge 正常 15 轮，Edge 禁用 WebGPU 9 轮；无 WebGPU 环境的两组 GPU 配置按预期跳过，错误明确为没有 adapter。
- 同时验证了初始化失败降级、真实文件输入、集合切换、数据库及应用重启后的实际浏览器查询。
- 量化使用固定上游 ONNX 变体，没有声称自行训练或量化。设备有 GPU；不可用测试由浏览器设置禁用 WebGPU，未修改网页或 Worker 的 GPU API。
- 测试数据规模小，性能依赖缓存和系统负载，跨浏览器结果分开报告。未要求或承诺所有指标均改善。

## 复现

按 README 启动数据库和应用后，执行 npm test、node scripts/verify_api.mjs。在 Chrome/Edge 前台页面运行完整性能实验。Edge 不可用环境：关闭图形加速并通过 edge://restart 重启，先在 edge://gpu 确认 WebGPU Disabled，再以自动后端导入和查询；测试后恢复设置并重启。详细浏览器证据与截图位于 artifacts/。

重启复验：先完成公开 TXT 的浏览器导入，再执行 node scripts/verify_restart.mjs before；仅重启专用数据库和应用，执行 node scripts/verify_restart.mjs after，并用浏览器重新查询。python3 scripts/verify_evidence.py 只核对已保存证据，不会执行浏览器推理。

## 尚待外部完成的事项

当前分支基于官方 ecosystem 分支，资产位于 stepfun/。本地修复、测试和材料齐备；尚未推送和正式提测，没有平台成绩。正式 20 分仍须平台评测确认，不能由本地报告保证。
