import { toGeoJSON, validateBoundary, type Pt } from "./geometry.js";

export const SOIL_FIELDS = ["soil_ph", "organic_carbon_pct", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha", "sand_pct", "silt_pct", "clay_pct", "soil_moisture_pct"] as const;
export interface FarmForm { name: string; crop_type: string; planting_date: string; expected_harvest_date: string; irrigation_type: string; healthy_threshold: number; moderate_threshold: number }

/** Builds the request body for POST/PUT /farms. Throws a message key when the boundary or dates are not valid. */
export function buildFarmBody(f: FarmForm, pts: Pt[], soil: Record<string, string>): Record<string, unknown> {
  const v = validateBoundary(pts);
  if (!v.ok) throw new Error(`boundary.${v.status}`);
  const iso = /^\d{4}-\d{2}-\d{2}$/;
  if (!iso.test(f.planting_date) || (f.expected_harvest_date && !iso.test(f.expected_harvest_date))) throw new Error("farm.bad_date");
  if (f.expected_harvest_date && f.expected_harvest_date <= f.planting_date) throw new Error("farm.harvest_after");
  return { ...f, expected_harvest_date: f.expected_harvest_date || null, boundary: toGeoJSON(pts),
           ...Object.fromEntries(SOIL_FIELDS.map((k) => [k, soil[k] !== undefined && soil[k] !== "" && Number.isFinite(Number(soil[k])) ? Number(soil[k]) : null])) };
}
