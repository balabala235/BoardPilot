const p = await eda.dmt_Project.getCurrentProjectInfo();
if (!p?.uuid) return null;
return {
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
