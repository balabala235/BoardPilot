// 仅展开文档和读回。禁止保存、编辑、关闭工程。

const p = await eda.dmt_Project.getCurrentProjectInfo();
if (!p?.uuid) return null;
const identity = {
  uuid: p.uuid,
  name: p.friendlyName,
  documents: (p.data || []).flatMap((b) =>
    [
      b.schematic?.uuid,
      ...(b.schematic?.page || []).map((v) => v.uuid),
      b.pcb?.uuid,
    ].filter(Boolean),
  ),
};

async function activate(id) {
  if ((await eda.dmt_Project.getCurrentProjectInfo())?.uuid !== p.uuid)
    throw Error("STALE");
  const ctl = eda.dmt_EditorControl;
  const tab = await ctl.openDocument(id);
  if (
    !tab ||
    !(await ctl.activateDocument(tab)) ||
    !(await ctl.waitForDocumentReady(tab, 15000))
  )
    throw Error("DOCUMENT");
  const focus = await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if (focus?.uuid !== id || focus.parentProjectUuid !== p.uuid) throw Error("STALE");
}
const checks = [];
if (p.data.filter(b=>b.schematic || b.pcb).length !== 1 || p.data.some(b=>b.schematic && b.schematic.page?.length !== 1))
  throw Error("UNSUPPORTED_SCOPE");
for (const board of p.data) {
  const page = board.schematic?.page?.[0];
  if (page) {
    await activate(page.uuid);
    const ready = await eda.sch_Document.waitForAllDocsConsistent({timeoutMs:30000});
    if (!ready.ok) return {identity, error:ready.timeout ? "SYNC" : "INACTIVE"};
    const issues = await eda.sch_Drc.check(true, false, true);
    checks.push({type:"sch", id:page.uuid, issues});
  }
  if (board.pcb) {
    await activate(board.pcb.uuid);
    const passed = await eda.pcb_Drc.check(true,false,false);
    checks.push({type:"pcb", id:board.pcb.uuid, passed});
  }
}
const end = await eda.dmt_Project.getCurrentProjectInfo();
const ids = end?.data?.flatMap(b=>[b.schematic?.uuid,...(b.schematic?.page||[]).map(g=>g.uuid),b.pcb?.uuid].filter(Boolean));
if (end?.uuid !== p.uuid || JSON.stringify(ids)!==JSON.stringify(identity.documents)) throw Error("STALE");
return {identity, checks};
