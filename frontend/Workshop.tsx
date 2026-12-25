import { useEffect, useState } from "react";
import { taskApi, type Item } from "./useTasks";
import "./workshop.css";

type Part = {
  code: string;
  model: string;
  brand?: string;
  footprint: string;
  description: string;
};
export type Job = Item & {
  resumable?: boolean;
  clarifications?: { question: string; answer: string }[];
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
type Controls = {
  job: Job;
  pending: boolean;
  run: (action: string) => void;
  pick: (key: string) => void;
  canSearch: boolean;
};
const time = (s: string) => new Date(s).toLocaleTimeString();
export function NativeReport({
  job,
  run,
  pending,
}: Pick<Controls, "job" | "run" | "pending">) {
  const id = job.id;
  const [error, say] = useState("");
  const [tab, view] = useState("pcb"),
    [image, show] = useState(""),
    [zoom, toggle] = useState(false);
  useEffect(() => {
    say("");
    let alive = true;
    show("");
    toggle(false);
    if (job.status === "交付" && job.previews?.includes(tab))
      taskApi("image", { kind: "native", id, view: tab })
        .then((a) => {
          if (alive) show(a.src);
        })
        .catch((e) => {
          if (alive) say(e.message);
        });
    return () => {
      alive = false;
    };
  }, [id, tab, job?.status]);
  const p = job.plan,
    c = job.calculation;
  const done = job.status === "交付";
  return (
    <div className="workshop">
      {error && <p role="alert">{error}</p>}
      <div className="row">
        <h2>{job.source ? "增量改版" : "从零设计"} · 原生工程</h2>
        <strong>{job.status}</strong>
      </div>
      {job.reason && <p className="attention">{job.reason}</p>}
      {done && (
        <>
          <div className="row">
            {[
              ["pcb", "PCB"],
              ["sch", "原理图"],
              ...(job.previews?.includes("assembly")
                ? [["assembly", "三维装配"]]
                : []),
            ].map(([k, v]) => (
              <button key={k} aria-pressed={tab === k} onClick={() => view(k)}>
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
            {job.pcbPassed ? "通过" : "待核实"} · 已核对 {job.traces} 段铜线 ·
            重开一致
          </p>
          {job.schIssues?.map((x, i) => (
            <p key={i}>{x.rule}</p>
          ))}
          <p>
            {job.threeD ? "官方三维视图已打开验证。" : "三维显示仍待核实。"}
            打样、装配和实物功能尚未验证。
          </p>
        </>
      )}
      <details open={!done}>
        <summary>用户需求</summary>
        <p>{job.request}</p>
      </details>
      {!!job.clarifications?.length && (
        <details>
          <summary>补充记录 · {job.clarifications.length} 次</summary>
          {job.clarifications.map((entry, i) => (
            <p key={i}>
              {entry.question}
              <br />
              {entry.answer}
            </p>
          ))}
        </details>
      )}
      {job.question && <p className="attention">{job.question}</p>}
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
              {c.range_mA.map((x) => x.toFixed(3)).join(" – ")} mA · 电阻峰值{" "}
              {c.peak_each_mW.toFixed(2)} mW · 额定功率为峰值的 {c.power_margin}{" "}
              倍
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
          <p>来源为嘉立创器件库。实时库存、价格、数据手册与装配空间需复核。</p>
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
    </div>
  );
}
export function NativeActions({
  job,
  pending,
  run,
  pick,
  canSearch,
}: Controls) {
  const p = job.plan;
  return (
    <div className="workshop actions">
      {p && (
        <div className="scope">
          <b>{job.source ? "只新增支路，锁定原板" : "空白工程 · 创建单支路"}</b>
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
      {(job.running || ["待授权", "待补充"].includes(job.status)) && (
        <button disabled={pending} onClick={() => run("cancel")}>
          停止后续操作
        </button>
      )}
      {job.status === "停止" &&
        job.resumable &&
        !!job.failure &&
        !job.correction &&
        job.round < 3 &&
        (!job.source || job.recovery) && (
          <button
            onClick={() => run("correct")}
            disabled={pending || !canSearch}
          >
            根据失败证据重新规划
          </button>
        )}
      {job.status === "停止" && p && !job.failure && (
        <button disabled={pending || !canSearch} onClick={() => run("retry")}>
          新副本复核原提案
        </button>
      )}
      {job.failure?.facts.pads?.map((p) => (
        <p className="attention" key={p.ref + p.n}>
          {p.ref}.{p.n} 实测焊盘 ({p.x}, {p.y}) {job.failure?.facts.unit}
        </p>
      ))}
      {job.recovery && <p className="location">已独立恢复 {job.recovery}</p>}
      {job.correction && (
        <button onClick={() => pick(job.correction!)}>查看后续纠错任务</button>
      )}
      {job.prior && (
        <button onClick={() => pick(job.prior!)}>查看上一次任务</button>
      )}
      <h3>执行记录</h3>
      <p>
        此次任务请求 {job.calls} 次 · 纠错 {job.round} / 3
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
    </div>
  );
}
