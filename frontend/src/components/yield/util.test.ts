import test from "node:test";
import assert from "node:assert/strict";
import { csvCell, fmtArea, fmtQty, seasonType, seasonYear, suggestSeason, toCsv, toKg } from "./util.js";

test("unit conversion", () => {
  assert.equal(toKg(25, "quintal"), 2500); assert.equal(toKg(1.5, "tonne"), 1500); assert.equal(toKg(40, "kg"), 40);
  for (const bad of [0, -1, NaN, Infinity]) assert.equal(toKg(bad, "kg"), null);
});
test("area is short, never a long float", () => {
  assert.deepEqual(fmtArea(0.6144931949545804), { ha: "0.61", acre: "1.52" });
  assert.equal(fmtArea(24.06749179019928).ha, "24.1");
});
test("quantity formatting", () => {
  assert.deepEqual(fmtQty(2500), { n: "2.5", unit: "tonne", sub: "25" });
  assert.equal(fmtQty(850).n, "850"); assert.equal(fmtQty(850).unit, "kg");
});
test("season helpers", () => {
  assert.equal(seasonType("Kharif 2025"), "kharif"); assert.equal(seasonType("summer"), "other"); assert.equal(seasonYear("Rabi 2024"), 2024); assert.equal(seasonYear("Rabi"), null);
  assert.equal(suggestSeason("2025-07-01"), "kharif"); assert.equal(suggestSeason("2025-11-20"), "rabi"); assert.equal(suggestSeason("2026-01-05"), "rabi"); assert.equal(suggestSeason("2026-03-01"), "zaid");
});
test("csv escapes quotes and blocks formulas", () => {
  assert.equal(csvCell('a,"b"'), '"a,""b"""'); assert.equal(csvCell("=SUM(A1)"), "'=SUM(A1)");
  const csv = toCsv([{ farm_name: "F", crop_type: "rice", season: "Kharif 2025", harvest_date: "2025-11-20", area_ha: 0.61, production_kg: 2500, yield_kg_ha: 4098.4, yield_kg_acre: 1658.6, entered_quantity: 25, entered_unit: "quintal", notes: "=x" }]);
  assert.match(csv, /^farm,crop,season/); assert.match(csv, /F,rice,Kharif 2025,2025-11-20,25,quintal,2500,0.61,4098.4,1658.6,'=x\r\n$/);
});
