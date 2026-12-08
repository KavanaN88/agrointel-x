export type Lang = "en" | "kn";
export type Kind = "measured" | "entered" | "satellite_derived" | "forecast" | "estimated" | "synthetic";
export interface Used { key: string; label: { en: string; kn: string }; kind: Kind; missing: boolean }
export type Mode = "farm_records_ai" | "general_ai" | "rule_based" | "no_model" | "error";
export interface Msg {
  id?: string; role: "user" | "assistant"; content: string; at?: string; feedback?: number | null;
  mode?: Mode; grounded?: boolean; used?: Used[]; suggestions?: string[]; stopped?: boolean; err?: boolean; streaming?: boolean;
  source?: "text" | "voice"; images?: number; lang?: Lang;
}
export interface Conv { id: string; title: string; farm_id: string | null; updated_at: string; messages: number }
export interface AiStatus {
  llm: { configured: boolean; provider: string | null; model: string | null; streaming: boolean; vision: boolean };
  stt: { configured: boolean; model: string | null; max_mb: number; kannada_verified: boolean; note: string };
  tts: { configured: boolean; mode: string; note: string };
  images: { max: number; max_mb: number; types: string[]; vision: boolean; note: string };
}
export interface Prefs { speak_replies: boolean; voice_name: string | null; language: Lang }
export type VoiceState = "idle" | "requesting" | "listening" | "recording" | "processing" | "error" | "cancelled";
export interface Attach { id: string; file: File; url: string }
export const KINDS = ["crop", "leaf", "soil", "pest", "damage", "report"] as const;
