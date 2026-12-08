/** Pure helpers for Harvest & Yield Intelligence (no React, so they can be unit-tested). */
export type Unit = "kg" | "quintal" | "tonne";
export const UNIT_KG: Record<Unit, number> = { kg: 1, quintal: 100, tonne: 1000 };
export const ACRE_PER_HA = 2.47105381;
export type SeasonType = "kharif" | "rabi" | "zaid" | "other";
export const SEASONS: SeasonType[] = ["kharif", "rabi", "zaid"];

/** Converts to kg, or null when the entry is not a positive finite number. */
export function toKg(q: number, unit: Unit): number | null {
  return Number.isFinite(q) && q > 0 && unit in UNIT_KG ? Math.round(q * UNIT_KG[unit] * 1e6) / 1e6 : null;
}
export const perAcre = (kgHa: number) => kgHa / ACRE_PER_HA;
export const kgHaFor = (kg: number, ha: number) => (ha > 0 ? kg / ha : null);

const IN = "en-IN";
export const fmtN = (n: number, dp = 0) => n.toLocaleString(IN, { minimumFractionDigits: 0, maximumFractionDigits: dp });

/** Short, readable area: never a long float. */
export function fmtArea(ha: number): { ha: string; acre: string } {
  const dp = ha < 10 ? 2 : 1;
  return { ha: fmtN(ha, dp), acre: fmtN(ha * ACRE_PER_HA, dp) };
}
/** kg -> a readable main value plus a quintal hint (1 quintal = 100 kg). */
export function fmtQty(kg: number): { n: string; unit: "kg" | "tonne"; sub: string } {
  const q = fmtN(kg / 100, 1);
  return kg >= 1000 ? { n: fmtN(kg / 1000, 2), unit: "tonne", sub: q } : { n: fmtN(kg, kg < 100 ? 1 : 0), unit: "kg", sub: q };
}

export function seasonType(s: string | null | undefined): SeasonType {
  const x = (s ?? "").trim().toLowerCase();
  return (SEASONS.find((k) => x.startsWith(k)) ?? "other") as SeasonType;
}
/** Suggestion from the usual SOWING months in India: Jun-Sep Kharif, Oct-Jan Rabi, Feb-May Zaid. A suggestion only; the farmer can change it. */
export function suggestSeason(dateIso: string | null | undefined): SeasonType {
  const m = dateIso ? Number(dateIso.slice(5, 7)) : NaN;
  if (!(m >= 1 && m <= 12)) return "kharif";
  return m >= 6 && m <= 9 ? "kharif" : m >= 10 || m <= 1 ? "rabi" : "zaid";
}
export const seasonName = (t: SeasonType) => (t === "other" ? "Other" : t[0].toUpperCase() + t.slice(1));
export function seasonYear(s: string | null | undefined): number | null {
  const m = /(19|20)\d{2}/.exec(s ?? ""); return m ? Number(m[0]) : null;
}

/** Spreadsheet formula-injection guard + RFC4180 quoting. */
export function csvCell(v: unknown): string {
  let s = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}
export interface HarvestRow { farm_name: string; crop_type: string; season: string; harvest_date: string; area_ha: number; production_kg: number; yield_kg_ha: number; yield_kg_acre: number; entered_quantity: number | null; entered_unit: string | null; notes: string | null }
export function toCsv(rows: HarvestRow[]): string {
  const head = ["farm", "crop", "season", "harvest_date", "quantity_entered", "unit_entered", "production_kg", "area_ha", "yield_kg_per_ha", "yield_kg_per_acre", "notes"];
  const body = rows.map((r) => [r.farm_name, r.crop_type, r.season, r.harvest_date, r.entered_quantity ?? r.production_kg, r.entered_unit ?? "kg", r.production_kg, r.area_ha, r.yield_kg_ha, r.yield_kg_acre, r.notes ?? ""].map(csvCell).join(","));
  return [head.join(","), ...body].join("\r\n") + "\r\n";
}
