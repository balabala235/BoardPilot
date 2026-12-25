// Fixed operations only. Never evaluate text or library metadata as code.
const a = __CLI__.args,
  expected = a.identity,
  ctl = eda.dmt_EditorControl;
async function bind() {
  const p = await eda.dmt_Project.getCurrentProjectInfo();
  const ids = p?.data?.flatMap((b) =>
    [
      b.schematic?.uuid,
      ...(b.schematic?.page || []).map((v) => v.uuid),
      b.pcb?.uuid,
    ].filter(Boolean),
  );
  const boards = p?.data?.filter((b) => b.schematic || b.pcb);
  if (
    p?.uuid !== expected.uuid ||
    p.friendlyName !== expected.name ||
    JSON.stringify(ids) !== JSON.stringify(expected.documents) ||
    boards.length !== 1 ||
    boards[0].schematic?.page?.length !== 1
  )
    throw Error("STALE");
  return boards[0];
}
async function focus(id) {
  const target = await eda.dmt_SelectControl.getCurrentDocumentInfo();
  if (target?.uuid !== id || target?.parentProjectUuid !== expected.uuid)
    throw Error("STALE");
}
async function activate(id) {
  const tab = await ctl.openDocument(id);
  if (
    !tab ||
    !(await ctl.activateDocument(tab)) ||
    !(await ctl.waitForDocumentReady(tab, 15000))
  )
    throw Error("DOCUMENT");
  await focus(id);
}
async function silk(pcb, m) {
  await focus(pcb);
  const item = await eda.pcb_PrimitiveString.create(
    3,
    m.x,
    m.y,
    m.text,
    "default",
    m.size,
    6,
    3,
    0,
    false,
    0,
    false,
    false,
  );
  if (!item?.getState_PrimitiveId()) throw Error("STRING");
  return item.getState_PrimitiveId();
}
async function save(pcb) {
  await bind();
  await focus(pcb);
  if (!(await eda.pcb_Document.save())) throw Error("SAVE");
}
try {
  const b = await bind(),
    pcb = b.pcb?.uuid;
  if (a.action === "mark" && pcb) {
    await activate(pcb);
    const id = await silk(pcb, a.mark);
    await save(pcb);
    return { ok: true, id };
  }
  throw Error("UNSUPPORTED");
} catch (error) {
  return { ok: false, error: String(error).slice(0, 120) };
}
