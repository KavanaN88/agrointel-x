import test from "node:test";
import assert from "node:assert/strict";
import { searchPlaces, _reset, type Deps } from "./geocode.js";
import { buildFarmBody } from "./farmBody.js";

const resp = (status: number, body: unknown) => ({ status, ok: status >= 200 && status < 300, json: async () => body }) as unknown as Response;
function mk(responses: Response[] | (() => Promise<Response>)) {
  const calls: string[] = []; const sleeps: number[] = []; let t = 1_000_000; let i = 0;
  const deps: Deps = {
    fetch: (async (u: string) => { calls.push(String(u)); if (typeof responses === "function") return responses(); return responses[Math.min(i++, responses.length - 1)]; }) as unknown as typeof fetch,
    now: () => t, sleep: async (ms) => { sleeps.push(ms); t += ms; }, url: "https://geo.test/search",
  };
  return { deps, calls, sleeps };
}
const hit = [{ display_name: "Mysuru, Karnataka, India", lat: "12.2958", lon: "76.6394", type: "city", boundingbox: ["12.2", "12.4", "76.5", "76.7"] }];

test("success returns places with bbox as [s,w,n,e]", async () => {
  _reset(); const { deps, calls } = mk([resp(200, hit)]);
  const r = await searchPlaces("Mysuru", "en", undefined, deps);
  assert.equal(r.status, "ok");
  assert.equal(r.places[0].lat, 12.2958);
  assert.deepEqual(r.places[0].bbox, [12.2, 76.5, 12.4, 76.7]);
  assert.match(calls[0], /q=Mysuru/); assert.match(calls[0], /accept-language=en/);
});
test("empty, 429, 403, 500, network and bad body are reported distinctly", async () => {
  _reset();
  assert.equal((await searchPlaces("zzzz", "en", undefined, mk([resp(200, [])]).deps)).status, "empty");
  const code = async (r: Response, q: string) => { const x = await searchPlaces(q, "en", undefined, mk([r]).deps); assert.equal(x.status, "error"); return (x as { code: string }).code; };
  assert.equal(await code(resp(429, {}), "aaa"), "rate_limited");
  assert.equal(await code(resp(403, {}), "bbb"), "blocked");
  assert.equal(await code(resp(500, {}), "ccc"), "http");
  assert.equal(await code(resp(200, { x: 1 }), "ddd"), "bad_response");
  const net = await searchPlaces("eee", "en", undefined, mk(async () => { throw new TypeError("fail"); }).deps);
  assert.deepEqual([net.status, (net as { code: string }).code], ["error", "network"]);
});
test("errors are not cached; successes are", async () => {
  _reset(); const m = mk([resp(500, {}), resp(200, hit)]);
  assert.equal((await searchPlaces("Hassan", "en", undefined, m.deps)).status, "error");
  assert.equal((await searchPlaces("Hassan", "en", undefined, m.deps)).status, "ok");
  const again = await searchPlaces("hassan", "en", undefined, m.deps);
  assert.equal(again.status, "ok"); assert.equal(m.calls.length, 2);
});
test("requests are spaced by at least 1 second", async () => {
  _reset(); const m = mk([resp(200, hit)]);
  await searchPlaces("one", "en", undefined, m.deps);
  await searchPlaces("two", "en", undefined, m.deps);
  assert.ok(m.sleeps.length >= 1 && m.sleeps[0] >= 1000);
});
test("coordinates never hit the network; short text is empty", async () => {
  _reset(); const m = mk([resp(200, hit)]);
  const r = await searchPlaces("12.97, 77.59", "en", undefined, m.deps);
  assert.equal(r.status, "coords"); assert.equal(m.calls.length, 0);
  assert.equal((await searchPlaces("a", "en", undefined, m.deps)).status, "empty");
});

const form = { name: "F", crop_type: "rice", planting_date: "2026-06-01", expected_harvest_date: "2026-10-01", irrigation_type: "drip", healthy_threshold: 0.6, moderate_threshold: 0.35 };
const good: [number, number][] = [[12.3, 76.6], [12.3, 76.605], [12.304, 76.605], [12.304, 76.6]];
test("buildFarmBody: GeoJSON, soil numbers and validation keys", () => {
  const b = buildFarmBody(form, good, { soil_ph: "6.5", sand_pct: "" }) as Record<string, unknown>;
  assert.equal((b.boundary as GeoJSON.Polygon).type, "Polygon");
  assert.equal(b.soil_ph, 6.5); assert.equal(b.sand_pct, null);
  assert.equal(buildFarmBody({ ...form, expected_harvest_date: "" }, good, {}).expected_harvest_date, null);
  assert.throws(() => buildFarmBody(form, good.slice(0, 2), {}), /boundary\.few/);
  assert.throws(() => buildFarmBody(form, [[0, 0], [1, 1], [0, 1], [1, 0]], {}), /boundary\.self_intersect/);
  assert.throws(() => buildFarmBody({ ...form, planting_date: "01/06/2026" }, good, {}), /farm\.bad_date/);
  assert.throws(() => buildFarmBody({ ...form, expected_harvest_date: "2026-05-01" }, good, {}), /farm\.harvest_after/);
});
