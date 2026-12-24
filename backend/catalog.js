// 从公开系统库返回有限字段。与当前编辑器的工程数据无关。
const groups = await eda.lib_Device.batchSearchDevices({
  uid: "lcsc",
  queries: [{ wd: __CLI__.args.keyword, limit: 20 }],
});
return groups[0].devices.map((d) => {
  const a = d.attributes || {};
  return {
    model: a["Manufacturer Part"] || d.displayTitle,
    brand: a.Manufacturer || null,
    code: a["Supplier Part"] || null,
    symbol: d.symbol?.displayTitle,
    footprint: d.footprint?.displayTitle,
    datasheet: a.Datasheet || null,
    description: (a.Description || d.description || "").slice(0, 380),
  };
});
