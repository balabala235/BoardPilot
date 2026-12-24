# BoardPilot——约束感知硬件改版智能体

![版本](https://img.shields.io/badge/version-0.1.0--dev-16766c) [![许可](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

面向维护已有硬件工程的开发者。当前为 **0.1.0-dev 只读工作台**。无需 Codex 或模型密钥即可查看已有原理图和 PCB，沿网络追踪端点，定位缺失封装和部分数据冲突。

## 设计与工程决策预览

启动后默认进入决策工作台。未连接 EDA 时可选「从零设计」。已有板卡请先在顶部选择窗口，再选「智能改版」或「工程审查」。点击「工程浏览」可查看器件和网络。

- 无密钥体验：在从零设计中输入“规划一块低压指示板”，点击「本机基础检查」。应看到无工程、未调用模型，可导出任务记录。只有授权推理后才会尝试生成方案。
- 工程审查：选择独立副本，输入“核对封装及网络”，运行本机检查，对照原理图与 PCB 端点。UNKNOWN 需要补证。
- 智能改版：勾选禁止修改范围，选择最小必要 JSON 附件。使用「模型管理中心」保存配置，在核实接收地址和费用后单独授权。真实模型端到端仍待验收。所有提案仅供复核。

本机任务含用户原文、附件与工具结果。请按私人设计资料保管 .runtime 和导出报告。详见[配置与隐私](docs/installation.md)。

## 从已有工程开始

给一块正在使用的板卡新增传感器时，工程师需要核对哪些接口已经使用、哪些连接不能动，以及资料是否足够。BoardPilot 将这些信息集中在本机工作台中。当前版本先解决工程读取和连接核对。

![真实三电阻工程的 PCB 器件位置与统计](assets/overview.png)

上图来自 Windows 实机。选择左侧 PCB，点击 R1 查看引脚，再点击网络追踪另一端。位置图只标出图元中心。基础检查零异常不代表整板合格。

## 工作流程

```mermaid
flowchart LR
  A[嘉立创 EDA] --> B[官方 CLI 只读采集]
  B --> C[身份校验与两次读回]
  C --> D[工程事实与连接索引]
  D --> E[React 工作台]
  D --> F[基础检查]
  E --> G[复核后导出匿名拓扑]
  D -. 获得授权后 .-> H[实验性模型适配器]
```

**使用示例**　查找 SDA 后核对同一接口的 SCL、实际总线归属、地址及供电条件。只有单条信号时不能确认可接入。可在右栏选择 [样例固件配置](examples/firmware.json) 和 [模块资料](examples/module.json)，两者为合成输入。模型配置详见[安装指南](docs/installation.md)。

## Windows 快速开始

准备 Python 3.11、Node.js 22.20（含 npm）、带 CLI 的嘉立创 EDA 专业版。首次构建需要联网。在项目根目录执行

~~~powershell
.\scripts\install.cmd
.\start.cmd
~~~

打开专业版中的测试副本，等候图页加载。浏览器从顶部选择对应窗口，确认工程名和工程 ID。读取会切换编辑器当前图页，不执行保存或设计写入。左栏可选择原理图或 PCB，点击位置图的位号、引脚对应的网络和对端器件，依次核实连接。点击底部操作记录查看调用与耗时。更换窗口后重新选择。编辑同一工程后手动刷新。Ctrl+C 结束服务。

## 三个可运行案例

安装后从根目录执行，均不访问模型或依赖私人样板。它们验证基础逻辑，不能替代实机验收。

|运行命令|预期结果|
|---|---|
|.venv\Scripts\python.exe -m unittest discover -s tests -k test_missing_pcb|空封装、未包含 PCB 与电气端点双向索引通过|
|.venv\Scripts\python.exe -m unittest discover -s tests -k test_switched|模拟读取期间同名工程换 UUID，旧读回被拒绝|
|.venv\Scripts\python.exe -m unittest discover -s tests -k test_readonly|模拟模型提议修改锁定对象，程序拒绝并要求补证|

全部测试使用 .venv\Scripts\python.exe -m unittest discover -s tests -v。实机运行 .venv\Scripts\python.exe -m backend.benchmark 枚举窗口。参考[安装及复现](docs/installation.md)传入自己的预期值，避免用程序输出反向生成答案。

## 当前边界

- 初步支持单板、单一位号的 Protel2 网表与 PCB 图元。图元位置图不是实体轮廓。未执行 DRC、生产放行、接线或硬件修改。
- 网名只能提示总线和电源。缺失封装、无网表记录或未证明空闲时，须继续核对资料。
- AI 为实验性只读提案接口。协议模拟测试已完成，真实端到端尚未验证。没有测得跨模型质量提升。
- 匿名导出仅保留编号化拓扑，仍可能暴露电路结构。运行日志和基准事实仅留本地。不要上传私有工程。
- 自主代码采用 [Apache-2.0](LICENSE)。参见[第三方声明](frontend/public/THIRD_PARTY_NOTICES.txt)。专业版另行安装。

[验收表](docs/acceptance.md) · [架构](docs/architecture.md) · [路线图](docs/roadmap.md) · [变更](CHANGELOG.md) · [参与开发](CONTRIBUTING.md)

## 目标验收与路线图

|能力|状态|
|---|---|
|独立启动、真实原理图和 PCB 读取、端点查询|已验证|
|快照时效|周期检查只验证身份。编辑后需刷新，导出时重新读回比较|
|模型适配与资料检查|已开发，真实模型推理待验证|
|自主改版与自主纠错|尚未实现|

计划依次验证真实模型、受控改版、独立验收及失败后重新规划。贡献代码前请阅读[贡献指南](CONTRIBUTING.md)。

## 参赛信息

嘉立创 EDA AI Agent 赛道 · #嘉立创EDA AI生态热身赛
