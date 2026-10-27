import { readFile, writeFile } from "node:fs/promises";
const d = JSON.parse(
  await readFile(process.argv[2] || "artifacts/browser-benchmark.json", "utf8"),
);
const output = process.argv[3] || "artifacts/performance-summary";
const versions = d.environment.browserVersions?.fullVersionList || [];
const actualBrowser = versions.find((v) => /Microsoft Edge|Google Chrome/.test(v.brand));
const files = d.model.files;
const shared = files
  .filter((f) => !f.path.startsWith("onnx/"))
  .reduce((s, f) => s + f.bytes, 0);
const variants = [
  ["FP32", "onnx/model.onnx"],
  ["FP16", "onnx/model_fp16.onnx"],
  ["INT8", "onnx/model_quantized.onnx"],
].map(([name, path]) => ({
  name,
  weights: files.find((f) => f.path === path).bytes,
  total: files.find((f) => f.path === path).bytes + shared,
}));
const s = d.summaries;
const gpu32 = s.find((x) => x.backend === "webgpu" && x.dtype === "fp32");
const gpu16 = s.find((x) => x.backend === "webgpu" && x.dtype === "fp16");
const cpu1 = s.find((x) => x.dtype === "q8" && x.batchSize === 1);
const cpu8 = s.find((x) => x.dtype === "q8" && x.batchSize === 8);
const report = {
  measuredAt: d.createdAt,
  device: {
    model: "Mac17,2",
    architecture: "arm64",
    memoryGiB: 32,
    logicalCores: 10,
    os: "macOS 27.0.1",
    browser: d.environment.userAgent,
    browserFullVersion: actualBrowser?.version || "unknown",
  },
  modelPayloads: variants.map((v) => ({
    ...v,
    compressionRatio: variants[0].total / v.total,
  })),
  summaries: s,
  comparisons: {
    fp16VsFp32SameGpuEndToEndChangePercent:
      gpu16 && gpu32 ? (gpu16.endToEndMs / gpu32.endToEndMs - 1) * 100 : null,
    fp16VsFp32SameGpuThroughputChangePercent:
      gpu16 && gpu32 ? (gpu16.documentsPerSecond / gpu32.documentsPerSecond - 1) * 100 : null,
    wasmBatch8Vs1ThroughputChangePercent:
      (cpu8.documentsPerSecond / cpu1.documentsPerSecond - 1) * 100,
  },
  limits: [
    "24 篇公开开发文本、12 条单相关文档查询，每配置三轮；不代表通用中文检索水平。",
    "吞吐按轮次中位数，查询延迟按所有预热查询中位数，质量按所有查询平均。",
    "loadMs 含模型本地读取和会话初始化，resourceTimings 记录实际资源传输；没有把本地 HTTP 误记为互联网下载。",
    "所有原始结果保留；分别报告吞吐和端到端查询延迟，不声称所有指标或所有设备均有改善。",
    "首次请求受运行时与 shader 缓存状态影响，报告首次测量但不声称跨配置冷启动条件完全相同。",
    "startupQuery 单列包含模型准备的新 Worker 首次查询；常规端到端为预热后的查询。",
  ],
};
await writeFile(
  output + ".json",
  JSON.stringify(report, null, 2) + "\n",
);
let md =
  `# StepFun 实测结果\n\n设备：Mac17,2 / arm64 / 32 GiB / 10 核；macOS 27.0.1；${actualBrowser?.brand || "浏览器"} ${report.device.browserFullVersion}。seekdb 1.4.0；SDK 1.4.0；Transformers.js 3.8.1。\n\n模型体积口径为实际 ONNX + 同一组 tokenizer/config 文件，不含浏览器运行时。\n\n| 精度 | ONNX 字节 | 模型资产总字节 | 压缩比 |\n|---|---:|---:|---:|\n`;
for (const v of report.modelPayloads)
  md += `| ${v.name} | ${v.weights} | ${v.total} | ${v.compressionRatio.toFixed(3)} |\n`;
md +=
  "\n| 配置 | 文档/s | 查询向量 ms | seekdb ms | 端到端 ms | Recall@5 | nDCG@5 |\n|---|---:|---:|---:|---:|---:|---:|\n";
for (const x of s)
  md += `| ${x.name} | ${x.documentsPerSecond.toFixed(1)} | ${x.queryEmbedMs.toFixed(1)} | ${x.searchMs.toFixed(1)} | ${x.endToEndMs.toFixed(1)} | ${x.recallAt5.toFixed(3)} | ${x.ndcgAt5.toFixed(3)} |\n`;
if (gpu16 && gpu32) {
  md += `\n同 WebGPU、同 batch 8：FP16 文档吞吐变化 ${report.comparisons.fp16VsFp32SameGpuThroughputChangePercent.toFixed(1)}%，预热端到端延迟变化 ${report.comparisons.fp16VsFp32SameGpuEndToEndChangePercent.toFixed(1)}%（正值为变慢）。\n`;
}
md += `\nWASM INT8 的 batch 8 相对 batch 1 吞吐变化 ${report.comparisons.wasmBatch8Vs1ThroughputChangePercent.toFixed(1)}%；生产默认 WASM batch 1、WebGPU batch 8。\n`;
md += "\n| 配置 | 新 Worker 首次查询 ms | 其中模型准备 ms | 模型资源响应体传输累计 ms |\n|---|---:|---:|---:|\n";
for (const x of s) {
  const q = x.startupQuery;
  if (!q) continue;
  const transfers = q.resourceTimings.filter((r) => r.url.includes('/models/') && r.bodyBytes > 0);
  md += `| ${x.name} | ${q.endToEndMs.toFixed(1)} | ${q.modelReadyMs.toFixed(1)} | ${transfers.reduce((sum, r) => sum + (r.transferMs || 0), 0).toFixed(1)} |\n`;
}
md += "\n资源读取来自本机 HTTP 或 HTTP 缓存。响应体传输累计值不包含等待响应头的时间，也不等同于互联网首次下载；完整请求时长、响应开始/结束、字节数和模型加载总时长见原始 JSON。\n\n";
md += report.limits.map((x) => "- " + x).join("\n") + "\n";
await writeFile(output + ".md", md);
console.log(JSON.stringify(report.comparisons));
