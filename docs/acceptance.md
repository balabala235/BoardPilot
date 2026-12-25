# v0.1.0-dev 验证范围

[返回首页](../README.md) · [安装与使用](installation.md)

以下结果来自第八阶段已有测试。工程副本、用户配置、任务原文和模型凭据不随仓库分发。

|验证方式|已观察到的结果|边界|
|---|---|---|
|自动化测试与生产构建|阶段收尾 94 项 unittest 通过，TypeScript 类型检查和 Vite 生产构建通过|包含模拟模型、本机协议替身、模拟 CLI 与临时文件实验，不能当作 94 个实机案例|
|真实 EDA|在 4.1.140 的单板练习副本完成双读、本机审查和端点核对。原理图有 22 条警告，PCB DRC 通过|实测经历原理图同步重试。没有验证长期连续稳定性或可制造性|
|真实 Edge 工作台|1366×768 和 1920×1080 下确认首屏警告、绑定前草稿、视图往返、同目录重复启动和重启后历史恢复|实测使用隔离数据目录。历史记录未绑定当前工程时禁止续问|
|真实模型与器件库|阶段内曾用一组真实配置完成指示灯规划、授权查库、批量电气复算及比较|收尾版本未重复调用付费模型。未证明跨模型质量、自主工程纠错或实际费用|
|只读差分与恢复|临时文件验证锁定资源、基线变化、端点偏差、重开样本不符和恢复文件损坏|样本由实验提供，产品没有实际修改、保存重开或回滚工程|

## 可运行的本地检查

在项目根目录执行与改动相关的测试。以下命令使用测试数据和替身，无需真实模型。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_electrical.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_context.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_changes.py
```

电气反例采用 9 V 恒压、10 颗 10 Ω 串联、独立 ±5% 容差和单颗 90 mW 上限。一颗取 10.5 Ω，其余九颗各取 9.5 Ω，单颗耗散约 92.285 mW，应判 `FAIL`。把总功率平均分给每颗会漏掉这个风险。

阶段收尾可运行完整回归与前端构建。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
cd frontend
npm.cmd run build
```

## 用自己的工程独立核对

1. 在 EDA 中打开有权使用的独立副本。先由工程师确认工程名、原理图器件数、引脚数、网络数和 PCB 是否存在。
2. 运行第一条命令列出会话。第二条命令中的名称、会话和数量均为占位示例，请替换为独立确认的值。无 PCB 时使用 `absent`。

```powershell
.\.venv\Scripts\python.exe -m backend.benchmark
.\.venv\Scripts\python.exe -m backend.benchmark --session "<会话 UUID>" --expect "<工程全名>" --parts 4 --pins 8 --nets 3 --pcb present
```

3. 在工作台对照官方画布、引脚与网络，运行「工程审查」，分别核对警告、DRC 与未知项。跨层检查只覆盖具名网络端点。

基准命令的 `PASS` 只表示所给预期与采集结果相符。基准记录位于项目内 `.runtime` 的独立子目录，可能包含完整设计信息，请勿上传。
