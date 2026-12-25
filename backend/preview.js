// 只激活文档、改变视口，不编辑工程。参数由后端对照快照生成。
const { project, doc, page, view, part, net, bounds } = __CLI__.args;
const ctl = eda.dmt_EditorControl;
const p = await eda.dmt_Project.getCurrentProjectInfo();
if (!p || p.uuid !== project) throw Error("STALE");
const sch = p.data.find((b) => b.schematic?.uuid === doc)?.schematic;
const target = sch
  ? sch.page.find((x) => x.uuid === page)?.uuid
  : p.data.find((b) => b.pcb?.uuid === doc)?.pcb.uuid;
if (!target) throw Error("DOCUMENT");
let tab = await ctl.openDocument(target);
if (
  !tab ||
  !(await ctl.activateDocument(tab)) ||
  !(await ctl.waitForDocumentReady(tab, 15000))
)
  throw Error("TAB");
const focus = await eda.dmt_SelectControl.getCurrentDocumentInfo();
if (focus?.uuid !== target || focus.parentProjectUuid !== project) throw Error("STALE");
if ((await eda.dmt_Project.getCurrentProjectInfo())?.uuid !== project)
  throw Error("STALE");
if (view === "3d" || view === "assembly") {
  tab = await ctl.openPcb3DPreview(tab);
  if (!tab || !(await ctl.waitForDocumentReady(tab, 25000))) throw Error("3D");
  if (view === "3d") return { project, doc, target, opened: true };
  await ctl.activateDocument(tab);
  await new Promise(resolve => setTimeout(resolve,3000));
} else if (part) {
  const selection = sch ? eda.sch_SelectControl : eda.pcb_SelectControl;
  if (!(await selection.doSelectPrimitives(part))) throw Error("SELECT");
  await ctl.zoomToSelectedPrimitives();
} else if (sch && bounds) await ctl.zoomToRegion(...bounds, tab);
else await ctl.zoomToAllPrimitives(tab);
if (net && !(await eda.pcb_Net.highlightNet(net))) throw Error("HIGHLIGHT");
if (view === "open") return { project, doc, target, opened: true };
const blob = await ctl.getCurrentRenderedAreaImage(tab);
if (!blob || blob.type !== "image/png" || blob.size > 12000000)
  throw Error("PNG");
const png = await new Promise((resolve, reject) => {
  const r = new FileReader();
  r.onload = () => resolve(r.result);
  r.onerror = reject;
  r.readAsDataURL(blob);
});
if ((await eda.dmt_Project.getCurrentProjectInfo())?.uuid !== project)
  throw Error("STALE");
return { project, doc, target, png };
