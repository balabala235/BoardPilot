import { useState, useRef } from "react";
type Props = {
  doc: any;
  sch: boolean;
  project: any;
  request: Function;
  sid: string;
  token: string;
};
export function Preview({ doc, sch, project, request, sid, token }: Props) {
  const pages = Array.from(
    new Set<string>(doc.parts.map((p: any) => p.page).filter(Boolean)),
  );
  const [page, setPage] = useState(pages[0] || ""),
    [img, setImg] = useState<any>(),
    [busy, wait] = useState(false),
    [note, say] = useState(""),
    [scale, zoom] = useState(1);
  const frame = useRef<HTMLDivElement>(null);
  const drag = useRef<number[]>([]);
  async function read(view: string, part = "", net = "") {
    wait(true);
    say("正在调用嘉立创画布…");
    setImg(undefined);
    try {
      const r = await request("preview", {
        sid,
        token,
        doc: doc.id,
        revision: project.evidence.revision,
        page,
        view,
        part,
        net,
      });
      if (r.revision !== project.evidence.revision || r.doc !== doc.id)
        throw Error("文档已变化，请刷新");
      setImg(r);
      zoom(1);
      say(
        r.png
          ? "官方画布 · " +
              new Date(r.captured).toLocaleTimeString() +
              " · 编辑后请刷新，图片与快照均可能过期"
          : "已在绑定的 EDA 窗口激活，后台窗口不可见",
      );
    } catch (e) {
      say(String(e));
    } finally {
      wait(false);
    }
  }
  return (
    <div className="viewer" ref={frame}>
      <h3>
        {project.name} / {sch ? "原理图" : "PCB"} · {doc.name}
      </h3>
      <div className="tools">
        {sch && pages.length > 1 && (
          <select
            disabled={busy}
            value={page}
            onChange={(e) => {
              setPage(e.target.value);
              setImg(undefined);
            }}
          >
            {pages.map((p, i) => (
              <option key={p} value={p}>
                第 {i + 1} 页
              </option>
            ))}
          </select>
        )}
        <button disabled={busy} onClick={() => read(sch ? "fit" : "image")}>
          {img?.png ? "刷新预览" : "加载预览"}
        </button>
        {sch && (
          <button disabled={busy} onClick={() => read("image")}>
            含图框
          </button>
        )}
        <button disabled={busy} onClick={() => read("open")}>
          在 EDA 打开
        </button>
        {!sch && (
          <button disabled={busy} onClick={() => read("3d")}>
            EDA 三维
          </button>
        )}
        {img?.png && (
          <>
            <button onClick={() => zoom(Math.max(0.4, scale / 1.25))}>−</button>
            <button onClick={() => zoom(1)}>适应</button>
            <button onClick={() => zoom(Math.min(8, scale * 1.25))}>＋</button>
            <button
              onClick={() =>
                document.fullscreenElement
                  ? document.exitFullscreen()
                  : frame.current?.requestFullscreen()
              }
            >
              全屏
            </button>
          </>
        )}
      </div>
      <p>
        {note ||
          "预览仅在本机显示。加载将激活 EDA 文档并调整视口，不保存工程。"}
      </p>
      {img?.png && (
        <div
          className="pan"
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = [
              e.clientX + e.currentTarget.scrollLeft,
              e.clientY + e.currentTarget.scrollTop,
            ];
          }}
          onPointerMove={(e) => {
            if (e.currentTarget.hasPointerCapture(e.pointerId))
              e.currentTarget.scrollTo(
                drag.current[0] - e.clientX,
                drag.current[1] - e.clientY,
              );
          }}
        >
          <img
            draggable={false}
            alt="嘉立创 EDA 真实画布"
            src={img.png}
            style={{
              width: scale * 100 + "%",
              height: scale * 100 + "%",
              objectFit: "contain",
            }}
          />
        </div>
      )}
      <div className="tools">
        <select
          value=""
          disabled={busy}
          onChange={(e) => read("image", e.target.value)}
        >
          <option value="" disabled>
            定位器件…
          </option>
          {doc.parts
            .filter((p: any) => !sch || p.page === page)
            .map((p: any) => (
              <option key={p.id} value={p.id}>
                {p.ref} · {p.model || p.footprint}
              </option>
            ))}
        </select>
        {!sch && (
          <select
            value=""
            disabled={busy}
            onChange={(e) => read("image", "", e.target.value)}
          >
            <option value="" disabled>
              高亮网络…
            </option>
            {doc.nets.map((n: any) => (
              <option key={n.name}>{n.name}</option>
            ))}
          </select>
        )}
      </div>
    </div>
  );
}
