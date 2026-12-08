import type { ReactNode } from "react";

/** WMO weather interpretation codes (Open-Meteo) -> label + animated inline SVG icon. */
export function wxLabel(code: number | null | undefined): string {
  if (code == null) return "—";
  if (code === 0) return "Clear sky"; if (code === 1) return "Mainly clear"; if (code === 2) return "Partly cloudy"; if (code === 3) return "Overcast";
  if (code === 45 || code === 48) return "Fog"; if (code >= 51 && code <= 57) return "Drizzle"; if (code >= 61 && code <= 67) return "Rain";
  if (code >= 71 && code <= 77) return "Snow"; if (code >= 80 && code <= 82) return "Rain showers"; if (code === 85 || code === 86) return "Snow showers";
  if (code >= 95) return "Thunderstorm"; return "—";
}
const Cloud = ({ dark }: { dark?: boolean }) => <path className="wx-cloud" d="M18 40a9 9 0 0 1 1-17.9A12 12 0 0 1 42 20a9 9 0 0 1 1 18z" fill={dark ? "#7f98a3" : "#d9eaf0"} />;
export function WxIcon({ code, size = 40 }: { code: number | null | undefined; size?: number }) {
  const c = code ?? -1;
  let body: ReactNode;
  if (c === 0 || c === 1) body = <g className="wx-sun"><circle cx="32" cy="32" r="9" fill="#ffd45e" />{[0, 45, 90, 135, 180, 225, 270, 315].map((a) => <line key={a} x1="32" y1="14" x2="32" y2="19" stroke="#ffd45e" strokeWidth="3" strokeLinecap="round" transform={`rotate(${a} 32 32)`} />)}</g>;
  else if (c === 2) body = <><g className="wx-sun"><circle cx="22" cy="22" r="7" fill="#ffd45e" /></g><g transform="translate(2 8)"><Cloud /></g></>;
  else if (c === 3 || c === 45 || c === 48) body = <g transform="translate(2 6)"><Cloud dark /></g>;
  else if (c >= 95) body = <><g transform="translate(2 2)"><Cloud dark /></g><path className="wx-bolt" d="M33 38l-6 10h6l-3 9 10-13h-6l4-6z" fill="#ffd45e" /></>;
  else if ((c >= 51 && c <= 67) || (c >= 80 && c <= 82)) body = <><g transform="translate(2 2)"><Cloud dark /></g>{[22, 32, 42].map((x, i) => <line key={x} className="wx-drop" style={{ animationDelay: `${i * 0.25}s` }} x1={x} y1="44" x2={x - 3} y2="52" stroke="#8CCB5E" strokeWidth="3" strokeLinecap="round" />)}</>;
  else if (c >= 71 && c <= 86) body = <><g transform="translate(2 2)"><Cloud dark /></g>{[22, 32, 42].map((x, i) => <circle key={x} className="wx-drop" style={{ animationDelay: `${i * 0.3}s` }} cx={x} cy="48" r="2.5" fill="#F4FFF8" />)}</>;
  else body = <g transform="translate(2 6)"><Cloud /></g>;
  return <svg viewBox="0 0 64 64" width={size} height={size} role="img" aria-label={wxLabel(code)} className="wx-icon">{body}</svg>;
}
export const compass = (deg: number) => ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(deg / 45) % 8];
