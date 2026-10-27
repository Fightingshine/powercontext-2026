# 提交材料清单 · RecallCoach

- 赛题：Build with Qoder——用 Qoder 做一个让学习、科研和工作更高效的项目
- 作品：RecallCoach · 期末复习教练
- 完成日期：2026-10-27

## 1. 必填信息

| 材料 | 内容 |
| --- | --- |
| 项目网站网址 | https://recallcoach-xs3zjqanc1a.qoder.website （Qoder Sites，公开访问） |
| 代码仓库 | https://github.com/Fightingshine/powercontext-2026 （分支 `2026-competition-ecosystem`，私有仓库，按大赛要求提供 token 访问） |
| 项目目录 | 仓库内 `qoder/` |
| Qoder 账号 UID | `01a17d63-8dbe-793b-87c5-e2cf4272d2ce` |
| 运行说明 | [README.md](README.md) 第 4 节 |
| 验证样例 | [docs/VERIFICATION.md](docs/VERIFICATION.md) + `scripts/verify_demo.py` + [docs/verification-report.json](docs/verification-report.json) |
| Qoder 开发记录 | [docs/QODER_DEV_LOG.md](docs/QODER_DEV_LOG.md)（含会话开发证据与 UID） |
| 使用效果材料 | [docs/USAGE_EFFECT.md](docs/USAGE_EFFECT.md)（真实用户数据待补充） |
| 演示截图 | `docs/screenshots/`（7 张） |

## 2. 技术使用说明

### seekdb

- 集合 `study_chunks`：`VECTOR(512)` + `DOCUMENT` + `METADATA`，HNSW cosine 索引 + IK 中文全文索引。
- 写入：`app/seekdb_store.py::upsert_documents`。
- 检索：`hybrid_search` 使用 RRF 融合向量与全文结果，并支持 `course` 过滤。
- 实际作用：回答中的每个引用都来自命中知识块；前端展示融合距离与课程/章节；技术证据流记录检索参数。

### PowerContext

- 学习者 Scope：`RecallCoach` 为每个学习者创建幂等 Scope。
- 记忆写入：自测评分写 `weak_point` / `mastered`；会话结束写 `progress`；计划写 `preference` / `plan`。
- 记忆召回：问答与计划前调用 `/v1/context/prepare`；计划页展示召回原文。
- 实际作用：薄弱点改变出题顺序与计划首日安排；偏好自动成为下次计划的默认值。

### Qoder

- 需求拆解、环境修复、编码、调试、验证、截图、文档与站点发布均在 Qoder 会话中完成。
- 关键过程与问题修复见 [docs/QODER_DEV_LOG.md](docs/QODER_DEV_LOG.md)。

## 3. 提交前检查

- [x] Qoder Sites 站点已发布，未登录状态可访问
- [x] 站点包含简介、痛点、功能、截图、仓库链接、体验入口
- [x] 填写网站网址与 Qoder 账号 UID
- [x] 补充 Qoder 对话与操作证据截图（`docs/qoder/`）
- [x] 按 [docs/VERIFICATION.md](docs/VERIFICATION.md) 在干净环境跑通 `verify_demo.py`
- [x] 检查仓库中没有 API Key、密码、token（本项目不需要任何密钥）
- [x] 用无痕窗口打开站点确认可访问

## 4. 本地复现最短路径

```bash
# 1. 启动 PowerContext（按官方 README 或大赛环境 dev.ps1）
# 2. 安装依赖
pip install -r requirements.txt
# 3. 下载一次本地嵌入模型
python scripts/fetch_model.py
# 4. 导入示例资料
python scripts/ingest_samples.py --fresh
# 5. 启动应用
bash scripts/start_app.sh
# 6. 打开 http://127.0.0.1:18881
# 7. 另开终端跑验收
python scripts/verify_demo.py --db /tmp/reviewcoach-verify --fresh
```
