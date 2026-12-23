# 安装、配置与实机验收

验证环境为 Windows x64、Python 3.11.9、Node 22.20、npm 10.9.3、专业版 4.1.128.eafc08c8。锁文件为 requirements.txt 和 frontend/package-lock.json。项目安装脚本创建 .venv，运行 pip install、npm ci（忽略安装脚本）、tsc 与 Vite 生产构建。npm ci 会重建项目内 node_modules。无需全局安装服务。更新依赖后重新执行脚本。

1. 在项目根目录执行 .\scripts\install.cmd，再执行 .\scripts\diagnose.cmd。若 CLI 未发现，在当前 PowerShell 设置 $env:BOARDPILOT_CLI 为可信的专业版可执行文件完整路径。若 OFFLINE，先启动客户端。版本不匹配先修复客户端。
2. 将整个原生工程目录复制到独立位置，打开副本，等待图页就绪。双击 start.cmd 或执行 .\start.cmd。仅绑定 127.0.0.1，优先端口 8765，冲突自动选空闲端口，以终端地址为准。无浏览器时手工打开 .runtime/url.txt 的地址。关闭标签不会停止服务，请回终端按 Ctrl+C。
3. 每个服务只支持一个活动工作台。选中窗口后，操作会激活图页。不要同时编辑。工作台约每 15 秒复核身份，网络或客户端延迟可能延长检查。出现失效提示后重新检测。切换会清空当前输入。碰到重复位号或大网表超限请保留错误码，不要将局部读取当作成功。
4. 实机独立计数先由工程师在 EDA 中确认原理图各项预期，再执行以下命令，将示例值替换为实际工程信息。

~~~powershell
.\.venv\Scripts\python.exe -m backend.benchmark
.\.venv\Scripts\python.exe -m backend.benchmark --session "<会话 UUID>" --expect "<工程全名>" --parts 4 --pins 8 --nets 3 --pcb present
~~~

无 PCB 用 absent。PASS 仅指输入的计数与文档状态一致。无计数时只记录观察。文档读取异常为 UNKNOWN。每次结果在 .runtime 的唯一目录，facts.json 含真实设计信息，run.json 含命令、输出摘要、版本与耗时。请自行按工程保密要求保管和清理。不要向公共问题区粘贴原始记录。

## 可选模型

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

输入需求并勾选禁止范围，可选择 examples 中合成的两个 JSON 对象。实际使用只提交必要字段，每个文件不超过 20 KB，请求总量不超过 64 KiB。occupied_addresses 表示同段七位地址清单。module 可补 voltage、current、pullup 字段。演示资料不能视为真实器件证据。确认后会发送问题、锁定范围、最多 80 条资源线索及两个 JSON 的完整内容。不得包含机密、密钥、评分键或原始设计。模型无执行权限。HTTP 失败或格式不符时停止，不自动重复收费请求。
