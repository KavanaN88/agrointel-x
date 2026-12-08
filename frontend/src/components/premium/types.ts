export interface FcCurrent { time: string | null; temp_c: number | null; feels_c: number | null; humidity: number | null; rain_mm: number | null; wind_kmh: number | null; code: number | null }
export interface FcHour { time: string; temp_c: number | null; rain_prob: number | null; rain_mm: number | null; humidity: number | null; wind_kmh: number | null; code: number }
export interface FcDay { date: string; tmax_c: number | null; tmin_c: number | null; rain_mm: number | null; rain_prob: number | null; wind_kmh: number | null; et0_mm: number | null; code: number }
export interface FcInsight { code: "heat" | "heavy_rain" | "wind" | "dry_week" | "wet_week"; severity: "warn" | "info"; date?: string; value: number; rain_mm?: number; et0_mm?: number }
export interface WxAlert { id: string; severity: number; title: { en: string; kn: string }; message: { en: string; kn: string }; details: { code: string; source: string }; created_at: string; acknowledged_at: string | null }
export type Forecast =
  | { status: "ok"; source: string; fetched_at: string; timezone: string; location: { lat: number; lng: number }; current: FcCurrent; hourly: FcHour[]; daily: FcDay[];
      water_balance: { days: number; rain_mm: number; et0_mm: number; balance_mm: number } | null; insights: FcInsight[]; alerts: WxAlert[]; coverage: { official_warnings: boolean; nowcast: boolean; forecast_step: string }; farm: { id: string; name: string; crop_type: string } }
  | { status: "unavailable" | "not_configured"; detail: string; farm?: { id: string; name: string; crop_type: string } };

export interface SoilTest { id: string; farm_id: string; tested_on: string; source_type: "laboratory" | "sensor" | "field_observation"; lab_name: string | null;
  ph: number | null; organic_carbon_pct: number | null; nitrogen_kg_ha: number | null; phosphorus_kg_ha: number | null; potassium_kg_ha: number | null;
  sand_pct: number | null; silt_pct: number | null; clay_pct: number | null; moisture_pct: number | null; soil_temp_c: number | null; notes: string | null }
export interface SoilOverview {
  farm_entered: Record<string, number>; tests: SoilTest[];
  modelled: { status: string | null; values: Record<string, number>; note: string };
  satellite: { ndmi: { acquired_at: string; ndmi_mean: number; source: string }[]; note: string };
  weather_based: { rain14_mm: number; rain30_mm: number; longest_dry_days: number; days: number; has_data: boolean; note: string };
  sensor_measurements: { status: string; note: string };
}
export interface YieldRec { id: string; farm_id: string; farm_name: string; crop_type: string; season: string; harvest_date: string; area_ha: number; production_kg: number; yield_t_ha: number; notes: string | null }
export interface Baseline { status: "no_history" | "insufficient_history" | "ok"; n: number; mean_t_ha?: number; min_t_ha?: number; max_t_ha?: number; sd_t_ha?: number; label?: string; detail?: string }
export interface YieldBaseline { by_crop: Record<string, Baseline>; model: { status: string; detail: string } }
export interface Elevation { status: "ok" | "unavailable"; detail?: string; source?: string; resolution_m?: number; rows?: number; cols?: number; bbox?: [number, number, number, number]; grid?: number[][]; note?: string }
