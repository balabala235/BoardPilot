# 架构与保护边界

React + TypeScript 工作台由 FastAPI 直接提供静态文件。只允许回环地址、同源请求及指定操作。后端串行管理活动会话，禁止任意路径读取、任意脚本执行与写入。CLI 来自本机 PATH 或用户配置，必须可信。

1. backend/cli.py 用参数数组执行官方 CLI。先查 doctor 及 session list，再按会话调用固定 identity.js 和 snapshot.js。绑定验证由项目 UUID、名称、文档 ID 和单次选择令牌组成。初始就绪轮询有上限。读取前后重新核对，异常拒收。
2. backend/facts.py 将原理图引脚、Protel2 端点与 PCB 数据分开保存。Project 下的 Schematic、PCB 以文档 ID 为范围，Component、Pin、Net、Connection 用位号和脚号关联，Evidence 提供读取时间、来源和读回摘要。缺项标 UNKNOWN，冲突标 CONFLICT。KNOWN 仅限已采集字段。摘要针对真实读回，不能代替源文件哈希。
3. backend/model.py 抽象 Provider。模型只生成受 JSON 结构约束的建议，程序检查资源引用、锁、规格是否缺失和地址重复。确认窗口和锁来自用户，工程文本不具备指令权限。缺省不联网。暂不支持任意工具调用、自动授权或自动重试。
4. .runtime/events.jsonl 记录本地任务 ID、时间、版本、提交、工具参数及结果摘要、错误、耗时和可得用量，未知费用留空。普通日志只记录问题摘要哈希，模型原文和私有资料不自动归档。
5. 后续写引擎须在独立副本使用固定操作白名单、检查点、锁定范围、目标与非目标差分、保存重开、有限重试及回滚。当前没有写入入口。
