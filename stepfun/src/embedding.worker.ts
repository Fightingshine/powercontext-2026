import { env, pipeline } from "@huggingface/transformers";
import { createRuntime } from "./backend";
env.allowRemoteModels = false;
env.allowLocalModels = true;
env.localModelPath = "/models/75c43b069aac4d136ba6bc1122f995fedcfd2781/";
env.useBrowserCache = false; // HTTP cache remains available; never persist error bodies as model files.
if (env.backends.onnx.wasm) {
  env.backends.onnx.wasm.numThreads = 1;
  env.backends.onnx.wasm.wasmPaths = "/ort/";
}
const MODEL = "Xenova/bge-small-zh-v1.5";
const REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781";
let extractor: any;
let active: any;
let loadMs = 0;
self.onmessage = async ({ data }) => {
  const { id, action, options = {}, texts = [] } = data;
  try {
    if (action === "load") {
      if (extractor) {
        await extractor.dispose();
        extractor = undefined;
      }
      const started = performance.now();
      const gpu = (self.navigator as any).gpu;
      let adapter: any = null;
      try {
        adapter = gpu ? await gpu.requestAdapter() : null;
      } catch {
        /* Auto mode falls back below. */
      }
      const runtime = await createRuntime(
        options,
        adapter,
        async (backend, dtype) => {
          const variants: Record<string, [string, number]> = {
            fp32: ["model.onnx", 94851877],
            fp16: ["model_fp16.onnx", 47497427],
            q8: ["model_quantized.onnx", 24010842],
          };
          const [file, bytes] = variants[dtype];
          const check = await fetch(
            env.localModelPath + MODEL + "/onnx/" + file,
            { method: "HEAD", cache: "no-store" },
          );
          if (
            !check.ok ||
            Number(check.headers.get("content-length")) !== bytes
          )
            throw new Error("模型资源不可用或长度不符：" + file);
          return pipeline("feature-extraction", MODEL, {
            device: backend as any,
            dtype: dtype as any,
            local_files_only: true,
            progress_callback: (p: any) =>
              self.postMessage({
                id,
                progress: {
                  file: p.file,
                  status: p.status,
                  progress: p.progress,
                },
              }),
          });
        },
      );
      const { backend, dtype, reason } = runtime;
      extractor = runtime.extractor;
      loadMs = performance.now() - started;
      active = {
        model: MODEL,
        revision: REVISION,
        backend,
        dtype,
        reason,
        resourceTimings: performance
          .getEntriesByType("resource")
          .filter((e) => e.startTime >= started)
          .map((e: any) => ({
            url: e.name,
            durationMs: e.duration,
            requestStart: e.requestStart,
            responseStart: e.responseStart,
            responseEnd: e.responseEnd,
            transferMs: Math.max(0, e.responseEnd - e.responseStart),
            transferBytes: e.transferSize,
            bodyBytes: e.decodedBodySize,
          })),
        adapter: adapter?.info
          ? {
              vendor: adapter.info.vendor,
              architecture: adapter.info.architecture,
              device: adapter.info.device,
              description: adapter.info.description,
            }
          : null,
      };
      self.postMessage({ id, result: { ...active, loadMs } });
    } else if (action === "embed") {
      if (!extractor) throw new Error("请先加载模型");
      const start = performance.now();
      const embeddings: number[][] = [];
      const batch = options.batchSize || 8;
      for (let i = 0; i < texts.length; i += batch) {
        const input = texts
          .slice(i, i + batch)
          .map((t: string) =>
            options.query ? "为这个句子生成表示以用于检索相关文章：" + t : t,
          );
        const output = await extractor(input, {
          pooling: "cls",
          normalize: true,
        });
        embeddings.push(...output.tolist());
        self.postMessage({
          id,
          progress: {
            done: Math.min(i + batch, texts.length),
            total: texts.length,
          },
        });
      }
      self.postMessage({
        id,
        result: {
          embeddings,
          embedMs: performance.now() - start,
          profile: active,
          loadMs,
        },
      });
    }
  } catch (error) {
    self.postMessage({
      id,
      error: error instanceof Error ? error.message : String(error),
    });
  }
};
