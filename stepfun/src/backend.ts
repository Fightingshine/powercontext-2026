export type RuntimeOptions = { backend?: string; dtype?: string };
export async function createRuntime(
  options: RuntimeOptions,
  adapter: any,
  factory: (backend: string, dtype: string) => Promise<any>,
) {
  const automatic = !options.backend || options.backend === "auto";
  let backend = options.backend || "auto";
  let dtype = options.dtype || (backend === "wasm" ? "q8" : "fp16");
  let reason = "";
  if (automatic) {
    backend = adapter && adapter.features.has("shader-f16") ? "webgpu" : "wasm";
    dtype = backend === "webgpu" ? "fp16" : "q8";
    if (backend === "wasm")
      reason = adapter
        ? "GPU 不支持 FP16，已自动使用 WASM / INT8"
        : "WebGPU 不可用，已自动使用 WASM / INT8";
  }
  if (backend === "webgpu" && !adapter)
    throw new Error("此浏览器没有可用的 WebGPU adapter");
  try {
    return { extractor: await factory(backend, dtype), backend, dtype, reason };
  } catch (error) {
    if (!automatic || backend !== "webgpu") throw error;
    backend = "wasm";
    dtype = "q8";
    reason = "WebGPU 初始化失败，已自动使用 WASM / INT8";
    return { extractor: await factory(backend, dtype), backend, dtype, reason };
  }
}
