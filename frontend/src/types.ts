export type Lang = "en" | "kn";
export interface User { id: string; full_name: string; email: string; mobile: string; address: string | null; preferred_language: Lang; role: string }
export interface Bilingual { en: string; kn: string }
export interface Capabilities { live_satellite: boolean; synthetic_demo: boolean; scenarios: string[]; email: boolean; sms: boolean; push: boolean }
export interface FarmSummary {
  id: string; name: string; crop_type: string; planting_date: string; area_ha: number; irrigation_type: string;
  monitoring_status: "draft" | "active" | "paused"; last_monitored_at: string | null; boundary: GeoJSON.Polygon;
  health_status: "healthy" | "moderate" | "stress" | null; anomaly_state: string | null; severity: number | null;
  current_ndvi: number | null; stress_probability: number | null; evidence_confidence: number | null;
  last_observation_at: string | null; observation_count: number; soil_moisture_pct?: number | null;
}
export interface AlertItem {
  id: string; farm_id: string; farm_name: string; alert_type: string; severity: number; anomaly_state: string | null;
  title: Bilingual; message: Bilingual; is_read: boolean; created_at: string; resolved_at?: string | null; details?: { action?: Bilingual; top_factor?: string };
  deliveries?: { channel: string; status: string; detail: string }[];
}
export interface TrendSeries { farm_id: string; name: string; points: { t: string; ndvi: number; expected: number | null; source: string }[] }
export interface LatestObs { id: string; farm_id: string; farm_name: string; source: string; acquired_at: string; cloud_cover_farm: number | null; quality_score: number | null; usable: boolean; unusable_reason: string | null; ndvi_mean: number | null }
export interface AnomalyEvent { id: string; from_state: string | null; to_state: string; severity: number; stress_probability: number | null; evidence_confidence: number | null; alert_kind: string | null; detail: { ndvi?: number; change_pct?: number | null; top_factor?: string }; created_at: string; acquired_at: string | null; source: string | null }
export interface Dashboard {
  farms: FarmSummary[]; recent_alerts: AlertItem[]; unread_alerts: number;
  totals: { farms: number; area_ha: number; stressed: number; healthy: number; active: number }; capabilities: Capabilities;
  trend: TrendSeries[]; latest_observation: LatestObs | null;
}
export interface Observation {
  id: string; source: "sentinel-2" | "synthetic"; scene_id: string; acquired_at: string; cloud_cover_scene: number | null;
  cloud_cover_farm: number | null; quality_score: number | null; usable: boolean; unusable_reason: string | null;
  ndvi_mean: number | null; ndre_mean: number | null; ndmi_mean: number | null; evi_mean: number | null;
  pct_healthy: number | null; pct_moderate: number | null; pct_stress: number | null; area_stress_ha: number | null;
  expected_ndvi: number | null; ndvi_bounds: [[number, number], [number, number]] | null; has_image: boolean;
  health_status: string | null; anomaly_state: string | null; severity: number | null; stress_probability: number | null;
  evidence_confidence: number | null; change_pct: number | null; factors: Record<string, number> | null;
}
export interface FarmDetail extends Omit<FarmSummary, "boundary"> {
  boundary: GeoJSON.Polygon; expected_harvest_date: string | null; soil_ph: number | null; organic_carbon_pct: number | null;
  nitrogen_kg_ha: number | null; phosphorus_kg_ha: number | null; potassium_kg_ha: number | null; sand_pct: number | null;
  silt_pct: number | null; clay_pct: number | null; soil_moisture_pct: number | null; healthy_threshold: number; moderate_threshold: number;
  days_after_planting: number; growth_stage: string; mode: "early" | "satellite";
  latest: (Observation & { current_ndvi: number; confidence_level?: string; pre_planting?: boolean }) | null;
  latest_valid: (Observation & { current_ndvi: number; confidence_level?: string }) | null;
  anomaly: { state: string; severity: number; streak: number; since: string; alert_sent: boolean } | null;
}
export interface AgentRun { id: string; decision: string; created_at: string; steps: { tool: string; result: Record<string, unknown>; note: string; at: string }[] }
export interface MonitorResult {
  decision: string; mode: string; observation_id: string | null; alert_id: string | null;
  result: { health_status: string; anomaly_state: string; severity: number; stress_probability: number; evidence_confidence: number; confidence_level: string; alert_kind: string | null } | null;
}
export interface Prefs { inapp: boolean; email: boolean; sms: boolean; push: boolean; min_severity: number; quiet_start: string | null; quiet_end: string | null }
export interface Session { id: string; user_agent: string | null; ip_address: string | null; created_at: string; last_used_at: string; current: boolean }
export const CROPS = ["rice", "ragi", "maize", "sugarcane", "cotton", "tur", "groundnut"] as const;
export const IRRIGATION = ["canal", "borewell", "drip", "sprinkler", "tank", "rainfed"] as const;

