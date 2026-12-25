import { useEffect, useRef, useState } from "react";
import { api, consent } from "./Models";
import type { Job } from "./Workshop";
import { describeRules } from "./requirements";

export type Kind = "analysis" | "native";
export type Ref = { kind: Kind; id: string };
export type Item = Ref & {
  time: string;
  mode: string;
  status: string;
  request: string;
  source: string;
  running?: boolean;
  parent?: string;
  parent_run?: string;
  catalog?: Catalog;
  public_keywords?: string[];
};
export type Catalog = "auto" | "list" | "off";
export const permissions = {
  off: "不允许联网检索",
  auto: "允许本次任务自主检索",
  list: "仅允许指定关键词检索",
};
export const taskApi = (verb: string, body: Record<string, unknown>) =>
  api("tasks/" + verb, body);
type Profile = { model: string; profile_id?: string; epoch: number };
type History = { enabled: boolean; warning?: string; items: Item[] };

export function useTasks(configuring: boolean, settings: () => void) {
  const [history, recent] = useState<History>({ enabled: false, items: [] });
  const [cfg, model] = useState<Profile>();
  const [task, set] = useState<any>();
  const [msg, say] = useState("");
  const [pending, wait] = useState(false);
  const [catalog, grant] = useState<Catalog>("off");
  const [words, allow] = useState("");
  const generation = useRef(0);
  const historySeq = useRef(0);
  const public_keywords =
    catalog === "list"
      ? [
          ...new Set(
            words
              .split(/[,，\n]/)
              .map((x) => x.trim())
              .filter(Boolean),
          ),
        ]
      : [];
  const valid =
    catalog !== "list" ||
    (public_keywords.length > 0 && public_keywords.length <= 10);
  const canSearch = catalog !== "off" && valid;
  const job: Job | undefined = task?.kind === "native" ? task : undefined;
  const t = task?.kind === "analysis" ? task : undefined;
  function revoke() {
    grant("off");
    allow("");
  }
  function reset() {
    generation.current++;
    wait(false);
    set(undefined);
    revoke();
    say("");
  }
  async function refresh() {
    const seq = ++historySeq.current;
    try {
      const data: History = await taskApi("history", { kind: "all" });
      if (seq === historySeq.current) recent(data);
    } catch (e) {
      if (seq === historySeq.current) say(String(e));
    }
  }
  useEffect(() => {
    if (configuring) {
      revoke();
      return;
    }
    let live = true;
    api("local/init")
      .then((x) => {
        if (live) {
          model(x.active);
          refresh();
        }
      })
      .catch((e) => {
        if (live) say(String(e));
      });
    return () => {
      live = false;
    };
  }, [configuring]);
  useEffect(() => {
    if (
      !history.items.some(
        (x) => x.running && (x.id !== task?.id || x.kind !== task?.kind),
      )
    )
      return;
    const interval = window.setInterval(refresh, 5000);
    return () => clearInterval(interval);
  }, [history, task?.id, task?.kind]);
  useEffect(() => {
    if (!task?.running) return;
    let live = true;
    const current = generation.current;
    const timer = window.setTimeout(
      async () => {
        try {
          const data = await taskApi("get", { id: task.id, kind: task.kind });
          if (!live || current !== generation.current) return;
          set(data);
          if (!data.running) refresh();
        } catch (e) {
          if (live) say(String(e) + "。可从最近任务重新载入。");
        }
      },
      job ? 1200 : 500,
    );
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [task]);
  async function pick(ref: Ref) {
    reset();
    const current = generation.current;
    wait(true);
    try {
      const item = await taskApi("get", { kind: ref.kind, id: ref.id });
      if (current !== generation.current) return;
      set(item);
      return item;
    } catch (e) {
      if (current === generation.current) say(String(e));
    } finally {
      if (current === generation.current) wait(false);
    }
  }
  async function act(
    verb: string,
    kind: Kind,
    data: Record<string, unknown> = {},
    disclosure = "",
  ) {
    if (pending) return;
    const current = generation.current;
    wait(true);
    say("");
    try {
      const body: Record<string, unknown> = { kind, ...data };
      const search =
        permissions[catalog] +
        (catalog === "list"
          ? "。完整关键词 " +
            public_keywords.join("、") +
            "，仅复核获准或当轮命中的商品编号"
          : catalog === "auto"
            ? "。可自主选择公开型号、系列和商品编号"
            : "");
      if (disclosure || verb === "retry") {
        if (!valid || (kind === "native" && !canSearch))
          throw Error("请检查公开器件检索授权及关键词");
        Object.assign(body, { catalog, public_keywords });
        if (disclosure) {
          const { active } = await api("local/init");
          if (current !== generation.current) return;
          model(active);
          if (!active) {
            settings();
            return;
          }
          if (
            !consent(
              active,
              disclosure +
                "\n" +
                search +
                "。" +
                (canSearch
                  ? "关键词将发送至官方库，检索结果可返回模型。"
                  : "") +
                "请勿包含密钥或隐私。",
            )
          )
            return;
          Object.assign(body, { active, consent: true });
        } else {
          if (
            !confirm(
              search +
                "。将联网复核原提案器件，在新副本准备方案，不调用模型。写入须另行授权。",
            )
          )
            return;
          body.confirm = true;
        }
      } else if (verb === "approve") {
        if (!job?.plan || !job.digest || job.status !== "待授权")
          throw Error("方案已失效，请重新核对执行范围");
        const scope = job.source
          ? "基于交付记录 " +
            job.source.slice(0, 6) +
            " 的副本新增指示支路。保留原有铜线几何，未锁定供电线仅允许在接入点分段。"
          : "在全新隔离工程中创建一条指示支路。";
        if (
          !confirm(
            scope +
              "\n" +
              job.plan.width +
              " × " +
              job.plan.height +
              " mm · " +
              job.plan.v +
              " V · 正极 J1." +
              job.plan.positive +
              " · " +
              job.plan.led +
              " / " +
              job.plan.resistor +
              "\n已识别的要求  " +
              (describeRules(job.requirements).join(" · ") ||
                "请逐项核对需求原文") +
              "\n未列出的条件无法自动保证，请先核对原文、极性和尺寸。" +
              "\n仅授权本次方案写入一次，保存并重开核验。确认执行？",
          )
        )
          return;
        body.digest = job.digest;
      } else if (verb === "delete" && !confirm("删除此条本机分析记录？"))
        return;
      const result = await taskApi(verb, body);
      if (current !== generation.current) return;
      if (verb === "open") {
        say(
          (result.reused
            ? "工作副本已在专业版打开。"
            : "已打开独立工作副本。") +
            "手动保存不会更改交付原件。查看最新内容请刷新并连接该窗口。" +
            result.path,
        );
        return;
      }
      if (verb === "delete") {
        reset();
        refresh();
        return true;
      }
      revoke();
      const item =
        kind === "native"
          ? result
          : await taskApi("get", { id: result.id || data.id, kind });
      if (current !== generation.current) return;
      set(item);
      refresh();
      return true;
    } catch (e) {
      if (current === generation.current) say(String(e));
    } finally {
      if (current === generation.current) wait(false);
    }
  }
  return {
    job,
    t,
    task,
    cfg,
    msg,
    say,
    history,
    reset,
    refresh,
    pending,
    pick,
    act,
    generation,
    catalog,
    grant,
    words,
    allow,
    valid,
    canSearch,
  };
}
