import { Preview } from "./Preview";
import { useEffect, useRef, useState } from "react";
import { api, consent } from "./Models";
export function Studio({
  sid,
  token,
  project,
  settings,
  browse,
  sessions,
  request,
  configuring,
  feedback,
  busy,
}: any) {
  const [library, lib] = useState(""),
    [words, allow] = useState("");
  const [view, pane] = useState("任务"),
    [n, docAt] = useState(0),
    [fold, toggle] = useState(false),
    [width, resize] = useState(320);
  const docs = project ? [...project.schematics, ...project.pcbs] : [];
  const [mode, setMode] = useState("从零设计"),
    [text, ask] = useState(""),
    [t, set] = useState<any>(),
    [history, recent] = useState<any[]>([]),
    [cfg, model] = useState<any>(),
    [msg, say] = useState(""),
    [locks, lock] = useState<string[]>([]),
    [files, add] = useState<any>({}),
    [preset, presetTo] = useState("标准分析"),
    [limit, max] = useState(5),
    [budget, cap] = useState(40000);
  const [submitting, pending] = useState(false);
  const generation = useRef(0);
  const binding = useRef("");
  const drafts = useRef(
    new Map<string, { mode: string; text: string; locks: string[] }>(),
  );
  const bound = project
    ? [sid, project.uuid, project.evidence.revision].join("/")
    : "";
  useEffect(() => {
    const before = binding.current;
    if (before === bound) return;
    binding.current = bound;
    generation.current++;
    pending(false);
    if (before) {
      if (!t) drafts.current.set(before, { mode, text, locks });
      reset();
      docAt(0);
      say("已解除上一工程绑定，附件和任务未带入。原任务可在最近任务中查看。");
    }
    if (bound && !t && !text && drafts.current.has(bound)) {
      const draft = drafts.current.get(bound)!;
      setMode(draft.mode);
      ask(draft.text);
      lock(draft.locks);
      say("已恢复该工程的草稿，请重新核对附件。");
    }
  }, [bound]);
  async function init() {
    try {
      model((await api("local/init")).active);
      recent(await api("tasks/history"));
    } catch (e) {
      say(String(e));
    }
  }
  useEffect(() => {
    if (!configuring) init();
  }, [configuring]);
  async function load(id: string, selected = false) {
    const current = generation.current;
    try {
      const x = await api("tasks/get", { id });
      if (generation.current !== current) return;
      set(x);
      setMode(x.mode);
      lock(x.locks);
      if (selected) {
        cap(x.budget);
        max(x.limit);
        presetTo("自定义");
      }
      const mismatch =
        x.project_id &&
        (project?.uuid !== x.project_id ||
          project?.evidence.revision !== x.revision);
      if (mismatch)
        say("此记录属于其他工程或旧快照，仅可回看。请绑定原工程或新建任务。");
      add(
        mismatch
          ? {}
          : Object.fromEntries(
              ["module", "firmware"]
                .filter((k) => x[k] && Object.keys(x[k]).length > 0)
                .map((k) => [k, x[k]]),
            ),
      );
      if (!x.running) init();
    } catch (e) {
      if (generation.current === current) say(String(e));
    }
  }
  useEffect(() => {
    if (t?.running) {
      const interval = setTimeout(() => load(t.id), 400);
      return () => clearTimeout(interval);
    }
  }, [t]);
  async function submit(ai: boolean) {
    if (submitting) return;
    const current = generation.current;
    pending(true);
    try {
      const public_keywords =
        mode === "从零设计" && library
          ? words
              .split(/[,，]/)
              .map((x) => x.trim())
              .filter(Boolean)
          : [];
      const active = (await api("local/init")).active;
      if (current !== generation.current) return;
      if (ai && !active) {
        settings();
        return;
      }
      if (
        ai &&
        !consent(
          active,
          "本轮最多 " +
            limit +
            " 次。任务累计软预算 " +
            budget +
            " Token，不能保证费用封顶。需求和追问、上轮方案摘要、锁定条件" +
            (mode === "从零设计"
              ? "，不读取工程"
              : "，发送脱敏文档索引、器件及规格、坐标、脚号、网络及检查摘要") +
            "，模型可读取下列附件的全部字段 " +
            (Object.keys(files).join("、") || "无") +
            "。允许发给官方库及模型的公开关键词：" +
            public_keywords.join("、") +
            "。请勿包含密钥或隐私。",
        )
      )
        return;
      const a = await api("tasks/start", {
        ...files,
        library,
        public_keywords,
        mode,
        text,
        locks,
        sid,
        token,
        id: t?.id,
        consent: ai,
        active,
        limit,
        budget,
      });
      if (current !== generation.current) return;
      pane("任务");
      drafts.current.delete(bound);
      say("");
      ask("");
      await load(a.id);
    } catch (e) {
      if (current === generation.current) say(String(e));
    } finally {
      if (current === generation.current) pending(false);
    }
  }
  function download(md: boolean) {
    if (
      !confirm("导出包含方案、工程位号或用户输入摘要。对外分享前请检查并脱敏。")
    )
      return;
    let data = JSON.stringify(
      {
        mode: t.mode,
        status: t.status,
        delivery: t.delivery,
        executed: false,
        audit: t.audit,
        issues,
        partial: t.partial,
        reports: t.reports,
        questions: t.questions,
      },
      null,
      2,
    );
    if (md)
      data = [
        "# " + t.mode,
        "状态 " + t.status + " · 仅为规划，未修改工程",
        "## 保护范围",
        t.locks.join("、"),
        ...(t.partial
          ? [
              t.partial.title,
              t.partial.reason,
              t.partial.pending,
              t.partial.resume,
              JSON.stringify(t.partial.checks),
            ]
          : []),
        "## 待确认",
        ...t.questions,
        ...t.reports.flatMap((r: any) => [
          "## " + r.plan.title,
          r.status,
          r.plan.rationale,
          "供电与计算 " + r.plan.power,
          "独立复算 " + JSON.stringify(r.calculation ?? "无"),
          "验收 " + r.plan.acceptance.join("、"),
          ...r.plan.connections,
          "BOM " + r.plan.bom.join("、"),
          "风险 " + r.plan.risks.join("、"),
        ]),
        "## 本轮检查",
        "    " + JSON.stringify(t.audit ?? {}),
        ...issues.map(
          (x: any) => x.rule + " · " + x.severity + " × " + x.count,
        ),
      ]
        .map((s) => s.replaceAll("<", "&lt;"))
        .join("\n\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([data], { type: "text/plain" }));
    a.download = "plan-" + t.id + (md ? ".md" : ".json");
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  function reset() {
    generation.current++;
    pending(false);
    pane("任务");
    lib("");
    allow("");
    set(undefined);
    lock([]);
    ask("");
    say("");
    add({});
    init();
  }
  const matching =
    !t?.project_id ||
    (t.project_id === project?.uuid &&
      t.revision === project?.evidence.revision);
  const ready =
    (mode === "从零设计" || project) &&
    text.trim() &&
    !t?.running &&
    !submitting &&
    !busy &&
    matching;
  const checks = Object.entries(t?.audit || {});
  const failed = checks
    .filter(([name, value]) => value === "FAIL" && name !== "原理图无报告项")
    .map(([name]) => (name === "官方 DRC" ? "PCB DRC" : name));
  const unknown = checks
    .filter(([, value]) => value === "UNKNOWN")
    .map(([name]) => name);
  const warnings = t?.audit?.["原理图官方警告及错误合计"];
  const issues = t?.evidence?.E0?.data?.checks?.issues ?? [];
  return (
    <main
      className="studio"
      style={{
        gridTemplateColumns:
          (fold ? "0px" : "200px") + " minmax(380px,1fr) " + width + "px",
      }}
    >
      <aside style={{ visibility: fold ? "hidden" : "visible" }}>
        <button
          className="primary"
          onClick={() => {
            drafts.current.delete(bound);
            reset();
          }}
        >
          ＋ 新建任务
        </button>
        <button className="nav" onClick={() => pane("任务")}>
          任务与报告
        </button>
        {project && (
          <>
            <h3>{project.name}</h3>
            {docs.map((d, i) => (
              <button
                className="nav"
                key={d.id}
                onClick={() => {
                  docAt(i);
                  pane("预览");
                }}
              >
                {i < project.schematics.length ? "原理图" : "PCB"} · {d.name}
              </button>
            ))}
            {["器件与 BOM", "网络", "检查"].map((k) => (
              <button className="nav" key={k} onClick={() => pane(k)}>
                {k}
              </button>
            ))}
          </>
        )}
        <h3>最近任务</h3>
        {history.map((x) => (
          <button
            className="nav"
            key={x.id}
            onClick={() => {
              reset();
              load(x.id, true);
            }}
          >
            {x.mode} · {x.time ? new Date(x.time).toLocaleString() : x.status}
          </button>
        ))}
        <button onClick={browse}>浏览工程资源 →</button>
      </aside>
      <article>
        <div className="tools">
          <button onClick={() => toggle(!fold)}>
            {fold ? "展开资源" : "收起资源"}
          </button>
          <button onClick={() => pane("任务")}>任务与报告</button>
          <span className="eyebrow">
            只读 · {project?.name || "未绑定工程"}
          </span>
        </div>
        {project && view !== "任务" ? (
          <>
            {view === "预览" && docs[n] && (
              <Preview
                key={docs[n].id + token}
                request={request}
                doc={docs[n]}
                sch={n < project.schematics.length}
                project={project}
                token={token}
                sid={sid}
              />
            )}
            {view === "器件与 BOM" && (
              <>
                <h3>原理图物料 · 未核实采购信息</h3>
                <table>
                  <thead>
                    <tr>
                      <th>位号</th>
                      <th>型号</th>
                      <th>封装</th>
                    </tr>
                  </thead>
                  <tbody>
                    {project.schematics.flatMap((d: any) =>
                      d.parts.map((p: any) => (
                        <tr key={d.id + p.id}>
                          <td>{p.ref}</td>
                          <td>{p.model || "—"}</td>
                          <td>{p.footprint || "未确认"}</td>
                        </tr>
                      )),
                    )}
                  </tbody>
                </table>
              </>
            )}
            {view === "网络" &&
              docs.map((d) => (
                <div key={d.id}>
                  <h3>{d.name}</h3>
                  {d.nets.map((v: any) => (
                    <p key={v.name}>
                      {v.name} ·{" "}
                      {v.endpoints
                        .map((x: any) => x.ref + "-" + x.pin)
                        .join("、")}
                    </p>
                  ))}
                </div>
              ))}
            {view === "检查" && (
              <>
                <h3>读回诊断 · {project.diagnostics.length} 条</h3>
                {project.diagnostics.map((v: any, i: number) => (
                  <p key={i}>
                    {v.target} · {v.message}
                  </p>
                ))}
                <p>官方检查请运行工程审查，未覆盖项保持未知。</p>
              </>
            )}
          </>
        ) : (
          <>
            <h2>设计与工程决策</h2>
            {feedback && <p role="status">{feedback}</p>}
            <div className="row">
              {["从零设计", "智能改版", "工程审查"].map((x) => (
                <button
                  key={x}
                  disabled={!!t}
                  className={mode === x ? "active" : ""}
                  onClick={() => setMode(x)}
                >
                  {x}
                </button>
              ))}
            </div>
            {mode !== "从零设计" && !project && (
              <p>从顶部选择 EDA 窗口，读回后即可开始。</p>
            )}
            {msg && <div role="alert">{msg}</div>}
            {!!project?.diagnostics.length && mode !== "从零设计" && (
              <button className="diagnostics" onClick={() => pane("检查")}>
                读回诊断 {project.diagnostics.length} 项 ·{" "}
                {project.diagnostics[0].message} →
              </button>
            )}
            {t && (
              <>
                <h3>{t.status}</h3>
                {!!checks.length && t.project_id && (
                  <div className="review-summary" role="status">
                    <b>
                      {warnings != null &&
                        "原理图警告及错误 " + warnings + " 项 · "}
                      PCB DRC {t.audit["官方 DRC"] || "UNKNOWN"}
                    </b>
                    {!!failed.length && <div>未通过 · {failed.join("、")}</div>}
                    {!!unknown.length && (
                      <div>待核实 · {unknown.join("、")}</div>
                    )}
                    {!!issues.length && (
                      <details>
                        <summary>查看原理图规则与数量</summary>
                        {issues.map((issue: any, i: number) => (
                          <div key={i}>
                            {issue.rule || "规则未标明"} · {issue.severity} ×{" "}
                            {issue.count}
                          </div>
                        ))}
                      </details>
                    )}
                    {t.evidence?.official && (
                      <small>
                        官方检查{" "}
                        {new Date(t.evidence.official.time).toLocaleString()}
                      </small>
                    )}
                  </div>
                )}
                {t.allocation?.exceeded && (
                  <div role="alert">
                    已超出软预算 {Math.abs(t.allocation.remaining)}{" "}
                    Token，已停止后续调用。费用未知。
                  </div>
                )}
                <p>历史快照 · {t.project || "无工程"} · 继续时重新校验</p>
                {t.turns.map((s: string, i: number) => (
                  <div className="notice" key={i}>
                    {s}
                  </div>
                ))}
                {t.running && t.waiting && (
                  <p role="status">
                    {t.waiting.phase || "准备请求"} · 本次{" "}
                    {Math.floor(t.waiting.elapsed_ms / 1000)} 秒 /{" "}
                    {t.model.timeout} 秒
                    {t.waiting.last_data_ms != null &&
                      " · 距上次数据 " +
                        Math.max(
                          0,
                          Math.floor(
                            (t.waiting.elapsed_ms - t.waiting.last_data_ms) /
                              1000,
                          ),
                        ) +
                        " 秒"}
                  </p>
                )}
                {!!t.timings?.length && (
                  <details>
                    <summary>请求耗时</summary>
                    {t.timings.map((m: any, i: number) => (
                      <p key={i}>
                        第 {i + 1} 轮 · 响应头 {m.header_ms ?? "—"} ms · 首段{" "}
                        {m.first_data_ms ?? "—"} ms · 总计 {m.total_ms} ms
                      </p>
                    ))}
                  </details>
                )}
                {t.running && t.preview && (
                  <div className="notice" role="status">
                    生成中 · 未验证
                    <br />
                    {t.preview}
                  </div>
                )}
                {!!t.steps.length && (
                  <div className="notice">
                    <b>模型解读</b> {t.steps.at(-1).summary}
                    {["constraints", "preferences"].map((k, i) => (
                      <p key={k}>
                        {i ? "偏好" : "约束"} ·{" "}
                        {Array.from(
                          new Set(t.steps.flatMap((x: any) => x[k])),
                        ).join("、") || "未提取"}
                      </p>
                    ))}
                  </div>
                )}
                {t.partial && (
                  <div role="alert">
                    <b>{t.partial.title}</b>
                    <p>{t.partial.pending}</p>
                    <p>未核实 {t.partial.unknown.join("、")}</p>
                    {t.partial.resume}
                  </div>
                )}
                <details open={t.running}>
                  <summary>执行记录 · {t.events.length} 条</summary>
                  {t.events.map((e: any, i: number) => (
                    <div key={i} className="evidence">
                      {e.time.slice(11, 19)} UTC　{e.message}
                    </div>
                  ))}
                </details>
                {t.running ? (
                  <button
                    onClick={() =>
                      api("tasks/cancel", { id: t.id }).then(() =>
                        say("已请求停止，等待在途调用返回"),
                      )
                    }
                  >
                    取消任务
                  </button>
                ) : (
                  <div className="row">
                    <button onClick={() => download(false)}>导出 JSON</button>
                    <button onClick={() => download(true)}>
                      导出 Markdown
                    </button>
                    <button
                      onClick={async () => {
                        if (confirm("删除本机记录？")) {
                          await api("tasks/delete", { id: t.id });
                          reset();
                        }
                      }}
                    >
                      删除任务
                    </button>
                  </div>
                )}
                {t.questions.map((q: string) => (
                  <p key={q} className="ok">
                    {q}
                  </p>
                ))}
                {t.reports.map((r: any, i: number) => (
                  <div key={i}>
                    {r.status === "FAIL"
                      ? "已拒绝"
                      : i === 0
                        ? "优先复核 · 未授权实施"
                        : "备选"}
                    <Report r={r} />
                  </div>
                ))}
                <details>
                  <summary>工具证据与提案记录</summary>
                  <pre>
                    {JSON.stringify([t.evidence, t.rounds, t.steps], null, 2)}
                  </pre>
                </details>
              </>
            )}
          </>
        )}
      </article>
      <section>
        <input
          aria-label="助手宽度"
          type="range"
          min="290"
          max="425"
          value={width}
          onChange={(e) => resize(+e.target.value)}
        />
        <h3>设计助手</h3>
        <select
          aria-label="助手模式"
          disabled={!!t}
          value={mode}
          onChange={(e) => setMode(e.target.value)}
        >
          {["从零设计", "智能改版", "工程审查"].map((m) => (
            <option key={m}>{m}</option>
          ))}
        </select>
        {t && (
          <p>{t.running ? t.events.at(-1)?.message || t.status : t.status}</p>
        )}
        <textarea
          placeholder={
            t ? "补充资料或继续提问" : "描述需求、现有资源和必须保留的条件…"
          }
          value={text}
          disabled={submitting}
          onChange={(e) => ask(e.target.value)}
        />
        <div className="row">
          <button disabled={!ready || !!t?.model} onClick={() => submit(false)}>
            本机基础检查
          </button>
          <button
            disabled={!ready || (!!t && !t.model)}
            onClick={() => submit(true)}
          >
            {cfg ? "授权并规划" : "配置模型"}
          </button>
        </div>
        <p>
          基础检查与 AI 请分任务运行。历史保存在本机，报告可能包含工程信息。
        </p>

        <h3>{project?.name || "未绑定工程"}</h3>
        <button onClick={settings}>{cfg?.model || "模型管理中心"}</button>
        <h3>禁止修改</h3>
        {["接线", "固件", "原理图", "PCB", "换件"].map((k) => (
          <label key={k}>
            <input
              type="checkbox"
              checked={locks.includes(k)}
              disabled={t?.locks.includes(k)}
              onChange={() =>
                lock(
                  locks.includes(k)
                    ? locks.filter((x) => x !== k)
                    : [...locks, k],
                )
              }
            />
            {k}
          </label>
        ))}
        <h3>资料 · JSON</h3>
        {["firmware", "module"].map((k, i) => (
          <label key={k} className="file">
            {i ? "模块" : "固件"}
            {files[k] ? "已载入" : ""}
            <input
              type="file"
              accept=".json"
              onChange={async (e) => {
                const current = generation.current;
                try {
                  const f = e.target.files?.[0];
                  if (!f || f.size > 12000) throw Error();
                  const v = JSON.parse(await f.text());
                  if (
                    !v ||
                    typeof v !== "object" ||
                    Array.isArray(v) ||
                    !Object.keys(v).length
                  )
                    throw Error();
                  if (generation.current === current)
                    add((prev: object) => ({ ...prev, [k]: v }));
                } catch {
                  say("需要 12 KB 内 JSON 对象");
                }
              }}
            />
          </label>
        ))}
        {mode === "从零设计" && (
          <details>
            <summary>公开器件检索授权</summary>
            <p>
              只向系统库发送下列公开词，器件资料可返回模型。选择 CLI
              会话不读取其工程。
            </p>
            <select
              aria-label="器件库会话"
              value={library}
              onChange={(e) => lib(e.target.value)}
            >
              <option value="">不授权</option>
              {sessions.map((x: any) => (
                <option key={x.id} value={x.id}>
                  {x.label} · {x.id.slice(0, 6)}
                </option>
              ))}
            </select>
            <textarea
              aria-label="公开检索词"
              value={words}
              onChange={(e) => allow(e.target.value)}
              placeholder="仅公开词，逗号分隔，最多10条"
            />
          </details>
        )}
        <h3>任务累计软预算 · {budget} Token</h3>
        <select
          aria-label="任务预算"
          value={preset}
          onChange={(e) => {
            const k = e.target.value;
            presetTo(k);
            const v = (
              {
                快速分析: [3, 20000],
                标准分析: [5, 40000],
                深度分析: [8, 80000],
              } as Record<string, number[]>
            )[k];
            if (v) {
              max(v[0]);
              cap(v[1]);
            }
          }}
        >
          {["快速分析", "标准分析", "深度分析", "自定义"].map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
        <details open={preset === "自定义"}>
          <summary>高级设置 · 至多 {limit} 次</summary>
          <h3>单轮调用上限 · 1 至 8</h3>
          <input
            type="number"
            value={limit}
            min={1}
            max={8}
            onChange={(e) => max(+e.target.value)}
          />
          <p>包含续问，服务用量优先，缺失时预估，实际费用未知</p>
          <input
            type="number"
            min={1}
            max={100000}
            value={budget}
            onChange={(e) => cap(+e.target.value)}
          />
        </details>
        {t?.allocation && (
          <details>
            <summary>用量与预留</summary>已计 {t.allocation.spent ?? "—"} /{" "}
            {t.allocation.user} · 末轮预留 {t.allocation.reserved} · 费用未知
            <pre>{JSON.stringify(t.usage, null, 2)}</pre>
          </details>
        )}
        {t && (
          <>
            <p>
              请求 {t.calls} 次 · {t.elapsed_ms ?? "—"} ms
            </p>
            <p>
              Token{" "}
              {t.usage.map((u: any) => u.tokens ?? "未知").join(" / ") || "—"}
            </p>
            <h3>检查覆盖</h3>
            {Object.entries(t.audit || {}).map(([k, v]) => (
              <div className="row" key={k}>
                {k}
                <b>{String(v)}</b>
              </div>
            ))}
          </>
        )}
        <p>UNKNOWN 表示证据不足。零异常不构成生产许可。</p>
      </section>
    </main>
  );
}
function Report({ r }: any) {
  const p = r.plan;
  return (
    <div className="notice">
      <h3>
        {p.title} · {r.status}
      </h3>
      <p>
        {p.scope.join(" + ")}　{p.rationale}
      </p>
      {r.calculation && (
        <details open>
          <summary>独立计算 · {r.calculation.status}</summary>
          <pre>{JSON.stringify(r.calculation, null, 2)}</pre>
        </details>
      )}
      <b>{p.modules.join(" → ")}</b>
      <p>
        候选 BOM　{p.bom.join("、")}
        <br />
        连接　{p.connections.join("、")}
        <br />
        供电　{p.power}
        <br />
        风险　{p.risks.join("、")}
        <br />
        预期变化　{p.changes.join("、")}
        <br />
        验收　{p.acceptance.join("、")}
      </p>
      <details>
        <summary>逐项判定与依据 {p.evidence.join(" ")}</summary>
        <pre>{JSON.stringify(r, null, 2)}</pre>
      </details>
    </div>
  );
}
