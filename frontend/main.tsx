import { useState, useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  CircuitBoard,
  Cpu,
  Network,
  Layers,
  Search,
  RefreshCw,
  ScanLine,
  SlidersHorizontal,
  Download,
  Sparkles,
  Send,
  Terminal,
  Cable,
  ShieldCheck,
  FileJson,
  X,
  PanelLeft,
  ArrowRight,
  FileText,
} from "lucide-react";
import "./style.css";

type Pin = { number: string; name: string | null; nets: string[] };
type Part = {
  ref: string;
  id: string;
  x: number;
  y: number;
  layer: number;
  model?: string;
  footprint?: string;
  pins: Pin[];
};
type Net = {
  name: string;
  hint?: string;
  endpoints: { ref: string; pin: string }[];
};
type Doc = {
  name: string;
  id: string;
  source: string;
  parts: Part[];
  nets: Net[];
};
type Project = {
  name: string;
  uuid: string;
  schematics: Doc[];
  pcbs: Doc[];
  diagnostics: {
    target: string;
    code: string;
    message: string;
    state: string;
  }[];
  state: string;
  resources: { kind: string; ref: string; nets: string[] }[];
  evidence: { time: string; revision: string };
};
type Session = { id: string; label: string; headless: boolean };
type Status = {
  sessions: Session[];
  version: string;
  bridge: string;
  model: { enabled: boolean; provider: string; model: string; remote: boolean };
};
const tabs = ["工程概览", "元器件", "网络", "接口线索", "基础检查"];
const icons = [PanelLeft, Cpu, Network, Cable, ScanLine];
const sample =
  "我想给当前电路板增加一个 IMU 姿态传感器，保留已有外设和两路串口，请分析是否需要修改电路板。";
const fmt = (s: string) =>
  new Date(s).toLocaleTimeString("zh-CN", { hour12: false });
