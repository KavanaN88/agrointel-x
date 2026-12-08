import test from "node:test";
import assert from "node:assert/strict";
import { geodesicAreaM2, validateBoundary, selfIntersects, distinctCount, toGeoJSON, fromGeoJSON, newHist, push, undo, redo, canUndo, canRedo, parseCoordinates, insertAfter, removeAt, moveAt, centroid, type Pt } from "./geometry.js";

// Reference areas computed independently with pyproj.Geod (WGS84).
const near = (a: number, b: number, tol = 0.002) => assert.ok(Math.abs(a - b) / b < tol, `${a} vs ${b}`);
const sq = (la: number, lo: number, dla: number, dlo: number): Pt[] => [[la, lo], [la, lo + dlo], [la + dla, lo + dlo], [la + dla, lo]];

test("geodesic area matches WGS84 reference", () => {
  near(geodesicAreaM2(sq(12.30, 76.60, 0.004, 0.005)), 240674.918);
  near(geodesicAreaM2(sq(60, 10, 0.01, 0.01)), 621587.241);
  near(geodesicAreaM2(sq(0, 0, 0.01, 0.01)), 1230907.205);
});
test("area handles the antimeridian", () => {
  near(geodesicAreaM2([[12, 179.99], [12, -179.99], [12.01, -179.99], [12.01, 179.99]]), 2409368.595);
});
test("area is independent of winding order and fewer than 3 points is zero", () => {
  const p = sq(12.3, 76.6, 0.004, 0.005);
  near(geodesicAreaM2([...p].reverse()), geodesicAreaM2(p), 1e-9);
  assert.equal(geodesicAreaM2([[1, 1], [2, 2]]), 0);
});
test("validation messages", () => {
  assert.equal(validateBoundary([]).status, "empty");
  assert.equal(validateBoundary([[12, 76], [12.001, 76]]).status, "few");
  assert.equal(validateBoundary([[12, 76], [12, 76], [12.001, 76]]).status, "few");
  assert.equal(validateBoundary([[12, 76], [12.001, 76.001], [12, 76.001], [12.001, 76]]).status, "self_intersect");
  assert.equal(validateBoundary([[95, 76], [12, 76], [12, 77]]).status, "out_of_range");
  assert.equal(validateBoundary([[12, 76], [12, 76.001], [12, 76.002]]).status, "zero_area");
  assert.equal(validateBoundary(sq(12, 76, 0.00001, 0.00001)).status, "too_small");
  assert.equal(validateBoundary(sq(12, 76, 0.5, 0.5)).status, "too_large");
  const ok = validateBoundary(sq(12.3, 76.6, 0.004, 0.005));
  assert.equal(ok.status, "ok"); assert.ok(ok.ok); assert.ok(Math.abs(ok.areaHa - 24.07) < 0.1);
});
test("self intersection detection", () => {
  assert.equal(selfIntersects(sq(0, 0, 1, 1)), false);
  assert.equal(selfIntersects([[0, 0], [1, 1], [0, 1], [1, 0]]), true);
  assert.equal(distinctCount([[0, 0], [0, 0], [1, 1]]), 2);
});
test("geojson round trip closes ring and swaps to lng,lat", () => {
  const p = sq(12.3, 76.6, 0.004, 0.005);
  const g = toGeoJSON(p);
  assert.equal(g.coordinates[0].length, 5);
  assert.deepEqual(g.coordinates[0][0], [76.6, 12.3]);
  assert.deepEqual(g.coordinates[0][0], g.coordinates[0][4]);
  assert.deepEqual(fromGeoJSON(g), p);
  assert.deepEqual(fromGeoJSON(null), []);
  assert.deepEqual(fromGeoJSON({ type: "Polygon", coordinates: [[[1, 1], [2, 2]]] }), []);
});
test("undo / redo history", () => {
  let h = newHist();
  assert.ok(!canUndo(h) && !canRedo(h));
  h = push(h, [[1, 1]]); h = push(h, [[1, 1], [2, 2]]);
  assert.equal(h.present.length, 2);
  h = undo(h); assert.equal(h.present.length, 1); assert.ok(canRedo(h));
  h = redo(h); assert.equal(h.present.length, 2);
  h = undo(h); h = push(h, [[9, 9]]);
  assert.ok(!canRedo(h), "new edit clears redo");
  assert.deepEqual(undo(newHist()), newHist());
});
test("vertex edits are immutable", () => {
  const p: Pt[] = [[0, 0], [0, 1], [1, 1]];
  assert.deepEqual(insertAfter(p, 0, [0, 0.5]), [[0, 0], [0, 0.5], [0, 1], [1, 1]]);
  assert.deepEqual(removeAt(p, 1), [[0, 0], [1, 1]]);
  assert.deepEqual(moveAt(p, 2, [5, 5])[2], [5, 5]);
  assert.deepEqual(p[2], [1, 1]);
});
test("centroid of a square", () => {
  const c = centroid(sq(10, 20, 2, 2))!;
  assert.ok(Math.abs(c[0] - 11) < 1e-9 && Math.abs(c[1] - 21) < 1e-9);
});
test("parseCoordinates", () => {
  assert.deepEqual(parseCoordinates("12.97, 77.59"), [12.97, 77.59]);
  assert.deepEqual(parseCoordinates("12.97 77.59"), [12.97, 77.59]);
  assert.deepEqual(parseCoordinates("12.97N 77.59E"), [12.97, 77.59]);
  assert.deepEqual(parseCoordinates("12.97S, 77.59W"), [-12.97, -77.59]);
  assert.equal(parseCoordinates("Mysuru"), null);
  assert.equal(parseCoordinates("200, 300"), null);
});
