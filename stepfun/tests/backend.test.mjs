import test from "node:test";
import assert from "node:assert/strict";
import { createRuntime } from "../src/backend.ts";
const capable = { features: new Set(["shader-f16"]) };
test("automatic selection uses WebGPU FP16 when supported", async () => {
  const r = await createRuntime({}, capable, async (b, d) => [b, d]);
  assert.deepEqual(r.extractor, ["webgpu", "fp16"]);
});
test("missing GPU API automatically selects real WASM provider configuration", async () => {
  const r = await createRuntime({}, null, async (b, d) => [b, d]);
  assert.equal(r.backend, "wasm");
  assert.equal(r.dtype, "q8");
  assert.match(r.reason, /不可用/);
});
test("GPU without FP16 selects WASM and explains the reason", async () => {
  const r = await createRuntime({}, { features: new Set() }, async () => true);
  assert.equal(r.backend, "wasm");
  assert.match(r.reason, /不支持 FP16/);
});
test("initialization failure retries WASM, while explicit WebGPU reports failure", async () => {
  const calls = [];
  const factory = async (b, d) => {
    calls.push([b, d]);
    if (b === "webgpu") throw new Error("GPU failed");
    return "WASM initialized";
  };
  const r = await createRuntime({ backend: "auto" }, capable, factory);
  assert.deepEqual(calls, [
    ["webgpu", "fp16"],
    ["wasm", "q8"],
  ]);
  assert.equal(r.extractor, "WASM initialized");
  assert.match(r.reason, /初始化失败/);
  await assert.rejects(
    () => createRuntime({ backend: "webgpu" }, capable, factory),
    /GPU failed/,
  );
});
