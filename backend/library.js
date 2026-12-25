if (__CLI__.args.codes) {
  return Promise.all(
    __CLI__.args.codes.map(async (code) => {
      const d = await eda.lib_Device.getByLcscIds(code);
      if (!d) return null;
      const a = d.otherProperty || {};
      return {
        name: d.name,
        library: d.libraryUuid,
        model: a["Manufacturer Part"],
        code: a["Supplier Part"],
        footprint: a["Supplier Footprint"],
        hasModel: !!d.model3DUuid,
      };
    }),
  );
}
const groups = await eda.lib_Device.batchSearchDevices({
  uid: "lcsc",
  queries: __CLI__.args.queries.map((wd) => ({ wd, limit: 16 })),
});
return groups.map((g) =>
  g.devices.map((d) => {
    const a = d.attributes || {};
    return {
      model: a["Manufacturer Part"] || d.displayTitle,
      name: d.name,
      library: d.libraryUuid,
      brand: a.Manufacturer,
      code: a["Supplier Part"],
      symbol: d.symbol?.displayTitle,
      footprint: d.footprint?.displayTitle,
      description: (a.Description || d.description || "").slice(0, 240),
      datasheet: a.Datasheet,
    };
  }),
);
