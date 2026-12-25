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
  const s = b.schematic,
    page = s.page[0];
  const ctx = {
    projectId: expected.uuid,
    schematicName: s.name,
    pageName: page.name,
  };
  if (a.action === "parts" || a.action === "wire") {
    await activate(page.uuid);
    const guard = async () => {
      await bind();
      await focus(page.uuid);
    };
    const out = {};
    if (a.action === "parts") {
      const refs = (await eda.sch_PrimitiveComponent.getAll("part"))
        .map((c) => c.getState_Designator())
        .sort();
      if (JSON.stringify(refs) !== JSON.stringify(a.old.sort()))
        throw Error("REF_SCOPE");
      for (const part of a.parts) {
        await guard();
        const added = await eda.sch_SourcePrimitiveComponent.add({
          ...ctx,
          ...part,
          mirror: false,
        });
        if (!added.ok) throw Error("PLACE " + added.error?.code);
        const primitiveId = added.value.primitiveId;
        const pins = await eda.sch_SourcePin.getGeometry({
          ...ctx,
          primitiveId,
        });
        if (!pins.ok || pins.value.length !== 2)
          throw Error("PIN_COUNT " + part.designator);
        out[part.designator] = { primitiveId, pins: pins.value };
      }
    } else {
      for (const wire of a.wires) {
        await guard();
        // An intermediate vertex on a straight run may be off-grid when
        // adjacent symbols have different origins. Preserve the endpoints.
        const line = wire.line.slice();
        for (let i = line.length - 4; i >= 2; i -= 2) {
          const straight = [0, 1].some((axis) => {
            const n = i + axis,
              t = i + 1 - axis;
            return (
              line[n - 2] === line[n] &&
              line[n] === line[n + 2] &&
              (line[t] - line[t - 2]) * (line[t + 2] - line[t]) >= 0
            );
          });
          if (straight) line.splice(i, 2);
        }
        const result = await eda.sch_SourcePrimitiveWire.add({
          ...ctx,
          ...wire,
          line,
        });
        if (!result.ok) throw Error("WIRE " + result.error?.code);
      }
    }
    if (
      !(await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 }))
        .ok
    )
      throw Error("SYNC");
    await guard();
    await eda.sch_Document.save();
    const persist = await eda.sch_SourceDocument.waitForPersistReady({
      projectId: expected.uuid,
      timeoutMs: 20000,
    });
    if (!persist.ok) throw Error("PERSIST " + persist.error?.code);
    const netlist = await (
      await eda.sch_ManufactureData.getNetlistFile("BoardPilot", "Protel2")
    ).text();
    return {
      ok: true,
      components: out,
      netlist,
      issues: await eda.sch_Drc.check(true, false, true),
    };
  }
  if (a.action === "createPcb" && !pcb) {
    await bind();
    const id = await eda.dmt_Pcb.createPcb(b.name);
    if (!id) throw Error("PCB_CREATE");
    return { ok: true, id };
  }
  if (!pcb) throw Error("NO_PCB");
  await activate(pcb);
  if (a.action === "sync") {
    await bind();
    if (!(await eda.pcb_Document.importChanges(s.uuid, true)))
      throw Error("PCB_SYNC");
    const components = await eda.pcb_PrimitiveComponent.getAll();
    await save(pcb);
    const net = JSON.parse(await eda.pcb_Net.getNetlist());
    if (net.projectId !== expected.uuid) throw Error("NET_ID");
    return {
      ok: true,
      refs: components.map((c) => c.getState_Designator()),
      links: Object.values(net.components).map((c) => ({
        ref: c.props.Designator,
        pins: c.pinInfoMap,
      })),
    };
  }
  if (a.action === "layout") {
    const components = await eda.pcb_PrimitiveComponent.getAll();
    const pins = {};
    for (const part of a.layout) {
      const cs = components.filter((c) => c.getState_Designator() === part.ref);
      if (cs.length !== 1) throw Error("PCB_REF");
      await focus(pcb);
      const id = cs[0].getState_PrimitiveId();
      await eda.pcb_PrimitiveComponent.modify(id, {
        x: part.x,
        y: part.y,
        rotation: part.rotation,
      });
      const pads = await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
      pins[part.ref] = pads.map((x) => ({
        n: x.getState_PadNumber(),
        x: x.getState_X(),
        y: x.getState_Y(),
        net: x.getState_Net(),
      }));
    }
    if (a.outline) {
      await focus(pcb);
      const poly = eda.pcb_MathPolygon.createPolygon(a.outline);
      if (!(await eda.pcb_PrimitivePolyline.create("", 11, poly, 10, false)))
        throw Error("OUTLINE");
    }
    await save(pcb);
    return { ok: true, pins };
  }
  if (a.action === "silk") {
    const ids = [];
    for (const item of a.items) ids.push(await silk(pcb, item));
    await save(pcb);
    return { ok: true, ids };
  }
  if (a.action === "route") {
    await bind();
    const started = await eda.pcb_Document.startAutoRouting({
      optimization: 2,
      existingPrimitiveMode: "keep",
      RoutingNets: a.nets,
    });
    if (!started?.jobId) throw Error("ROUTING");
    return { ok: true, jobId: started.jobId };
  }
  if (a.action === "routeStatus") {
    const job = await eda.pcb_Document.getAutoJobStatus(a.jobId);
    if (!job || job.jobId !== a.jobId) throw Error("JOB");
    return { ok: true, job };
  }
  if (a.action === "save") {
    await save(pcb);
    return { ok: true };
  }
  throw Error("UNSUPPORTED");
} catch (error) {
  return { ok: false, error: String(error).slice(0, 120) };
}
