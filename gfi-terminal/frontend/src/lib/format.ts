export const colors = {
  up: "#ff6471",
  down: "#24d097",
  flat: "#8996ab",
  accent: "#51c9fc",
  ma5: "#ffc662",
  ma10: "#ac91ff",
  ma20: "#55d7ff",
  ma60: "#ff91c9",
  ma120: "#62e0b2",
  ma250: "#edf3ff",
};
export type Value = number | null | undefined;
export const num = (n: Value, digits = 2) =>
  n == null || !Number.isFinite(n)
    ? "—"
    : n.toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const sign = (n: Value) => (n == null ? "muted" : n > 0 ? "up" : n < 0 ? "down" : "flat");
export const signed = (n: Value, suffix = "") =>
  n == null ? "—" : (n > 0 ? "+" : "") + num(n) + suffix;
export const pct = (n: Value) => (n == null ? "—" : num(n * 100) + "%");
export const yi = (n: Value) => (n == null ? null : n / 1e8);
export const clock = (stamp?: string | number | null, withDate = true) => {
  if (!stamp) return "—";
  const value = new Date(stamp);
  if (!Number.isFinite(+value)) return "—";
  const local = value.toLocaleString("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
  return local.slice(withDate ? 5 : 11);
};
