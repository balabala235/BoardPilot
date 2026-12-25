import { Preview } from "./Preview";
import { AnalysisReport } from "./AnalysisReport";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  CircuitBoard,
  FileSearch,
  FolderOpen,
  GitBranch,
  PanelLeft,
  History,
  ShieldCheck,
  Settings2,
  ChevronRight,
} from "lucide-react";
import { NativeReport, NativeActions } from "./Workshop";
import {
  useTasks,
  taskApi,
  permissions,
  type Catalog,
  type Ref,
  type Item,
} from "./useTasks";

const modes = ["从零设计", "智能改版", "工程审查"];
const modeIcons = [CircuitBoard, GitBranch, FileSearch];
const describe = (x: Item) =>
  (x.request || x.mode).replace(/\s+/g, " ").slice(0, 42);
type Draft = { text: string; locks: string[] };
export function Studio({
  sid,
  token,
  project,
  settings,
  browse,
  importLocal,
  copyPath,
  request,
  configuring,
  feedback,
  busy,
}: any) {
  const {
    job,
    t,
    task,
    cfg,
    msg,
    say,
    history,
    reset,
    refresh,
    pending: submitting,
    pick,
    act,
    generation,
    catalog,
    grant,
    words,
    allow,
    valid,
    canSearch,
  } = useTasks(configuring, settings);
  const [view, pane] = useState("任务"),
    [n, docAt] = useState(0),
    [fold, toggle] = useState(false),
    [width, resize] = useState(338);
  const docs = project ? [...project.schematics, ...project.pcbs] : [];
  const [mode, setMode] = useState(modes[0]),
    [source, base] = useState(""),
    [text, ask] = useState(""),
    [locks, lock] = useState<string[]>([]),
    [files, add] = useState<any>({}),
    [preset, presetTo] = useState("标准分析"),
    [limit, max] = useState(5),
    [budget, cap] = useState(40000);
  const bound = project
    ? [sid, project.uuid, project.evidence.revision].join("/")
    : "";
  const binding = useRef("");
  const [filter, filterBy] = useState("全部");
  const drafts = useRef(new Map<string, Draft>());
  const panel = useRef<HTMLElement>(null);
  const conversation = useRef<HTMLElement>(null);
  const delivered = history.items.filter(
    (x) => x.kind === "native" && x.status === "交付",
  );
  const origin = delivered.find((x) => x.id === source);
  const items = history.items.filter(
    (x) =>
      filter === "全部" ||
      (filter === "已交付" ? x.status === "交付" : x.kind === "analysis"),
  );
  const matching =
    !t?.project_id ||
    (source
      ? source === t.source && !!origin
      : t.project_id === project?.uuid &&
        t.revision === project?.evidence.revision);
  const fromReview = !!t && mode !== t.mode;
  const hasBase = mode === modes[0] || !!(source ? origin : project);
  const reviewing = job?.status === "交付" && !job.archive_warning;
  const needsWindow = mode !== modes[0] && !source && !job;
  const livePreview = view !== "任务" && project && !needsWindow;
  const free =
    !task?.running &&
    !submitting &&
    !(needsWindow && busy) &&
    !livePreview &&
    matching;
  const ready = free && hasBase && !!text.trim();
  const nativeSupported =
    history.enabled &&
    (mode === modes[0] || (mode === modes[1] && origin && !origin.source));
  const restriction = locks.length || Object.keys(files).length;
  const nativeReady =
    free &&
    nativeSupported &&
    canSearch &&
    !restriction &&
    (!!text.trim() || (!!t && !fromReview));
  const canAnswer = job?.status === "待补充";
  const canRetry =
    job?.status === "停止" &&
    ((!!job.plan && !job.failure) ||
      (!!job.failure &&
        job.resumable &&
        !job.correction &&
        job.round < 3 &&
        (!job.source || !!job.recovery)));

  const projectLabel =
    mode === modes[0]
      ? "不读取当前窗口"
      : source
        ? "交付记录 " + source.slice(0, 6)
        : project?.name || "未选择工程";

  function key(m = mode, s = source, b = bound, taskId = task?.id) {
    return [taskId || "draft", m, m === modes[0] ? "" : s || b].join("/");
  }
  function stash(k = key()) {
    if (text || locks.length) drafts.current.set(k, { text, locks });
    else drafts.current.delete(k);
  }
  function restore(k: string, required: string[] = []) {
    const draft = drafts.current.get(k);
    ask(draft?.text || "");
    lock(Array.from(new Set([...required, ...(draft?.locks || [])])));
  }
  function top() {
    pane("任务");
    if (panel.current) panel.current.scrollTop = 0;
    if (conversation.current) conversation.current.scrollTop = 0;
  }
  function start(m: string, s = "", fresh = false) {
    stash();
    reset();
    add({});
    setMode(m);
    base(s);
    const k = key(m, s, bound, "");
    if (fresh) drafts.current.delete(k);
    restore(k);
    top();
  }
  useEffect(() => {
    if (t?.locks?.length && matching)
      lock((old) => Array.from(new Set([...old, ...t.locks])));
  }, [t?.run_id, t?.locks?.length, matching]);
  function revise() {
    stash();
    setMode(modes[1]);
    restore(key(modes[1]), locks);
    grant("off");
    allow("");
    say("已保留审查需求和锁定项。请补充希望改变的功能，提交时重新核对工程。");
    top();
  }
  useEffect(() => {
    const before = binding.current;
    binding.current = bound;
    docAt(0);
    if (before === bound) return;
    if (!source && mode !== modes[0] && !job) {
      if (!before && !task) {
        if (!text && !locks.length) restore(key());
        grant("off");
        allow("");
        return;
      }
      stash(key(mode, source, before));
      reset();
      add({});
      restore(key(mode, source, bound, ""));
      say("已切换工程。草稿按工程隔离，附件和授权请重新确认。");
      top();
    }
  }, [bound]);
  async function select(ref: Ref, expectedRun?: string) {
    stash();
    top();
    add({});
    ask("");
    lock([]);
    base("");
    const x = await pick(ref);
    if (!x) return;
    if (expectedRun && expectedRun !== x.run_id)
      say("前序分析已有新对话，当前显示该任务的最新记录。");
    setMode(x.mode);
    base(x.source || "");
    const mismatch =
      x.project_id &&
      !x.source &&
      (project?.uuid !== x.project_id ||
        project?.evidence.revision !== x.revision);
    if (mismatch) {
      say("此记录属于其他工程或旧快照，仅可回看。请绑定原工程或新建任务。");
      return;
    }
    restore(key(x.mode, x.source || "", bound, x.id), x.locks);
    if (x.kind === "analysis") {
      cap(x.budget);
      max(x.limit);
      presetTo("自定义");
      add(
        Object.fromEntries(
          ["module", "firmware"]
            .filter((k) => x[k] && Object.keys(x[k]).length)
            .map((k) => [k, x[k]]),
        ),
      );
    }
  }
  function pickJob(id: string) {
    select({ kind: "native", id });
  }
  function continueDelivery(m: string) {
    if (!reviewing || !job) return;
    start(m, job.id);
    if (text.trim()) {
      drafts.current.delete(key());
      ask(text);
    }
  }
  async function submit(kind: "local" | "model" | "native") {
    const native = kind === "native";
    const ai = kind !== "local";
    const nextMode = reviewing ? modes[2] : mode;
    const target = reviewing && job ? job.id : source;
    const link = t && (native || fromReview || !!t.model !== ai);
    const body = {
      ...files,
      mode: nextMode,
      source: target,
      text:
        reviewing && !ai && !text.trim()
          ? "复核交付时的端点、保存重开及官方检查记录"
          : text,
      locks,
      ...(link
        ? { parent: t.id, parent_run: t.run_id }
        : t
          ? { id: t.id }
          : {}),
      ...(!native
        ? { sid: target ? "" : sid, token: target ? "" : token, limit, budget }
        : {}),
    };
    const notice = native
      ? nativeConsent
      : ai
        ? "本轮最多 " +
          limit +
          " 次。任务累计软预算 " +
          budget +
          " Token。需求、追问、前序摘要和锁定条件" +
          (nextMode === modes[0]
            ? "，不读取工程"
            : "，发送脱敏文档索引、器件、坐标、脚号、网络及检查摘要" +
              (target ? "，含交付支路的标称参数与计算值" : "")) +
          "。模型可读附件的全部字段 " +
          (Object.keys(files).join("、") || "无") +
          "。软预算不能保证费用封顶。"
        : "";
    if (await act("start", native ? "native" : "analysis", body, notice)) {
      filterBy("全部");
      drafts.current.delete(key());
      setMode(nextMode);
      base(target);
      ask("");
      top();
    }
  }
  const nativeConsent =
    "本轮需求和补充、前序需求与建议、最小电路事实、公开器件及必要的失败证据。每个方案至多 20 次请求，软预算 180000 Token。会准备隔离空白工程或副本，实际写入另行授权。";
  async function run(verb: string) {
    if (!job) return;
    const notice = ["answer", "correct"].includes(verb) ? nativeConsent : "";
    if (
      await act(
        verb,
        "native",
        { id: job.id, ...(verb === "answer" ? { text } : {}) },
        notice,
      )
    ) {
      if (verb === "answer") {
        drafts.current.delete(key());
        ask("");
      }
      top();
    }
  }
  return (
    <main
      className="studio"
      style={{
        gridTemplateColumns:
          (fold ? "0px" : "clamp(210px,17vw,260px)") +
          " minmax(370px,1fr) " +
          width +
          "px",
      }}
    >
      <aside style={{ visibility: fold ? "hidden" : "visible" }}>
        <button
          className="primary"
          disabled={submitting}
          onClick={() => start(mode, source, !task)}
        >
          ＋ 新建任务
        </button>
        <button
          className="nav"
          disabled={!!busy || submitting || task?.running}
          onClick={() => importLocal(() => start(modes[2]))}
        >
          <FolderOpen size={16} />
          打开本地工程
        </button>
        <button className="nav" onClick={browse}>
          <CircuitBoard size={16} />
          浏览窗口数据
          <ArrowRight size={14} />
        </button>
        {delivered.length > 0 && (
          <div className="project-list">
            <h4>
              我的工程 <small>{delivered.length} 份交付</small>
            </h4>
            {delivered
              .filter(
                (x) => !x.source || !delivered.some((d) => d.id === x.source),
              )
              .map((first) => {
                const versions = [
                  first,
                  ...delivered.filter((x) => x.source === first.id).reverse(),
                ];
                return (
                  <div key={first.id} className="versions">
                    <span>{describe(first)}</span>
                    {versions.map((x) => (
                      <button
                        className="nav"
                        key={x.id}
                        disabled={submitting}
                        onClick={() => pickJob(x.id)}
                        aria-pressed={
                          reviewing ? job?.id === x.id : source === x.id
                        }
                        title={x.request}
                      >
                        <GitBranch size={13} />
                        {x.source ? "改版" : "初版"} · {x.id.slice(0, 6)}
                      </button>
                    ))}
                  </div>
                );
              })}
          </div>
        )}
        {project && (
          <>
            <h3>当前窗口 · {project.name}</h3>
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
        <h4>
          <span>最近任务</span>
          <button aria-label="刷新任务" onClick={refresh}>
            <History size={15} />
          </button>
        </h4>
        {history.warning && <p role="alert">{history.warning}</p>}
        {history.items.length === 0 && (
          <p>规划、审查和工程交付都保存在本机。</p>
        )}
        <div className="history-filter" role="group" aria-label="筛选任务">
          {["全部", "已交付", "只读"].map((x) => (
            <button
              key={x}
              aria-pressed={x === filter}
              onClick={() => filterBy(x)}
            >
              {x}
            </button>
          ))}
        </div>
        {!!history.items.length && !items.length && <p>没有符合条件的记录。</p>}
        {items.map((x) => (
          <button
            key={x.kind + x.id}
            className="run-card"
            disabled={submitting}
            aria-current={
              task?.kind === x.kind && task?.id === x.id ? "true" : undefined
            }
            onClick={() => select(x)}
          >
            <span>
              {x.mode} · {x.status}
            </span>
            <b>{describe(x)}</b>
            <small>
              {x.kind === "native" ? "原生工程" : "只读分析"} ·{" "}
              {x.time &&
                new Date(x.time).toLocaleString("zh-CN", {
                  month: "numeric",
                  day: "numeric",
                  hour: "2-digit",
                  minute: "2-digit",
                  hour12: false,
                })}
            </small>
          </button>
        ))}
      </aside>
      <article ref={panel}>
        <div className="tools">
          <button
            aria-label={fold ? "展开资源" : "收起资源"}
            onClick={() => toggle(!fold)}
          >
            <PanelLeft size={15} />
          </button>
          <button onClick={() => pane("任务")} aria-pressed={view === "任务"}>
            任务与报告
          </button>
          {task?.parent && (
            <button
              onClick={() =>
                select({ kind: "analysis", id: task.parent }, task.parent_run)
              }
            >
              前序分析
            </button>
          )}
          {source && (
            <button onClick={() => pickJob(source)}>查看来源工程</button>
          )}
          <span className="eyebrow">
            {view !== "任务"
              ? "窗口只读 · " + project?.name
              : reviewing && job
                ? "交付快照 · " + job.id.slice(0, 6)
                : job
                  ? "独立副本"
                  : projectLabel}
          </span>
        </div>
        {msg && <div role="alert">{msg}</div>}
        {copyPath && needsWindow && (
          <p className="location">当前窗口 · 工作副本 · {copyPath}</p>
        )}
        {feedback && (needsWindow || !busy) && (
          <p role="status">
            {String(feedback).includes("OFFLINE")
              ? "EDA 未连接。交付记录可离线核对，查库或执行前请启动专业版并刷新窗口。"
              : feedback}
          </p>
        )}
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
        ) : job ? (
          <NativeReport
            key={job.id}
            job={job}
            run={run}
            pending={submitting}
            askPart={(ref) => {
              if (!text.trim())
                ask(
                  "请结合此板的实际连接和选型依据，说明 " +
                    ref +
                    " 的作用与需要复核的参数。",
                );
              else ask(text + " " + ref);
              conversation.current?.querySelector("textarea")?.focus();
            }}
          />
        ) : (
          <>
            {!t && (
              <>
                <h2 className="work-title">硬件设计工作台</h2>
                <div className="mode-tabs" role="group" aria-label="选择任务">
                  {modes.map((x, i) => {
                    const Icon = modeIcons[i];
                    return (
                      <button
                        key={x}
                        disabled={submitting}
                        aria-pressed={mode === x}
                        onClick={() => {
                          if (mode !== x) start(x);
                        }}
                      >
                        <Icon size={17} />
                        {x}
                      </button>
                    );
                  })}
                </div>
                <div className="intro">
                  <h2>
                    {mode === modes[0]
                      ? "从需求开始设计"
                      : mode === modes[1]
                        ? "为已有工程规划改动"
                        : "核对已有工程"}
                  </h2>
                  {mode !== modes[0] && (
                    <>
                      <label>
                        选择工程
                        <select
                          aria-label="选择工程"
                          value={source}
                          disabled={submitting}
                          onChange={(e) => start(mode, e.target.value)}
                        >
                          <option value="">
                            {project
                              ? "当前窗口 · " + project.name
                              : "从顶部选择 EDA 窗口，或选择已交付工程"}
                          </option>
                          {delivered.map((x) => (
                            <option key={x.id} value={x.id}>
                              交付 · {describe(x)} · {x.id.slice(0, 6)}
                            </option>
                          ))}
                        </select>
                      </label>
                      {!!source && (
                        <p>
                          交付快照只读。提交后将核对原生文件及保存重开记录，查看编辑器最新状态请绑定顶部窗口。
                        </p>
                      )}
                    </>
                  )}
                  <p>
                    {mode === modes[0]
                      ? "说明设计用途、电源、接口和尺寸要求。可先让助手比较方案，也可直接准备可执行的原生工程方案。"
                      : mode === modes[1]
                        ? "描述新增功能和必须保留的对象。助手会结合已有器件、引脚及网络分析修改范围。"
                        : "可直接运行本机检查，也可请模型结合工程证据说明风险。审查后可保留上下文继续改版。"}
                  </p>
                  {mode !== modes[2] && (
                    <div className="flow">
                      <span>需求与选型</span>
                      <ChevronRight />
                      <span>确认方案</span>
                      <ChevronRight />
                      <span>副本执行</span>
                      <ChevronRight />
                      <span>重开验收</span>
                    </div>
                  )}
                  {mode !== modes[2] && (
                    <p className="coverage">
                      <ShieldCheck size={18} />
                      {!history.enabled
                        ? "未启用隔离工程目录，当前可进行只读分析。"
                        : mode === modes[0]
                          ? "原生执行当前支持低压直流、贴片指示支路及两针电源。其他电路可进行通用规划。"
                          : nativeSupported
                            ? "可在独立副本上新增一条指示支路，保护原有器件、端点、走线和板框。"
                            : "只读规划适用于已绑定工程。原生改版目前仅支持已交付的单支路板。"}
                    </p>
                  )}
                </div>
                {(origin || (mode === modes[0] && delivered[0])) && (
                  <DeliveryCard item={origin || delivered[0]} open={pickJob} />
                )}
              </>
            )}
            {t && <h2 className="work-title">{t.mode} · 只读分析</h2>}
            {!source && !!project?.diagnostics.length && mode !== modes[0] && (
              <button className="diagnostics" onClick={() => pane("检查")}>
                读回诊断 {project.diagnostics.length} 项 ·{" "}
                {project.diagnostics[0].message} →
              </button>
            )}
            {t && (
              <AnalysisReport
                t={t}
                cancel={() => act("cancel", "analysis", { id: t.id })}
                remove={async () => {
                  if (await act("delete", "analysis", { id: t.id }))
                    start(mode, source);
                }}
              />
            )}
          </>
        )}
      </article>
      <section ref={conversation}>
        <div className="assistant-title">
          <h3>设计助手</h3>
          <button onClick={settings} title={cfg?.model || "模型管理中心"}>
            <Settings2 size={15} />
            模型管理
          </button>
        </div>
        <p className="subline">
          {mode} ·{" "}
          {reviewing && job
            ? "交付快照 " + job.id.slice(0, 6)
            : job
              ? job.source
                ? "基于交付 " + job.source.slice(0, 6)
                : "原生工程"
              : projectLabel}
        </p>
        {task && (
          <div className="pulse" role="status">
            {task.running
              ? task.events.at(-1)?.message || task.status
              : task.status}
            {task.catalog && task.catalog !== "off" && (
              <small>
                {task.running ? "本轮" : "上轮"}检索 ·{" "}
                {task.catalog === "auto"
                  ? "自主选择公开词"
                  : task.public_keywords?.join("、")}
              </small>
            )}
          </div>
        )}
        {livePreview && (
          <button className="next" onClick={top}>
            当前预览来自其他窗口，返回本任务
          </button>
        )}
        {source && !job && <p>仅使用交付快照，未重新运行 EDA 检查。</p>}
        {reviewing && job && (
          <>
            <textarea
              aria-label="关于交付工程的问题"
              disabled={submitting || !!livePreview}
              placeholder="继续询问这块板的器件、接线或功耗，也可描述希望改动的功能…"
              value={text}
              onChange={(e) => ask(e.target.value)}
            />
            <div className="submit-row">
              <button
                disabled={submitting || !!livePreview}
                onClick={() => submit("local")}
              >
                本机复核
              </button>
              <button
                className="primary"
                disabled={submitting || !!livePreview || !text.trim()}
                onClick={() => submit("model")}
              >
                {cfg ? "向 AI 提问" : "配置模型"}
              </button>
            </div>
            <p className="scope-caption">
              基于这次交付记录。未读取手动编辑，也未重新运行 DRC。
            </p>
            <button
              className="next"
              disabled={submitting || !!livePreview}
              onClick={() => continueDelivery(modes[1])}
            >
              {job.source ? "只读改版规划" : "基于此板改版"}
              <ArrowRight size={14} />
            </button>
            <button
              disabled={submitting || !!livePreview}
              onClick={() => continueDelivery(modes[2])}
            >
              审查此工程
            </button>
            {history.items.some(
              (x) => x.kind === "analysis" && x.source === job.id,
            ) && (
              <details className="options">
                <summary>此版本的对话与检查</summary>
                {history.items
                  .filter((x) => x.kind === "analysis" && x.source === job.id)
                  .map((x) => (
                    <button
                      key={x.id}
                      disabled={submitting}
                      onClick={() => select(x)}
                    >
                      {describe(x)}
                    </button>
                  ))}
              </details>
            )}
          </>
        )}
        {job &&
          !job.failure &&
          !job.correction &&
          !job.running &&
          (job.status.startsWith("会话中止") ||
            job.status === "已取消" ||
            (job.status === "停止" && !job.plan)) && (
            <button
              className="next"
              disabled={submitting}
              onClick={() => {
                start(job.mode, job.source);
                ask(job.request);
                say("已带入原需求，请核对来源和约束。重新规划需再次授权。");
              }}
            >
              用原需求新建草稿
            </button>
          )}
        {t?.mode === modes[2] && !fromReview && (
          <button
            className="next"
            disabled={!free || !hasBase}
            onClick={revise}
          >
            带入审查结果继续改版 <ArrowRight size={14} />
          </button>
        )}
        {(!job || canAnswer) && (
          <>
            {canAnswer && <p>{job?.question}</p>}
            <textarea
              aria-label="设计需求"
              placeholder={
                canAnswer
                  ? "回答设计助手的问题"
                  : fromReview
                    ? "说明要新增或调整的功能…"
                    : t
                      ? "补充资料或继续提问"
                      : mode === modes[2]
                        ? "描述希望检查的连接、接口或风险…"
                        : "描述功能、供电、目标参数和需要保留的条件…"
              }
              value={text}
              disabled={submitting}
              onChange={(e) => ask(e.target.value)}
            />
          </>
        )}
        {!task?.running && (!job || canAnswer || canRetry) && (
          <div className="catalog">
            <label>
              公开器件检索授权
              <select
                value={catalog}
                disabled={submitting || task?.running}
                onChange={(e) => {
                  grant(e.target.value as Catalog);
                  allow("");
                }}
              >
                {Object.entries(permissions).map(([k, v]) => (
                  <option value={k} key={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            {catalog === "list" && (
              <textarea
                aria-label="公开检索词"
                value={words}
                disabled={submitting}
                onChange={(e) => allow(e.target.value)}
                placeholder="完整关键词或 C 编号，逗号分隔，最多 10 条"
              />
            )}
            <p>
              {!valid
                ? "请填写 1 至 10 个公开器件词。"
                : catalog === "off"
                  ? nativeSupported || job
                    ? "本机检查无需模型。准备原生方案需授权查库。"
                    : "不查询器件库。使用 AI 时将另行确认模型授权。"
                  : (catalog === "auto"
                      ? "允许自主选择公开词、系列和编号。"
                      : "仅发送完整词及本轮命中的复核编号。") +
                    "查库使用独立后台会话。授权仅本轮有效。"}
            </p>
          </div>
        )}
        {canAnswer && (
          <button
            className="primary"
            disabled={!!livePreview || !canSearch || !text.trim() || submitting}
            onClick={() => run("answer")}
          >
            补充并继续
          </button>
        )}
        {!job && (
          <>
            {nativeSupported && (
              <>
                <button
                  className="primary"
                  disabled={!nativeReady}
                  onClick={() => submit("native")}
                >
                  {t && !fromReview
                    ? "接续需求，准备原生方案"
                    : "准备原生工程方案"}
                </button>
                {!!restriction && (
                  <p className="warn">
                    附加锁定项或附件暂不支持自动执行，请使用只读分析。
                  </p>
                )}
                {!restriction && (
                  <p className="scope-caption">限指示支路 · 写入前单独确认</p>
                )}
              </>
            )}
            <div className="submit-row">
              <button disabled={!ready} onClick={() => submit("local")}>
                本机基础检查
              </button>
              <button
                disabled={!ready || !valid}
                onClick={() => submit("model")}
              >
                {cfg
                  ? mode === modes[2]
                    ? "AI 审查"
                    : t?.model && !fromReview
                      ? "继续分析"
                      : "AI 只读规划"
                  : "配置模型"}
              </button>
            </div>
            {!hasBase && <p className="warn">请先选择工程。</p>}
            <details className="options">
              <summary>保护范围与资料 {restriction ? "· 已设置" : ""}</summary>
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
            </details>
            <details className="options">
              <summary>只读分析预算 · {limit} 次</summary>{" "}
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
            </details>{" "}
            {t?.allocation && (
              <details>
                <summary>用量与预留</summary>已计 {t.allocation.spent ?? "—"} /{" "}
                {t.allocation.user} · 末轮预留 {t.allocation.reserved} ·
                费用未知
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
                  {t.usage.map((u: any) => u.tokens ?? "未知").join(" / ") ||
                    "—"}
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
          </>
        )}
        {job && (
          <NativeActions
            job={job}
            run={run}
            pick={pickJob}
            pending={submitting || (!!livePreview && !job.running)}
            canSearch={canSearch}
          />
        )}
        <details>
          <summary>调整助手宽度</summary>
          <input
            aria-label="助手宽度"
            type="range"
            min="290"
            max="420"
            value={width}
            onChange={(e) => resize(+e.target.value)}
          />
        </details>
        <p>UNKNOWN 表示证据不足。零异常不构成生产许可。</p>
      </section>
    </main>
  );
}
function DeliveryCard({
  item,
  open,
}: {
  item: Item;
  open: (key: string) => void;
}) {
  const [image, show] = useState("");
  const [error, say] = useState("");
  useEffect(() => {
    let live = true;
    show("");
    say("");
    taskApi("image", { kind: "native", id: item.id, view: "pcb" })
      .then((a) => {
        if (live) show(a.src);
      })
      .catch((e) => {
        if (live) say(e.message);
      });
    return () => {
      live = false;
    };
  }, [item.id]);
  return (
    <button className="delivery-card" onClick={() => open(item.id)}>
      {image && <img alt="已交付 PCB 预览" src={image} />}
      <span>
        <small>
          已交付 · {item.source ? "改版" : "新建"} · {item.id.slice(0, 6)}
        </small>
        <b>{describe(item)}</b>
        {error ? (
          <span role="alert">{error}</span>
        ) : (
          <span>查看原理图、PCB 与验收记录 →</span>
        )}
      </span>
    </button>
  );
}
