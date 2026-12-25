import { useState, useEffect } from "react";
let session = "";
export async function api(path: string, v: any = {}) {
  const r = await fetch("/api/" + path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-BoardPilot": "local",
      "X-Session": session,
    },
    body: JSON.stringify(v),
  });
  if (!r.ok) throw Error("请求失败 " + r.status);
  const a = await r.json();
  if (a.error) throw Error(a.error);
  if (a.nonce) session = a.nonce;
  return a;
}
export function consent(p: any, data: string) {
  return confirm(
    "接收方 " +
      p.provider +
      " · " +
      p.base +
      "\n型号 " +
      p.model +
      "\n发送 " +
      data +
      "\n可能产生费用。确认授权此次操作？",
  );
}
export function Models({ close }: { close: () => void }) {
  const [all, set] = useState<any>({ items: [], bases: {} }),
    [form, edit] = useState<any>({}),
    [msg, say] = useState(""),
    [models, list] = useState<string[]>([]);
  function choose(p: any) {
    edit({ ...p, key: "" });
    list([]);
  }
  async function act(action: string, v: any = {}) {
    try {
      if (
        ["list", "test"].includes(action) &&
        (!all.active ||
          !consent(
            all.active,
            "仅模型列表请求或 JSON 探测，无工程或附件。" +
              (action === "test" && v.maxCalls === 2
                ? "若要求流式，最多 2 次请求"
                : "仅 1 次请求"),
          ))
      )
        return;
      say("处理中…");
      const data = await api("local/" + action, v);
      set(data);
      const a = data.items.find((x: any) => x.id === data.selected);
      choose(
        a || {
          name: "",
          provider: "OpenAI",
          base: data.bases.OpenAI,
          model: "",
          timeout: 300,
        },
      );
      list(data.models || []);
      say(
        a?.fallback
          ? "系统保护不可用，仅本次会话"
          : action === "init"
            ? ""
            : action === "test"
              ? "JSON 实测通过"
              : "已完成",
      );
    } catch (e) {
      if (action === "list" || action === "test") set(await api("local/init"));
      say(String(e));
    }
  }
  useEffect(() => {
    act("init");
  }, []);
  return (
    <div className="shade">
      <div className="dialog models">
        <button onClick={close}>关闭</button>
        <h2>模型管理中心</h2>
        {all.unavailable && (
          <div role="alert">
            模型配置损坏，已保留原文件。退出服务后请恢复数据目录中的
            models.json。
          </div>
        )}
        <p>
          当前 · {all.active?.name || "未启用"}　{msg}
        </p>
        {all.items.map((x: any) => (
          <div key={x.id} className="row">
            <b>
              {x.name} {x.hasKey ? "●" : ""}
            </b>
            <button onClick={() => choose(x)}>编辑</button>
            <button onClick={() => act("default", { id: x.id })}>
              设为默认
            </button>
            <button onClick={() => act("clear", { id: x.id })}>清密钥</button>
            <button
              onClick={() =>
                confirm("删除该配置？") && act("delete", { id: x.id })
              }
            >
              删除
            </button>
          </div>
        ))}
        <div className="row">
          <button
            onClick={() =>
              choose({
                name: "",
                provider: "OpenAI",
                base: all.bases.OpenAI,
                model: "",
                timeout: 300,
              })
            }
          >
            新增配置
          </button>
          <button onClick={() => act("default")}>切回环境变量</button>
        </div>
        <form
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault();
            act("save", form);
            edit({ ...form, key: "" });
          }}
        >
          <select
            value={form.provider || ""}
            onChange={(e) => {
              const provider = e.target.value;
              choose({
                ...form,
                provider,
                base: all.bases[provider],
                model: "",
                remember: false,
              });
            }}
          >
            {Object.keys(all.bases).map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
          <label>
            输出模式
            <select
              value={form.output || "auto"}
              onChange={(e) => edit({ ...form, output: e.target.value })}
            >
              <option value="auto">自动选择</option>
              <option value="stream">流式输出</option>
              <option value="plain">非流式输出</option>
            </select>
          </label>
          {Object.entries({
            name: "配置名称",
            base: "接口根地址",
            model: "模型名称",
            key: "API Key",
            timeout: "总时限（3–300 秒）",
          }).map(([k, v]) => (
            <label key={k}>
              {v}
              <input
                autoComplete="off"
                type={
                  k === "key" ? "password" : k === "timeout" ? "number" : "text"
                }
                list={k === "model" ? "models" : undefined}
                value={form[k] ?? ""}
                placeholder={k === "key" ? "留空沿用同地址凭据" : ""}
                onChange={(e) =>
                  edit({
                    ...form,
                    ...(k === "base" ? { key: "" } : {}),
                    [k]: e.target.value,
                  })
                }
              />
            </label>
          ))}
          <datalist id="models">
            {models.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </datalist>
          <label>
            <input
              type="checkbox"
              checked={!!form.remember}
              onChange={(e) => edit({ ...form, remember: e.target.checked })}
            />
            使用 Windows 保护记住密钥，默认仅会话
          </label>
          <button className="primary">保存并启用</button>
        </form>
        <div className="row">
          {["list", "test"].map((k, i) => (
            <button
              key={k}
              disabled={!all.selected || form.id !== all.selected}
              onClick={() =>
                act(k, {
                  active: all.active,
                  consent: true,
                  maxCalls:
                    k === "test" && (all.active?.output || "auto") === "auto"
                      ? 2
                      : 1,
                })
              }
            >
              {i ? "测试已保存模型" : "获取已保存接口的列表"}
            </button>
          ))}
        </div>
        <p>
          列表和测试使用已保存配置，请先保存更改。调用可能收费。费用不可用。
        </p>
        {all.items.map((x: any) => (
          <div key={x.id}>
            <h3>
              {x.name} · 请求 {x.stats.calls || 0} 次
            </h3>
            <div>
              模型列表 {x.stats.listing || "未验证"} · {x.stats.list_ms ?? "—"}{" "}
              ms
            </div>
            <div>
              基础推理 {x.stats.inference || "未验证"} · 流式{" "}
              {x.stats.streaming || "未验证"}
            </div>
            <div>
              工具调用 {x.stats.tools || "未验证"} · 结构化输出{" "}
              {x.stats.structured || "未验证"}
            </div>
            <div>
              首次响应（响应头） {x.stats.first ?? "—"} ms · 完整请求{" "}
              {x.stats.ms ?? "—"} ms · {x.stats.tokens ?? "—"} Token
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