export interface Hypothesis { key: string; title: Bilingual; share_pct: number; supporting: Bilingual[]; contradicting: Bilingual[]; missing: Bilingual[]; uncertainty: "moderate" | "high"; verify: Bilingual }
export interface Investigation {
  id: string; farm_id: string; observation_id: string; assessment_status: "ASSESSED" | "INSUFFICIENT_EVIDENCE"; anomaly_state: string | null;
  severity: number | null; stress_likelihood: number | null; evidence_confidence: number | null; limiting_factors: Bilingual[];
  hypotheses: Hypothesis[]; context: { caution?: Bilingual; note?: Bilingual }; acquired_at: string; source: string; created_at: string;
}
export interface Recommendation { id: string; priority: number; kind: string; action: Bilingual; needs_confirmation: boolean }
export interface AgentLast { agent: string; last: { event: string; status: "ok" | "warning" | "error" | "skipped" | "not_configured"; detail: Record<string, unknown>; created_at: string } | null }
export interface SoilCtx { status: string; values: Record<string, number>; origin: Record<string, string>; sufficiency: "sufficient" | "partial" | "insufficient"; missing: { field: string; label: Bilingual }[]; disclosure: Bilingual | null; soilgrids_status?: string }
export interface WeatherCtx { status: string; sources?: string[]; coverage?: { from: string; to: string; days: number }; retrieved_at?: string; rain14?: number; rain30?: number; tmax7?: number; heat_days14?: number; synthetic?: boolean; forecast_available?: boolean; series: { obs_date: string; rain_mm: number | null; tmax_c: number | null; source: string }[] }
export interface Insights {
  investigation: Investigation | null; recommendations: Recommendation[]; latest_observation_id: string | null; agents: AgentLast[];
  job: { status: string; error: string | null; created_at: string; attempts: number } | null; weather: WeatherCtx; soil: SoilCtx;
}
export interface Job { id: string; status: "queued" | "running" | "succeeded" | "failed" | "dead"; attempts: number; max_attempts: number; error: string | null; run_after: string; result: Record<string, string | null> | null }
export interface MonStatus { monitoring_status: string; current_job: Job | null; last_successful_run: { finished_at: string; trigger: string } | null; next_scheduled_run: string | null; scheduler: { enabled: boolean; interval_minutes: number; live_configured: boolean; note: string | null }; worker_enabled: boolean }
export interface RunRow { id: string; farm_id: string; farm_name: string; trigger: string; status: string; decision: string | null; error: string | null; created_at: string; finished_at: string | null }
export interface RunEvent { agent: string; event: string; status: string; detail: Record<string, unknown>; duration_ms: number | null; created_at: string }
export interface Scenario { preset: string; quantitative: boolean; calibrated: boolean; qualitative: Bilingual; assumptions: Record<string, unknown>; baseline: Record<string, number | string> | null; scenario: Record<string, number | string> | null; missing: Bilingual[] }

export type AgentState = "IDLE" | "QUEUED" | "RUNNING" | "COMPLETED" | "FAILED" | "DISABLED";
export interface IntelOverview {
  monitoring: { state: "running" | "queued" | "active" | "no_active_farms"; scheduler_enabled: boolean; worker_enabled: boolean; live_configured: boolean; next_scheduled_run: string | null; note: string | null };
  farms_total: number; farms_monitored: number; jobs: { queued: number; running: number; failed_recent: number };
  latest_analysis: { farm_id: string; farm_name: string; acquired_at: string; source: string; anomaly_state: string | null; severity: number | null } | null;
  active_anomalies: number; awaiting_evidence: number; latest_successful_run: { id: string; finished_at: string; farm_name: string } | null;
}
export interface AgentCard { agent: string; state: AgentState; last_run_at: string | null; last_event: string | null; last_status: string | null; last_result: Record<string, unknown> | null; run_id: string | null; error: string | null }
export interface IntelFarm { id: string; name: string; crop_type: string; planting_date: string; monitoring_status: string; anomaly_state: string | null; severity: number | null; last_observation_at: string | null; last_source: string | null; assessment_status: string | null; days_after_planting: number; growth_stage: string }
export interface Assessment {
  farm: { id: string; name: string; crop_type: string; days_after_planting: number; growth_stage: string; irrigation_type: string; monitoring_status: string };
  latest: (Observation & { current_ndvi: number; anomaly_state: string | null; severity: number | null; stress_probability: number | null; evidence_confidence: number | null; change_pct: number | null; health_status: string | null; observation_id: string }) | null;
  timeline: { acquired_at: string; ndvi_mean: number; expected_ndvi: number | null; source: string; anomaly_state: string | null; severity: number | null }[];
  anomaly_events: { id: string; from_state: string | null; to_state: string; severity: number; alert_kind: string | null; created_at: string; detail: { ndvi?: number } }[];
  investigation: Investigation | null; recommendations: (Recommendation & { rationale: { hypothesis?: string; share_pct?: number } | null; created_at: string })[];
  weather: WeatherCtx; soil: SoilCtx; job: Insights["job"];
  evidence: { observations_used: number; quality: number | null; cloud: number | null; limiting_factors: Bilingual[] };
}
export interface RunItem { id: string; farm_id: string; farm_name: string; trigger: string; status: "running" | "succeeded" | "failed"; decision: string | null; error: string | null; started_at: string; finished_at: string | null; observation_id: string | null; event_count: number; error_count: number; investigation_id: string | null }
export interface RunDetailT extends RunItem {
  inputs: { job: { id: string; mode: string; scenario: string | null; trigger: string; status: string; attempts: number; max_attempts: number; error: string | null } | null; mode: string | null; scenario: string | null; observation_id: string | null };
  tools_invoked: string[]; events: RunEvent[]; failures: RunEvent[]; investigation: { id: string; assessment_status: string; anomaly_state: string | null } | null;
}
