export type Requirements = {
  v: number | null;
  ma: number | null;
  supply_pct: number | null;
  current_pct: number | null;
  positive: string | null;
  color: string | null;
  dimensions: [string, string, number][];
  exclude_v: number[];
  exclude_ma: number[];
  exclude_color: string[];
};
export function describeRules(q?: Requirements) {
  if (!q) return [];
  return [
    q.v != null &&
      "供电 " +
        q.v +
        " V" +
        (q.supply_pct != null ? " ±" + q.supply_pct + "%" : ""),
    q.ma != null &&
      "目标 " +
        q.ma +
        " mA" +
        (q.current_pct != null ? " ±" + q.current_pct + "%" : ""),
    q.color && q.color + "色 LED",
    q.positive && "J1." + q.positive + " 正极",
    ...q.dimensions.map(([axis, op, n]) => "板" + axis + op + n + " mm"),
    ...q.exclude_v.map((n) => "禁用 " + n + " V"),
    ...q.exclude_ma.map((n) => "排除目标 " + n + " mA"),
    ...q.exclude_color.map((color) => "禁用" + color + "色"),
  ].filter((x): x is string => !!x);
}
