# 实际验证结果

日期：2026-10-27，Asia/Shanghai。

| 检查 | 实际结果与证据 |
| --- | --- |
| 规则行为 | 7项通过，覆盖证据门槛、时间边界、回溯、重复调查、未发现内容不外泄、命令编码与叙事故障处理 |
| 真实 seekdb 集成 | 3项通过：重建 Store 后读取持久进度、玩家隔离、并发重试幂等、请求编号冲突及完整通关；见 `seekdb-tests.txt` |
| Dify 节点合同 | 在真实 Dify 1.18.0 API 镜像内，用 graphon 节点数据模型验证全部 Code 和 HTTP Request 节点，全部通过 |
| DSL 导入和本地发布 | 官方 Dify 1.18.0 返回 completed / success；见 `dify-import.json` |
| 真实模型 | Ollama 实际加载 `qwen3:0.6b`，Dify 的 HTTP 节点实际调用 `/api/chat`；并非模拟服务 |
| 已发布 Chatflow | 完成11条输入的完整两轮调查并通关；见 `dify-playthrough.json` |
| 新会话续玩 | 同一 API 用户和档案代号，在新会话中仍读取已解决状态；见 `dify-resume.json` |
| 实际后端重启 | Docker 实际重启规则服务后，通过已发布 Dify 再次读取剩余5分钟、已解决状态及全部证据；见 `restart-and-auth.json` |
| 访问校验 | 未授权的后端行动请求实际返回 HTTP 401；见 `restart-and-auth.json` |
| 干净来源准备 | 在新临时目录中校验官方源码包哈希、提取内置符号链接并生成独立配置成功；见 `pristine-prepare.json` |
| 原生界面 | 浏览器实际打开原生 Dify 游戏并执行“开始”，界面显示工作流运行成功和首回合；见 `dify-first-turn.png` |

复现命令和重置方法见上级 `README.md`、`VALIDATION.md`。本地部署的访问地址是本机地址，不是互联网公开站点。初始化检查只验证了干净目录的来源准备，未宣称已在第二台独立机器上重建整套环境。

单元测试验证了故障时的文字和输出处理；未停止共享 Ollama 服务进行真实断网故障演练。平台正式提测和作品评分尚未执行。
