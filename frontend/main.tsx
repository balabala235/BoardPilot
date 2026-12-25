import { Studio } from "./Studio";
import { api, Models } from "./Models";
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
  FolderOpen,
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
  imported?: { session: string; path: string };
  version: string;
  bridge: string;
  model: { enabled: boolean; provider: string; model: string; remote: boolean };
};
const tabs = ["工程概览", "元器件", "网络", "接口线索", "基础检查"];
const icons = [PanelLeft, Cpu, Network, Cable, ScanLine];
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
  const [studio, show] = useState(true);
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
  const [settings, configure] = useState(false);
  const copy = status?.imported;
  const [logOpen, expand] = useState(false);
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
  const d = project?.diagnostics || [];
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
  async function bind(id: string) {
    clear();
    setSid(id);
    if (!id) return;
    const binding = await request("select", { sid: id });
    token.current = binding.token;
    setProject(await request("read", { sid: id, token: binding.token }));
  }
  function read(id: string) {
    run("绑定并读取工程", () => bind(id));
  }
  function importLocal(select?: () => void) {
    if (
      active.current ||
      !confirm(
        "选择独立目录中的 .eprj3。配套文件将复制到本机隔离目录，在专业版后台读取，原件不变，不发送给模型。打开后替换上一个后台导入，不关闭你的窗口。",
      )
    )
      return;
    run(
      "请选择本机工程文件",
      async () => {
        const opened = await api("tasks/import", {
          kind: "native",
          confirm: true,
        });
        if (opened.cancelled) return;
        wait("正在核对后台副本的原理图与 PCB，首次读取可能需要一两分钟");
        const state = await request("status");
        if (
          state.imported?.session !== opened.session ||
          !state.sessions.some(
            (s: Session) => s.id === opened.session && s.headless,
          )
        )
          throw Error("工作副本窗口未就绪，请刷新窗口后选择");
        select?.();
        setStatus(state);
        await bind(opened.session);
      },
      false,
    );
  }
  function disconnect() {
    if (!copy) return;
    run(
      "关闭导入的后台副本",
      async () => {
        await api("tasks/disconnect", { kind: "native", id: copy.session });
        if (sid === copy.session) {
          clear();
          setSid("");
        }
        setStatus(await request("status"));
      },
      false,
    );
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
          <option value="">连接已有 EDA 窗口（可选）</option>
          {status?.sessions.map((s) => (
            <option key={s.id} value={s.id}>
              {s.label} ·{" "}
              {s.id === copy?.session
                ? "导入副本"
                : s.headless
                  ? "后台"
                  : "窗口"}{" "}
              {s.id.slice(0, 6)}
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
        {copy && (
          <button disabled={!!busy} onClick={disconnect}>
            关闭后台副本
          </button>
        )}
        <span className={status ? "ok" : ""}>
          ● {status ? (project ? "已读取工程" : "EDA 桥接可用") : "尚未连接"}
        </span>
        <button onClick={() => configure(true)}>
          <SlidersHorizontal size={15} />
          设置
        </button>
        <button onClick={() => show(!studio)}>
          {studio ? "工程浏览" : "返回工作台"}
        </button>
      </header>
      <div hidden={!studio}>
        <Studio
          request={request}
          importLocal={importLocal}
          copyPath={sid && copy?.session === sid ? copy.path : undefined}
          busy={!!busy}
          configuring={settings}
          feedback={error || busy}
          project={project}
          sid={sid}
          token={token.current}
          settings={() => configure(true)}
          browse={() => show(false)}
        />
      </div>
      {!studio && (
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
                {i < (project?.schematics.length || 0)
                  ? "原理图"
                  : "PCB"} · {v.name}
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
                <h2>打开硬件工程</h2>
                <p>
                  选择本机 .eprj3 文件，或从顶部连接已有窗口。
                  <br />
                  本地文件会在独立副本中打开。读取会激活图页。
                </p>
                <button className="primary" onClick={() => importLocal()}>
                  <FolderOpen size={16} />
                  打开本地工程
                </button>
                <button onClick={() => show(true)}>
                  查看已交付工程或新建设计 <ArrowRight size={16} />
                </button>
              </div>
            )}
            {project && (
              <>
                {copy?.session === sid && (
                  <p className="location">后台导入副本 · {copy.path}</p>
                )}
                <div className="eyebrow">
                  快照 {fmt(project.evidence.time)} ·
                  仅定期检查身份，编辑后请刷新 · 导出时复核内容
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
                          器件位置示意 <small>图元中心 · 点击查看引脚</small>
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
          <section>
            <h3>工程决策</h3>
            <button onClick={() => show(true)}>进入任务工作台</button>
            <p>读回仅反映采集时刻。请勿在采集期间切换或编辑文档。</p>
          </section>{" "}
        </main>
      )}
      <footer>
        <button onClick={() => expand(!logOpen)}>
          <Terminal size={16} />
          操作记录
        </button>
        <span className="latest">{error || logs[0]}</span>
        <span className="ok">
          <ShieldCheck size={14} />{" "}
          {studio ? "默认只读 · 仅写授权副本" : "浏览只读"}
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
      {settings && <Models close={() => configure(false)} />}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
