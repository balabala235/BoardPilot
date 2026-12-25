// 仅展开文档和读回。禁止保存、编辑、关闭工程。
const start=Date.now(); let schMs=0,pcbMs=0;
const p = await eda.dmt_Project.getCurrentProjectInfo();
if (!p?.uuid) return null;
const controlled = typeof __CLI__ !== "undefined" && __CLI__.args?.verify === true;
const checks = [];
if (controlled && __CLI__.args.project !== p.uuid) throw Error("STALE");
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
const pages = [],
  pcbs = [],
  errors = [];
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
for (const b of p.data) {
  const s = b.schematic;
  if (s) { const t=Date.now();
    const parts = [];
    try {
      if (!s.page?.length) throw Error("PAGE");
      for (const page of s.page) {
        await activate(page.uuid);
        const ready = await eda.sch_Document.waitForAllDocsConsistent({
          timeoutMs: 30000,
        });
        if (!ready.ok) throw Error(ready.timeout ? "SYNC" : "INACTIVE");
        for (const c of await eda.sch_PrimitiveComponent.getAll("part")) {
          const id = c.getState_PrimitiveId();
          const pins =
            await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id);
          parts.push({
            id,
            page: page.uuid,
            ref: c.getState_Designator(),
            x: c.getState_X(),
            y: c.getState_Y(),
            pins: pins.map((t) => ({
              number: t.getState_PinNumber(),
              name: t.getState_PinName(),
            })),
          });
        }
      }
      const f = await eda.sch_ManufactureData.getNetlistFile(
        "BoardPilot",
        "Protel2",
      );
      pages.push({ id: s.uuid, name: s.name, page_ids:s.page.map(x=>x.uuid), parts, netlist: await f.text() });
      if (controlled) checks.push({type:"sch",id:s.page[0].uuid,issues:await eda.sch_Drc.check(true,false,true)});
    } catch (e) {
      errors.push({
        scope: "SCH",
        id: s.uuid,
        reason: String(e).slice(0, 160),
      });
    }
  }
  schMs=Date.now()-start-pcbMs;
  if (b.pcb) { const t=Date.now();
    try {
      await activate(b.pcb.uuid);
      const parts = (await eda.pcb_PrimitiveComponent.getAll()).map((c) => ({
        ref: c.getState_Designator(),
        id: c.getState_PrimitiveId(),
        x: c.getState_X(),
        y: c.getState_Y(),
        layer: c.getState_Layer(),
        rotation: c.getState_Rotation(),
        footprint: c.getState_Footprint()?.name,
      }));
      const net = JSON.parse(await eda.pcb_Net.getNetlist());
      if (net.projectId !== p.uuid) throw Error("PCB_ID");
      if (controlled) {
        const passed = await eda.pcb_Drc.check(true,false,false);
        const issues = passed === true ? [] : await eda.pcb_Drc.check(true,false,true);
        const texts=(await eda.pcb_PrimitiveString.getAll()).map(t=>({
          id:t.getState_PrimitiveId(),text:t.getState_Text(),x:t.getState_X(),y:t.getState_Y(),layer:t.getState_Layer()
        }));
        checks.push({type:"pcb",id:b.pcb.uuid,passed,issues,texts,
          traces:(await eda.pcb_PrimitiveLine.getAll()).length,
          rules:[net.designRule,net.netClass,net.differentialPair]});
      }
      pcbs.push({
        id: b.pcb.uuid,
        name: b.pcb.name,
        parts,
        links: Object.values(net.components).map((c) => ({
          ref: c.props.Designator,
          pins: c.pinInfoMap,
        })),
      });
    } catch (e) {
      errors.push({
        scope: "PCB",
        id: b.pcb.uuid,
        reason: String(e).slice(0, 160),
      });
    }
  }
}
const end = await eda.dmt_Project.getCurrentProjectInfo();
const ids=end?.data?.flatMap(b=>[b.schematic?.uuid,...(b.schematic?.page||[]).map(g=>g.uuid),b.pcb?.uuid].filter(Boolean));
if(end?.uuid!==p.uuid||end.friendlyName!==identity.name||JSON.stringify(ids)!==JSON.stringify(identity.documents))throw Error("STALE");
// 工程树还可能含空板、拼板等非电气节点，只对承载原理图或 PCB 的板计数。
return { identity, board_count:p.data.filter(b=>b.schematic || b.pcb).length, pages, pcbs, errors, ...(controlled ? {checks} : {}), timings:{schMs,pcbMs:Date.now()-start-schMs} };
