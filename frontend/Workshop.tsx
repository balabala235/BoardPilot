import { useEffect, useRef, useState } from "react";
import { api, consent } from "./Models";
import "./workshop.css";

type Item = {
  id: string;
  time: string;
  status: string;
  request: string;
  source: string;
};
type Part = {
  code: string;
  model: string;
  brand?: string;
  footprint: string;
  description: string;
};
type Job = Item & {
  events: { message: string; time: string }[];
  plan?: {
    summary: string;
    comparison: string;
    risks: string;
    led: string;
    resistor: string;
    port: string;
    width: number;
    height: number;
    order: string;
    positive: string;
    v: number;
    row: number;
  };
  calculation?: {
    current_mA: number;
    peak_each_mW: number;
    range_mA: number[];
    power_margin: number;
  };
  parts: Record<string, Part>;
  bom?: Record<string, string>;
  pins?: unknown;
  digest?: string;
  question?: string;
  reason?: string;
  failure?: {
    reason: string;
    facts: {
      pads?: { ref: string; n: string; x: number; y: number }[];
      unit?: string;
    };
  };
  splits?: { net: string; pieces: string[] }[];
  candidates?: Part[];
  prior?: string;
  correction?: string;
  path?: string;
  previews?: string[];
  ends?: string[][];
  oldEnds?: string[][];
  round: number;
  recovery?: string;
  traces?: number;
  schIssues?: { rule: string }[];
  pcbPassed?: boolean;
  threeD?: boolean;
  calls: number;
  elapsed: number;
};
const busy = (s: string) =>
  ["准备", "规划中", "执行中", "正在停止"].includes(s);
