// Minimal typings for the Node built-in test runner (avoids adding @types/node as a dependency).
declare module "node:test" { const test: (name: string, fn: () => void | Promise<void>) => void; export default test; }
declare module "node:assert/strict" {
  const assert: {
    (v: unknown, msg?: string): void; ok(v: unknown, msg?: string): void; equal(a: unknown, b: unknown, msg?: string): void;
    deepEqual(a: unknown, b: unknown, msg?: string): void; match(s: string, r: RegExp): void; throws(fn: () => unknown, re?: RegExp): void;
  };
  export default assert;
}
