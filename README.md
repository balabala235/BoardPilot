# BoardPilot · 约束感知硬件改版智能体

面向维护已有硬件工程的开发者。当前为 **0.1.0-dev 只读工作台**。无需 Codex 或模型密钥即可查看已有原理图和 PCB，沿网络追踪端点，定位缺失封装和部分数据冲突。

#嘉立创EDA AI生态热身赛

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
- 许可证尚未确定，当前未发布。专业版另行安装。

[验收表](docs/acceptance.md) · [架构](docs/architecture.md) · [路线图](docs/roadmap.md) · [变更](CHANGELOG.md) · [参与开发](CONTRIBUTING.md)