const time = (s: string) => new Date(s).toLocaleTimeString();
export function Workshop({ visible }: { visible: boolean }) {
  const [items, list] = useState<Item[]>([]),
    [job, select] = useState<Job>(),
    [id, choose] = useState(""),
    [source, base] = useState(""),
    [draft, write] = useState(""),
    [answer, reply] = useState("");
  const [message, say] = useState(""),
    [pending, set] = useState(false),
    [enabled, enable] = useState(true);
  const [tab, view] = useState("pcb"),
    [image, show] = useState(""),
    [zoom, toggle] = useState(false);
  const selected = useRef("");
  const call = (verb: string, body = {}) => api("execution/" + verb, body);
  async function history() {
    const data = await call("history");
    list(data.items);
    enable(data.enabled);
    if (!selected.current && data.current) pick(data.current);
  }
  function pick(key: string) {
    selected.current = key;
    choose(key);
    select(undefined);
    say("");
    reply("");
    show("");
    view("pcb");
  }
  useEffect(() => {
    if (visible)
      api("local/init")
        .then(history)
        .catch((e) => say(e.message));
  }, [visible]);
  useEffect(() => {
    if (!visible || !id) return;
    let alive = true,
      timer = 0;
    async function refresh() {
      try {
        const a = await call("get", { id });
        if (!alive || selected.current !== id) return;
        select(a);
        if (busy(a.status)) timer = window.setTimeout(refresh, 1800);
        else await history();
      } catch (e: any) {
        if (alive) say(e.message);
      }
    }
    refresh();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [id, visible, job?.status]);
  useEffect(() => {
    let alive = true;
    show("");
    toggle(false);
    if (job?.previews?.includes(tab))
      call("image", { id, view: tab })
        .then((a) => {
          if (alive) show(a.src);
        })
        .catch((e) => say(e.message));
    return () => {
      alive = false;
    };
  }, [id, tab, job?.status]);
  async function run(verb: string) {
    say("");
    set(true);
    try {
      let payload: Record<string, unknown> = { id };
      if (["start", "answer", "correct"].includes(verb)) {
        const { active } = await api("local/init");
        if (!active)
          throw Error("请先在设置中启用模型。工程浏览和本机检查仍可使用。");
        if (
          !consent(
            active,
            "本次需求、公开器件检索词、最小电路事实与必要的失败证据。最多 20 次模型请求。将创建隔离空白工程或副本，写入设计另行授权。",
          )
        )
          return;
        payload = {
          ...payload,
          text: verb === "answer" ? answer : draft,
          source,
          consent: true,
          active,
        };
      } else if (verb === "approve") {
        if (
          !confirm(
            "只授权本次方案写入独立副本。既有铜线必须保持原几何。未锁定的供电线仅允许在接入点分段。是否执行并保存重开？",
          )
        )
          return;
        payload.digest = job?.digest;
      } else if (verb === "retry") payload.confirm = true;
      const a = await call(verb, payload);
      if (verb === "open") {
        say("已请求专业版打开交付工程");
        return;
      }
      if (a.id !== id) pick(a.id);
      select(a);
      await history();
    } catch (e: any) {
      say(e.message);
    } finally {
      set(false);
    }
  }
  const p = job?.plan,
    c = job?.calculation;
  const ready = items.filter((a) => a.status === "交付" && !a.source);
  const done = job?.status === "交付";
  return (
    <main className="workshop">
      <aside>
        <button className="accent" onClick={() => pick("")}>
          ＋ 新建工程任务
        </button>
        <h4>本机工程记录</h4>
        {items.map((a) => (
          <button
            key={a.id}
            className={"run-card " + (id === a.id ? "picked" : "")}
            onClick={() => pick(a.id)}
          >
            <span>
              {a.source ? "增量改版" : "从零设计"} · {a.status}
            </span>
            <b>{a.request.slice(0, 44)}</b>
            <small>{new Date(a.time).toLocaleString()}</small>
          </button>
        ))}
      </aside>
      <article>
        {message && (
          <p role="alert" className="attention">
            {message}
          </p>
        )}
        {!id ? (
          <div className="brief">
            <small>BOARDPILOT / 原生工程</small>
            <h2>设计一块指示板</h2>
            <p>
              当前支持低压直流、两针电源接口与贴片指示支路。可在已验收的单支路板上新增一条支路。其他工程请使用决策工作台。
            </p>
            <label>
              起点
              <select value={source} onChange={(e) => base(e.target.value)}>
                <option value="">从零设计 · 新建空白工程</option>
                {ready.map((a) => (
                  <option key={a.id} value={a.id}>
                    智能改版 · {time(a.time)} · {a.request.slice(0, 32)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              设计需求
              <textarea
                value={draft}
                onChange={(e) => write(e.target.value)}
                placeholder="描述供电、指示功能、电流目标和需要保留的条件。请勿填写密钥或私人资料。"
                maxLength={1800}
              />
            </label>
            {source && (
              <p>保留原有元件、端点、板框和走线。仅允许添加独立支路。</p>
            )}
            {!enabled && (
              <p className="attention">
                尚未启用隔离工程目录，当前只有只读能力。
              </p>
            )}
            <button
              className="accent"
              disabled={!enabled || !draft.trim() || pending}
              onClick={() => run("start")}
            >
              授权模型规划
            </button>
          </div>
        ) : (
          job && (
            <>
              <div className="row">
                <h2>{job.source ? "增量改版" : "从零设计"}</h2>
                <strong>{job.status}</strong>
              </div>
              {job.reason && <p className="attention">{job.reason}</p>}
              {done && (
                <>
                  <div className="row">
                    {[
                      ["pcb", "PCB"],
                      ["sch", "原理图"],
                      ...(job.previews?.includes("assembly")?[["assembly","三维装配"]]:[]),
                    ].map(([k, v]) => (
                      <button
                        key={k}
                        aria-pressed={tab === k}
                        onClick={() => view(k)}
                      >
                        {v}
                      </button>
                    ))}
                    <button onClick={() => run("open")} disabled={pending}>
                      在专业版打开
                    </button>
                  </div>
                  {image && (
                    <button className="canvas" onClick={() => toggle(!zoom)}>
                      <img src={image} alt={"官方画布 " + tab} />
                    </button>
                  )}
                  {zoom && (
                    <button
                      className="enlarged"
                      aria-label="关闭大图"
                      onClick={() => toggle(false)}
                    >
                      <img src={image} />
                    </button>
                  )}
                  <p className="location">{job.path}</p>
                  <p>
                    原理图 {job.schIssues?.length} 条检查项 · PCB{" "}
                    {job.pcbPassed ? "通过" : "待核实"} · 已核对 {job.traces}{" "}
                    段铜线 · 重开一致
                  </p>
                  {job.schIssues?.map((x, i) => (
                    <p key={i}>{x.rule}</p>
                  ))}
                  <p>
                    {job.threeD
                      ? "官方三维视图已打开验证。"
                      : "三维显示仍待核实。"}
                    打样、装配和实物功能尚未验证。
                  </p>
                </>
              )}
              <details open={!done}>
                <summary>用户需求</summary>
                <p>{job.request}</p>
              </details>
              {job.question && (
                <>
                  <p>{job.question}</p>
                  <textarea
                    value={answer}
                    onChange={(e) => reply(e.target.value)}
                  />
                  <button
                    disabled={!answer || pending}
                    onClick={() => run("answer")}
                  >
                    补充并继续
                  </button>
                </>
              )}
              {p && (
                <>
                  <h3>设计选择</h3>
                  <p>{p.summary}</p>
                  <details>
                    <summary>模型的候选比较与假设</summary>
                    <p>{p.comparison}</p>
                    <p>以上是模型提案。实际电流、端点和图元以程序复核为准。</p>
                  </details>
                  <p className="attention">{p.risks}</p>
                  {c && (
                    <p>
                      程序复算 · 当前支路 {c.current_mA.toFixed(3)} mA ·{" "}
                      {c.range_mA.map((x) => x.toFixed(3)).join(" – ")} mA ·
                      电阻峰值 {c.peak_each_mW.toFixed(2)} mW · 额定功率为峰值的{" "}
                      {c.power_margin} 倍
                    </p>
                  )}
                  <h3>器件清单</h3>
                  <table>
                    <thead>
                      <tr>
                        <th>位号</th>
                        <th>型号与品牌</th>
                        <th>商品编号</th>
                        <th>封装</th>
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(
                        job.bom ?? {
                          J1: p.port,
                          [job.source ? "D2" : "D1"]: p.led,
                          [job.source ? "R2" : "R1"]: p.resistor,
                        },
                      ).map(([ref, code]) => (
                        <tr key={ref}>
                          <td>{ref}</td>
                          <td>
                            {job.parts[code]?.model}
                            <br />
                            {job.parts[code]?.brand}
                          </td>
                          <td>{code}</td>
                          <td>{job.parts[code]?.footprint}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p>
                    来源为嘉立创器件库。实时库存、价格、数据手册与装配空间需复核。
                  </p>
                  {!!job.candidates?.length && (
                    <details>
                      <summary>本次检索到的候选料号</summary>
                      {job.candidates.map((x) => (
                        <p key={x.code}>
                          {x.code} · {x.model} · {x.footprint}
                        </p>
                      ))}
                    </details>
                  )}
                  {job.splits?.map((x) => (
                    <p key={x.net} className="attention">
                      {x.net} 原供电线在新支路接点分为 {x.pieces.length}{" "}
                      段。图元编号已变，原铜线位置、层、宽度和覆盖范围已核对。
                    </p>
                  ))}
                  {job.ends && (
                    <details>
                      <summary>实际端点差分</summary>
                      {job.ends.map((e) => (
                        <p key={e.join(".")}>
                          {job.oldEnds?.some((x) => x.join(".") === e.join("."))
                            ? "保留"
                            : "新增"}{" "}
                          · {e[0]}.{e[1]} → {e[2]}
                        </p>
                      ))}
                    </details>
                  )}
                </>
              )}
            </>
          )
        )}
      </article>
      <section>
        <h4>{job ? "执行记录" : "执行边界"}</h4>
        {!job ? (
          <>
            <p>1　先检索器件、计算并生成方案。</p>
            <p>2　核对选型、极性和修改范围后授权一次。</p>
            <p>3　在独立副本上执行、检查、保存和重开。</p>
            <p>出现异常时停止写入。原文件保持不动。</p>
          </>
        ) : (
          <>
            {p && (
              <div className="scope">
                <b>
                  {job.source
                    ? "只新增支路，锁定原板"
                    : "空白工程 · 创建单支路"}
                </b>
                <p>
                  {p.width} × {p.height} mm · 距上边 {p.row} mm
                </p>
                <p>
                  J1.{p.positive} 为电源正极 ·{" "}
                  {p.order === "R-D" ? "电阻 → LED" : "LED → 电阻"} → GND
                </p>
                <p>同步 PCB、放置、官方布线及保存重开</p>
              </div>
            )}
            {job.status === "待授权" && (
              <button
                className="accent"
                disabled={pending}
                onClick={() => run("approve")}
              >
                确认范围并执行一次
              </button>
            )}
            {(busy(job.status) ||
              ["待授权", "待补充"].includes(job.status)) && (
              <button disabled={pending} onClick={() => run("cancel")}>
                停止后续操作
              </button>
            )}
            {!!job.failure && !job.correction && job.round < 3 && (
              <button onClick={() => run("correct")} disabled={pending}>
                根据失败证据重新规划
              </button>
            )}
            {job.status === "停止" && p && !job.failure && (
              <button disabled={pending} onClick={() => run("retry")}>
                新副本复核原提案
              </button>
            )}
            {job.failure?.facts.pads?.map((p) => (
              <p className="attention" key={p.ref + p.n}>
                {p.ref}.{p.n} 实测焊盘 ({p.x}, {p.y}) {job.failure?.facts.unit}
              </p>
            ))}
            {job.recovery && (
              <p className="location">已独立恢复 {job.recovery}</p>
            )}
            {job.prior && (
              <button onClick={() => pick(job.prior!)}>查看上一次任务</button>
            )}
            <p>
              模型请求 {job.calls} 次 · 纠错 {job.round} / 3
            </p>
            {job.events
              .slice()
              .reverse()
              .map((e, i) => (
                <p key={i} className="trace">
                  <small>{time(e.time)}</small>
                  <br />
                  {e.message}
                </p>
              ))}
          </>
        )}
      </section>
    </main>
  );
}
