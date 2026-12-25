export function AnalysisReport({
  t,
  cancel,
  remove,
}: {
  t: any;
  cancel: () => void;
  remove: () => void;
}) {
  const source = t.source;
  const origin = source
    ? "交付时的保存重开快照"
    : t.project_id
      ? "绑定的 EDA 窗口"
      : "未绑定工程";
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
        origin,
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
        "证据来源 " + origin,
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
    <>
      <h3>{t.status}</h3>
      {!!checks.length && t.project_id && (
        <div className="review-summary" role="status">
          <b>
            {warnings != null && "原理图警告及错误 " + warnings + " 项 · "}
            PCB DRC {t.audit["官方 DRC"] || "UNKNOWN"}
          </b>
          {!!failed.length && <div>未通过 · {failed.join("、")}</div>}
          {!!unknown.length && <div>待核实 · {unknown.join("、")}</div>}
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
              {source ? "交付检查记录 · 本次复核" : "官方检查"}{" "}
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
          {Math.floor(t.waiting.elapsed_ms / 1000)} 秒 / {t.model.timeout} 秒
          {t.waiting.last_data_ms != null &&
            " · 距上次数据 " +
              Math.max(
                0,
                Math.floor(
                  (t.waiting.elapsed_ms - t.waiting.last_data_ms) / 1000,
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
              {Array.from(new Set(t.steps.flatMap((x: any) => x[k]))).join(
                "、",
              ) || "未提取"}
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
        <button onClick={cancel}>取消任务</button>
      ) : (
        <div className="row">
          <button onClick={() => download(false)}>导出 JSON</button>
          <button onClick={() => download(true)}>导出 Markdown</button>
          <button onClick={remove}>删除任务</button>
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
        <pre>{JSON.stringify([t.evidence, t.rounds, t.steps], null, 2)}</pre>
      </details>
    </>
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