function MapView({ doc, pick }: { doc: Doc; pick: (p: Part) => void }) {
  const parts = doc.parts.filter((p) => p.x != null && p.y != null);
  if (!parts.length) return <p>无可用坐标</p>;
  const xs = parts.map((p) => p.x),
    ys = parts.map((p) => p.y);
  const x = Math.min(...xs),
    y = Math.max(...ys);
  const scale = Math.min(
    620 / (Math.max(...xs) - x || 1),
    215 / (y - Math.min(...ys) || 1),
  );
  const left = (700 - (Math.max(...xs) - x) * scale) / 2,
    top = (270 - (y - Math.min(...ys)) * scale) / 2;
  return (
    <svg viewBox="0 0 700 270" className="map">
      {parts.map((p) => (
        <g
          key={p.id}
          transform={
            "translate(" +
            (left + (p.x - x) * scale) +
            " " +
            (top + (y - p.y) * scale) +
            ")"
          }
          onClick={() => pick(p)}
        >
          <title>
            {p.ref} · {p.footprint || "未获取封装"}
          </title>
          <rect x="-16" y="-10" rx="3" width="32" height="20" />
          <text textAnchor="middle" y="4">
            {p.ref}
          </text>
        </g>
      ))}
    </svg>
  );
}
function App() {
  const [status, setStatus] = useState<Status>(),
    [project, setProject] = useState<Project>(),
    [sid, setSid] = useState("");
  const [busy, wait] = useState(""),
    [error, fail] = useState(""),
    [logs, log] = useState<string[]>([]);
  const [tab, go] = useState(0),
    [idx, docAt] = useState(0),
    [search, filter] = useState(""),
    [focus, pick] = useState("");
  const [settings, configure] = useState(false),
    [question, ask] = useState(""),
    [ai, answer] = useState(""),
    [locks, lock] = useState<string[]>([]);
  const [files, attach] = useState<Record<string, object>>({}),
    [logOpen, expand] = useState(false);
  const token = useRef(""),
    active = useRef(false),
    generation = useRef(0);
  const docs = project ? [...project.schematics, ...project.pcbs] : [],
    doc = docs[idx];
  const parts = doc?.parts || [],
    nets = doc?.nets || [],
    part = parts.find((p) => p.ref === focus),
    net = nets.find((n) => n.name === focus);
  const counts = [
    null,
    parts.length,
    nets.length,
    project?.resources.length,
    project?.diagnostics.length,
  ];
  const d = project?.diagnostics || [],
    model = status?.model;
  const match = (s: string) =>
    s.toLowerCase().includes(search.trim().toLowerCase());
  function change(i: number, key = "") {
    go(i);
    pick(key);
    filter("");
  }
  function clear() {
    generation.current++;
    setProject(undefined);
    answer("");
    docAt(0);
    change(0);
    token.current = "";
  }
  async function request(action: string, body: object = {}) {
    const r = await fetch("/api/" + action, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-BoardPilot": "local" },
      body: JSON.stringify(body),
    });
    if (!r.ok) throw Error("请求失败 " + r.status + "，请检查数据和本机服务");
    const v = await r.json();
    if (v.log)
      log((l) =>
        [
          fmt(v.log.time) +
            "   " +
            action +
            " · " +
            v.log.calls
              .map(
                (c: { operation: string; status: string }) =>
                  c.operation + " " + c.status,
              )
              .join(" / ") +
            " · " +
            v.log.ms +
            " ms",
          ...l,
        ].slice(0, 30),
      );
    if (v.error) {
      log((l) => [v.error, ...l].slice(0, 30));
      throw Error(v.error);
    }
    return v.data;
  }
  async function run(label: string, f: () => Promise<void>, invalidate = true) {
    if (active.current) return;
    active.current = true;
    wait(label);
    fail("");
    try {
      await f();
    } catch (e) {
      const msg = String(e);
      fail(msg);
      if (invalidate || /STALE|OFFLINE|SESSION|NOT_READY/.test(msg)) {
        clear();
        setStatus(undefined);
        setSid("");
      }
    } finally {
      wait("");
      active.current = false;
    }
  }
  function discover() {
    run("检测 EDA", async () => {
      clear();
      setSid("");
      setStatus(await request("status"));
    });
  }
  useEffect(discover, []);
  useEffect(() => {
    if (!project) return;
    const t = setInterval(() => {
      if (!active.current) {
        const expected = generation.current;
        request("check", { sid, token: token.current }).catch((e) => {
          if (expected === generation.current) {
            clear();
            setSid("");
            setStatus(undefined);
            fail("编辑器连接或工程身份已失效，请重新检测。" + String(e));
          }
        });
      }
    }, 15000);
    return () => clearInterval(t);
  }, [project, sid]);
  function read(id: string) {
    run("绑定并读取工程", async () => {
      attach({});
      lock([]);
      ask("");
      clear();
      setSid(id);
      if (!id) return;
      const binding = await request("select", { sid: id });
      token.current = binding.token;
      setProject(await request("read", { sid: id, token: binding.token }));
    });
  }
  function exportFile() {
    run("导出快照", async () => {
      const a = document.createElement("a");
      a.href = URL.createObjectURL(
        new Blob(
          [
            JSON.stringify(
              await request("export", { sid, token: token.current }),
              null,
              2,
            ),
          ],
          { type: "application/json" },
        ),
      );
      a.download = "boardpilot-snapshot.json";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    });
  }
  function analyse() {
    if (!model?.enabled) {
      configure(true);
      return;
    }
    if (
      !confirm(
        "将向" +
          (model.remote ? "远程接口（可能计费）" : "本机模型") +
          "发送问题、勾选约束、资源摘要和所选 JSON 内容。请确认无密钥或敏感信息且允许发送。",
      )
    )
      return;
    run(
      "分析中",
      async () => {
        answer("");
        const res = await request("analyse", {
          sid,
          token: token.current,
          task: { question, locks, ...files, consent: true },
        });
        const p = res.proposal;
        answer(
          [
            "模型草案 · 未验证，不代表接口可用",
            p.goal,
            "约束 · " + p.constraints.join("、"),
            "缺少 · " + [...res.missing, ...p.missing].join("、"),
            ...p.options.map(
              (
                o: {
                  scope: string[];
                  risks: string[];
                  plan: string;
                  evidence: string[];
                },
                i: number,
              ) =>
                i +
                1 +
                ". " +
                o.plan +
                " [" +
                o.scope.join("、") +
                "] " +
                (res.rejected.includes(i) ? "证据不足或与锁冲突" : "") +
                "\n风险 · " +
                o.risks.join("、") +
                "\n证据 · " +
                o.evidence
                  .map(
                    (k) =>
                      res.evidence[k].ref +
                      " " +
                      res.evidence[k].nets.join("/"),
                  )
                  .join("、"),
            ),
            res.status === "需补证或重选"
              ? "推荐已搁置，请核实资料。"
              : "待复核方案 " + (p.recommendation + 1) + " · " + p.reason,
            res.status + " · 未授权修改",
          ].join("\n\n"),
        );
      },
      false,
    );
  }
  function table() {
    if (tab === 1 && part)
      return (
        <>
          <button onClick={() => pick("")}>← 元器件列表</button>
          <h2>
            {part.ref}　{part.model}
          </h2>
          <p>
            {part.footprint || "封装未知"}　X {part.x}　Y {part.y}　
            {part.layer ? "层 " + part.layer : ""}
          </p>
          <table>
            <thead>
              <tr>
                <th>引脚号</th>
                <th>引脚名</th>
                <th>连接网络</th>
              </tr>
            </thead>
            <tbody>
              {part.pins.map((p, i) => (
                <tr key={i}>
                  <td>{p.number}</td>
                  <td>{p.name || "—"}</td>
                  <td>
                    {p.nets.length
                      ? p.nets.map((n) => (
                          <button key={n} onClick={() => change(2, n)}>
                            {n}
                          </button>
                        ))
                      : "无网表记录"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      );
    if (tab === 2 && net)
      return (
        <>
          <button onClick={() => pick("")}>← 网络列表</button>
          <h2>{net.name}</h2>
          <p>
            {net.hint
              ? "网名推测 " + net.hint + "，电气功能待确认"
              : "未推断功能"}
          </p>
          {net.endpoints.map((e, i) => (
            <button key={i} onClick={() => change(1, e.ref)}>
              {e.ref} · {e.pin}
            </button>
          ))}
        </>
      );
    if (tab === 3)
      return (
        <>
          <p>原理图网名线索。请核对用途、占用、地址、供电与上拉。</p>
          {project?.resources
            .filter((r) => match(r.kind + r.ref + r.nets))
            .map((r, i) => (
              <div className="row" key={i}>
                <strong>{r.ref}</strong>
                {r.kind}
                <span>{r.nets.join(" / ")}</span>
              </div>
            ))}
        </>
      );
    if (tab === 4)
      return (
        <>
          <p>仅检查采集完整性与端点关系，未运行 ERC 或 DRC。</p>
          {!d.length && <p>当前范围未发现异常</p>}
          {d
            .filter((x) => match(x.target + x.message + x.code))
            .map((x, i) => (
              <div className="row" key={i}>
                <strong>{x.target}</strong>
                {x.message}
                <em>{x.state}</em>
              </div>
            ))}
        </>
      );
    if (tab === 2)
      return (
        <table>
          <thead>
            <tr>
              <th>网络名称</th>
              <th>端点</th>
              <th>推测类型</th>
            </tr>
          </thead>
          <tbody>
            {nets
              .filter((n) => match(n.name))
              .map((n) => (
                <tr key={n.name} onClick={() => pick(n.name)}>
                  <td>{n.name}</td>
                  <td>{n.endpoints.length}</td>
                  <td>{n.hint || "—"}</td>
                </tr>
              ))}
          </tbody>
        </table>
      );
    return (
      <table>
        <thead>
          <tr>
            <th>位号</th>
            <th>型号</th>
            <th>封装</th>
            <th>引脚</th>
            <th>坐标</th>
          </tr>
        </thead>
        <tbody>
          {parts
            .filter((p) => match(p.ref + (p.model || "") + (p.footprint || "")))
            .map((p) => (
              <tr key={p.id} onClick={() => change(1, p.ref)}>
                <td>{p.ref}</td>
                <td>{p.model || "—"}</td>
                <td>{p.footprint || "未获取"}</td>
                <td>{p.pins.length}</td>
                <td>
                  {p.x} , {p.y}
                </td>
              </tr>
            ))}
        </tbody>
      </table>
    );
  }
  return (
    <>
      <header>
        <div className="brand">
          <CircuitBoard />
          BoardPilot <small>v0.1.0-dev</small>
        </div>
        <select
          aria-label="工程窗口"
          disabled={!!busy}
          value={sid}
          onChange={(e) => read(e.target.value)}
        >
          <option value="">选择已打开的 EDA 窗口</option>
          {status?.sessions.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label} · {s.headless ? "后台" : "窗口"} {s.id.slice(0, 6)}
            </option>
          ))}
        </select>
        <button
          disabled={!!busy}
          onClick={() => (sid ? read(sid) : discover())}
        >
          <RefreshCw size={15} />
          刷新{sid ? "工程" : "窗口"}
        </button>
        <span className={status ? "ok" : ""}>
          ● {status ? "EDA 已连接" : "尚未连接"}
        </span>
        <button onClick={() => configure(true)}>
          <SlidersHorizontal size={15} />
          设置
        </button>
      </header>
      <main>
        <aside>
          <h4>
            工程资源{" "}
            <button
              title="重新检测窗口并清除当前选择"
              disabled={!!busy}
              onClick={discover}
            >
              <RefreshCw size={14} />
            </button>
          </h4>
          <div className="project">
            <Layers size={16} />
            {project?.name || "未选择工程"}
          </div>
          {docs.map((v, i) => (
            <button
              className={"nav " + (idx === i ? "doc" : "")}
              key={v.id}
              onClick={() => {
                docAt(i);
                change(0);
              }}
            >
              <FileText size={15} />
              {i < (project?.schematics.length || 0) ? "原理图" : "PCB"} ·{" "}
              {v.name}
            </button>
          ))}
          {d
            .filter(
              (x) => x.code.endsWith("ERROR") || x.code.endsWith("ABSENT"),
            )
            .map((v, i) => (
              <p key={i}>
                {v.code.split("_")[0]} · {v.message}
              </p>
            ))}
          <h4>数据浏览</h4>
          {tabs.map((n, i) => {
            const I = icons[i];
            return (
              <button
                key={i}
                className={"nav " + (tab === i ? "active" : "")}
                disabled={!project}
                onClick={() => change(i)}
              >
                <I size={16} />
                {n}
                <small>{counts[i]}</small>
              </button>
            );
          })}
          {project && (
            <button className="export" onClick={exportFile}>
              <Download size={15} />
              复核并导出匿名连接图
            </button>
          )}
        </aside>
        <article>
          {error && <div role="alert">{error}</div>}
          {busy && <p className="ok">{busy}…</p>}
          {!project && !busy && (
            <div className="empty">
              <CircuitBoard size={50} />
              <h2>读取已有硬件工程</h2>
              <p>
                在嘉立创 EDA 专业版打开工程，然后从顶部选择窗口。
                <br />
                读取会激活图页，不保存或改写设计。
              </p>
              <button onClick={discover}>
                检测编辑器 <ArrowRight size={16} />
              </button>
            </div>
          )}
          {project && (
            <>
              <div className="eyebrow">
                快照 {fmt(project.evidence.time)} · 仅定期检查身份，编辑后请刷新
                · 导出时复核内容
              </div>
              <div className="eyebrow">
                {project.name}　/　{doc?.name || "无可用文档"}
              </div>
              <h2>
                {tabs[tab]}{" "}
                <small>
                  {project.state === "KNOWN"
                    ? "已采集"
                    : project.state === "CONFLICT"
                      ? "存在冲突"
                      : "待补证"}
                </small>
              </h2>
              {tab === 0 && (
                <>
                  <div className="metrics">
                    {["元器件", "引脚", "网络", "已分配封装"].map((t, i) => (
                      <div key={t}>
                        {t}
                        <b>
                          {doc
                            ? [
                                parts.length,
                                parts.reduce((a, c) => a + c.pins.length, 0),
                                nets.length,
                                parts.filter((p) => p.footprint).length,
                              ][i]
                            : "—"}
                        </b>
                      </div>
                    ))}
                  </div>
                  {doc && (
                    <>
                      <h3>
                        器件位置 <small>图元中心 · 点击查看引脚</small>
                      </h3>
                      <MapView doc={doc} pick={(p) => change(1, p.ref)} />
                    </>
                  )}
                  <h3>采集证据</h3>
                  <div className="evidence">
                    {doc?.source} · {fmt(project.evidence.time)}
                    <br />
                    工程 ID　{project.uuid}
                    <br />
                    快照 SHA-256　{project.evidence.revision}
                  </div>
                  <h3>元器件明细</h3>
                </>
              )}
              {tab > 0 && !focus && (
                <label className="search">
                  <Search size={16} />
                  <input
                    value={search}
                    placeholder="筛选当前列表"
                    onChange={(e) => filter(e.target.value)}
                  />
                </label>
              )}
              {table()}
              {tab > 0 && (
                <p>
                  {doc?.source} · {fmt(project.evidence.time)}
                </p>
              )}
            </>
          )}
        </article>
        <section key={sid + generation.current} inert={!!busy}>
          <h4>
            <Sparkles size={16} /> AI 改版分析
          </h4>
          <div className="notice">
            {model?.enabled ? model.model : "基础模式 · AI 未启用"}
            <p>
              {model?.enabled
                ? "仅生成建议，所有工程操作保持只读。"
                : "无需密钥即可查看工程、追踪网络与检查缺项。"}
            </p>
            <button onClick={() => configure(true)}>
              模型配置 <ArrowRight size={14} />
            </button>
          </div>
          <h3>改版需求</h3>
          <textarea
            placeholder="描述目标功能及必须保留的条件…"
            value={question}
            onChange={(e) => {
              ask(e.target.value);
              answer("");
            }}
          />
          <button
            onClick={() => {
              ask(sample);
              answer("");
            }}
          >
            填入 IMU 示例需求
          </button>
          <h3>禁止修改</h3>
          {["接线", "固件", "原理图", "PCB"].map((t) => (
            <label key={t}>
              <input
                type="checkbox"
                checked={locks.includes(t)}
                onChange={() => {
                  answer("");
                  lock(
                    locks.includes(t)
                      ? locks.filter((s) => s !== t)
                      : [...locks, t],
                  );
                }}
              />
              {t}
            </label>
          ))}
          <h3>补充资料 · JSON</h3>
          {["firmware", "module"].map((k, i) => (
            <label className="file" key={k + sid}>
              <FileJson size={16} />
              {i ? "模块规格" : "固件配置"}
              <input
                type="file"
                accept=".json"
                onChange={async (e) => {
                  const f = e.target.files?.[0];
                  if (!f) return;
                  answer("");
                  try {
                    if (f.size > 20000) throw Error();
                    const v = JSON.parse(await f.text());
                    if (!v || Array.isArray(v) || typeof v !== "object")
                      throw Error();
                    attach((old) => ({ ...old, [k]: v }));
                    fail("");
                  } catch {
                    attach((old) =>
                      Object.fromEntries(
                        Object.entries(old).filter(([n]) => n !== k),
                      ),
                    );
                    fail("需要 20 KB 内的 JSON 对象");
                  }
                }}
              />
            </label>
          ))}
          <button
            className="primary"
            onClick={analyse}
            disabled={!!busy || !project || !question.trim() || !model?.enabled}
          >
            <Send size={15} />
            只读分析
          </button>
          {ai && <div className="result">{ai}</div>}
        </section>
      </main>
      <footer>
        <button onClick={() => expand(!logOpen)}>
          <Terminal size={16} />
          操作记录
        </button>
        <span className="latest">{error || logs[0]}</span>
        <span className="ok">
          <ShieldCheck size={14} /> 只读
        </span>
        {status?.bridge}
      </footer>
      {logOpen && (
        <div className="logs">
          {logs.map((l, i) => (
            <p key={i}>{l}</p>
          ))}
        </div>
      )}
      {settings && (
        <div className="shade">
          <div className="dialog">
            <button onClick={() => configure(false)}>
              <X size={16} />
            </button>
            <h2>本机设置</h2>
            <p>
              {status?.version || "EDA 未连接"}
              <br />
              模型 · {model?.model || "未配置"}
            </p>
            <p>
              配置由启动终端管理。修改后重新启动。CLI 自动发现失败时，请设置
              BOARDPILOT_CLI 为专业版可执行文件路径。
            </p>
            <h3>本地 Ollama</h3>
            <p>
              使用本地已下载模型，将 BOARDPILOT_MODEL 设置为其名称。默认地址为
              127.0.0.1:11434。禁止使用云端转发模型。
            </p>
            <p>
              远程接口需显式授权。请参阅
              docs/installation.md，不要将密钥输入任务或上传文件。
            </p>
          </div>
        </div>
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
