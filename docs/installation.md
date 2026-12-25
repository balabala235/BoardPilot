# 安装、配置与实机验收

验证环境为 Windows x64、Python 3.11.9、Node 22.20、npm 10.9.3、专业版 4.1.128.eafc08c8。锁文件为 requirements.txt 和 frontend/package-lock.json。项目安装脚本创建 .venv，运行 pip install、npm ci（忽略安装脚本）、tsc 与 Vite 生产构建。npm ci 会重建项目内 node_modules。无需全局安装服务。更新依赖后重新执行脚本。

1. 在项目根目录执行 .\scripts\install.cmd，再执行 .\scripts\diagnose.cmd。若 CLI 未发现，在当前 PowerShell 设置 $env:BOARDPILOT_CLI 为可信的专业版可执行文件完整路径。若 OFFLINE，先启动客户端。版本不匹配先修复客户端。
2. 将整个原生工程目录复制到独立位置，打开副本，等待图页就绪。双击 start.cmd 或执行 .\start.cmd。仅绑定 127.0.0.1，优先复用上次端口，首次从 8765 起选择空闲端口。无浏览器时手工打开数据目录 url.txt 的地址。关闭标签不会停止服务，请回终端按 Ctrl+C。
3. 每个服务只支持一个活动工程。选中窗口后，操作会激活图页。不要同时编辑。工作台约每 15 秒复核身份。首次绑定会保留输入，切换工程后不会自动携带原附件。SYNC 表示原理图同步未完成，INACTIVE 表示编辑器暂不可用。确认激活目标图页并等待加载后重新检测。遇到多页、空网表、重复位号或引脚冲突时，不能据此放行。
4. 实机独立计数先由工程师在 EDA 中确认原理图各项预期，再执行以下命令，将示例值替换为实际工程信息。

~~~powershell
.\.venv\Scripts\python.exe -m backend.benchmark
.\.venv\Scripts\python.exe -m backend.benchmark --session "<会话 UUID>" --expect "<工程全名>" --parts 4 --pins 8 --nets 3 --pcb present
~~~

无 PCB 用 absent。PASS 仅指输入的计数与文档状态一致。无计数时只记录观察。文档读取异常为 UNKNOWN。每次结果在 .runtime 的唯一目录，facts.json 含真实设计信息，run.json 含命令、输出摘要、版本与耗时。请自行按工程保密要求保管和清理。不要向公共问题区粘贴原始记录。

## 模型管理中心

打开设置 → 新增配置，选供应商，核对接口根地址，手填实际型号或保存后获取列表，输入自己的密钥并保存启用。列表、测试和规划分别授权，可能产生费用。JSON 测试只证明一次最小响应可用。自定义服务由地址所指运营者接收资料。服务不得携带查询串、用户名或密钥。HTTP 仅限回环 IP。默认配置优先，切回环境变量后才使用下文配置。

密钥默认随进程退出失效。主动记住时使用当前 Windows 用户 DPAPI，不可用则提示退回内存。修改接口地址或供应商须重新填写。使用清除或删除撤销本机保存。不要把密钥粘贴到需求、附件或地址。仅在可信、单用户环境运行。

## 兼容的环境变量配置

默认关闭。配置来自启动进程环境，.env.example 仅供查看，程序不自动加载该文件。Codex 登录不能代替运行授权。

如已有本地 Ollama 服务，在 PowerShell 当前会话执行

~~~powershell
$env:BOARDPILOT_PROVIDER='ollama'
$env:BOARDPILOT_MODEL='<已安装的本地模型名称>'
$env:BOARDPILOT_URL='http://127.0.0.1:11434'
.\start.cmd
~~~

只使用已确认本地推理的模型，禁止配置云端中转或未经授权的服务。适配器调用 /api/chat，要求支持结构化格式。配置成功不保证推理成功。

实验性的 chat 协议仅用于已确认支持 /chat/completions 与 json_object 的服务。设置 BOARDPILOT_PROVIDER 为 chat、BOARDPILOT_URL 为 HTTPS API 根地址、BOARDPILOT_MODEL 为准确型号。通过用户自有密钥管理方式向当前进程注入 BOARDPILOT_KEY，明确授权联网及费用后再设置 BOARDPILOT_ALLOW_REMOTE=yes。不要使用前端环境变量或在命令历史中输入密钥。OpenAI、DeepSeek、通义的具体型号需逐个测，Responses 与私有工具协议未适配。

## 工作台资料格式

每个附件是至多 12000 字节的 JSON 对象。下列字段均为说明性输入，按实测资料替换。地址用七位整数或十六进制字符串，负载单位 mA。occupied 表示接口物理占用。改址清单须来自模块资料。

- 固件与现场清单：{"bus":"a","connector":"P1","occupied":false,"occupied_addresses":[32],"logic_v":3.3,"available_ma":30,"pullup_ohm":4700,"pins":{"P1-1":"SIG"},"gpio":{"alarm":5}}
- 模块：{"bus":"a","connector":"P1","logic_v":3.3,"load_ma":5,"address":32,"selectable_addresses":[32,33]}

本机检查不发请求。模型按需获得需求及续问、锁、查询的器件、文档名、引脚、网络或检查摘要。请求附件工具可发送整个所选对象，请仅提供必要字段。过大工具结果会停止任务。格式异常可追加一次请求，所有重试计入每轮上限。取消在步骤之间生效，已发出的调用可能扣费。没有统一单价时不估算费用。

工作台数据默认保存在 `%LOCALAPPDATA%\BoardPilot\stable`。tasks 明文保留任务和附件，models.json 单独存配置，只有勾选记住时才保存 Windows 当前用户 DPAPI 密文。旧版 .runtime 不自动读取或迁移。隔离测试可在启动进程中将 BOARDPILOT_DATA_DIR 设为独立绝对路径。基准测试仍使用工程内 .runtime。不要共享含敏感信息的文件。

每个数据目录只允许一个工作台服务。普通更新无须重装，先结束旧进程再运行 start.cmd。前端源文件比构建新时会调用本机依赖重新构建。不要在服务运行中覆盖文件。损坏的历史记录保留原位。中断任务不自动重试，续问需相同快照与模型并重新确认发送。

请求次数按本轮授权计数，包含流式重试。Token 为任务累计软预算，含续问，缺少用量时按预留量计入。模型实际用量和费用无法由本地程序封顶。取消可阻止后续请求，已发送的请求可能仍计费。

## 输出模式与诊断

在模型管理中心编辑配置并保存。已知服务要求流式时直接选「流式输出」，可避免一次被拒绝的非流式探测。自动选择先尝试非流式，只在 400 或 422 明确要求流式时且经授权、预算足够才追加一次流式请求。该配置在进程内记住要求，重新保存重置。手动模式不自动改协议。环境变量可用 BOARDPILOT_OUTPUT=auto、stream、plain。

模型列表只测目录，基础推理只表示已收到完整文本，结构化状态说明 JSON 对象格式。测试按钮还要求 ok 为 true。工具状态来自具体请求，未验证不能推断不支持。耗时从本轮开始累计，首次响应指最后一次请求的响应头到达；未返回用量显示横杠。服务端错误按安全类别解释，不展示原始请求或响应。

Chat Completions 使用 SSE，Ollama 使用 NDJSON。没有实现原生 Gemini 或 Responses 端点。只显示模型将 summary 放在首字段时的未确认摘要。不显示内部推理。单工具增量参数在流结束后校验，并行调用、断流和截断均拒绝。取消按任务步骤和流读取检测，等待连接或响应头时仍可能等待至超时。
