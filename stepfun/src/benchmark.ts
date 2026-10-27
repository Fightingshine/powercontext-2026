import { api, chunkDocument, EmbeddingEngine } from "./engine";
import { corpus, queries } from "./fixtures";
const median = (xs: number[]) => {
  const s = [...xs].sort((a, b) => a - b);
  return s.length % 2
    ? s[(s.length - 1) / 2]
    : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
};
export async function benchmark(
  engine: EmbeddingEngine,
  progress: (s: string) => void,
) {
  const configurations = [
    {
      name: "FP32 / WASM · batch 1",
      backend: "wasm",
      dtype: "fp32",
      batchSize: 1,
    },
    {
      name: "INT8 / WASM · batch 1",
      backend: "wasm",
      dtype: "q8",
      batchSize: 1,
    },
    {
      name: "INT8 / WASM · batch 8",
      backend: "wasm",
      dtype: "q8",
      batchSize: 8,
    },
    {
      name: "FP32 / WebGPU · batch 8",
      backend: "webgpu",
      dtype: "fp32",
      batchSize: 8,
    },
    {
      name: "FP16 / WebGPU · batch 8",
      backend: "webgpu",
      dtype: "fp16",
      batchSize: 8,
    },
  ];
  const baseChunks = (
    await Promise.all(
      corpus.map((d) => chunkDocument(d.source, d.title + "。" + d.text)),
    )
  ).flat();
  const runs: any[] = [];
  const skipped: any[] = [];
  for (const config of configurations) {
    progress("加载 " + config.name);
    let profile;
    try {
      profile = await engine.load(config);
    } catch (error) {
      if (config.backend === "webgpu") {
        skipped.push({ config, error: String(error) });
        continue;
      }
      throw error;
    }
    const cold = await engine.embed([baseChunks[0].text], { batchSize: 1 });
    const library = await api("/libraries", { name: "实验 · " + config.name });
    try {
      for (let repeat = 0; repeat < 3; repeat++) {
        progress(`${config.name} · 第 ${repeat + 1}/3 轮`);
        const docs = await engine.embed(
          baseChunks.map((d) => d.text),
          { batchSize: config.batchSize },
        );
        const chunks = baseChunks.map((d, i) => ({
          ...d,
          embedding: docs.embeddings[i],
        }));
        const imported = await api(`/libraries/${library.id}/import`, {
          chunks,
          profile,
        });
        let startupQuery;
        if (repeat === 0) {
          // Existing indexed documents, but a new model Worker: include model readiness
          // in the first query, just as the app does after a page reload.
          const started = performance.now();
          const startupProfile = await engine.load(config);
          const modelReadyMs = performance.now() - started;
          const item = queries[0];
          const q = await engine.embed([item.query], { query: true, batchSize: 1 });
          const found = await api(`/libraries/${library.id}/search`, {
            query: item.query,
            embedding: q.embeddings[0],
            profile: startupProfile,
            k: 5,
          });
          document.querySelector("#benchmark-live")!.textContent = JSON.stringify(found.results);
          await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
          startupQuery = {
            query: item.query,
            modelReadyMs,
            queryEmbedMs: q.embedMs,
            searchMs: found.searchMs,
            endToEndMs: performance.now() - started,
            resourceTimings: (startupProfile as any).resourceTimings,
            note: "新 Worker；计时包含本地模型读取与初始化，HTTP/shader 缓存不保证为空。",
          };
        }
        const searches: any[] = [];
        for (const item of queries) {
          const started = performance.now();
          const q = await engine.embed([item.query], {
            query: true,
            batchSize: 1,
          });
          const found = await api(`/libraries/${library.id}/search`, {
            query: item.query,
            embedding: q.embeddings[0],
            profile,
            k: 5,
          });
          // This runner displays the complete JSON result before recording presentation latency.
          document.querySelector("#benchmark-live")!.textContent =
            JSON.stringify(
              found.results.map((r: any) => ({
                source: r.metadata?.source,
                text: r.text,
              })),
            );
          await new Promise<void>((resolve) =>
            requestAnimationFrame(() => resolve()),
          );
          const endToEndMs = performance.now() - started;
          const sources = found.results.map((r: any) => r.metadata?.source);
          const relevance = sources.map((s: string) =>
            item.relevant.includes(s) ? 1 : 0,
          );
          const recall =
            new Set(sources.filter((s: string) => item.relevant.includes(s)))
              .size / item.relevant.length;
          const dcg = relevance.reduce(
            (s: number, r: number, i: number) => s + r / Math.log2(i + 2),
            0,
          );
          const ideal = item.relevant
            .slice(0, 5)
            .reduce((s: number, _, i) => s + 1 / Math.log2(i + 2), 0);
          searches.push({
            query: item.query,
            relevant: item.relevant,
            sources,
            recallAt5: recall,
            ndcgAt5: dcg / ideal,
            queryEmbedMs: q.embedMs,
            searchMs: found.searchMs,
            endToEndMs,
          });
        }
        runs.push({
          config,
          repeat,
          profile,
          loadMs: profile.loadMs,
          firstInferenceMs: cold.embedMs,
          startupQuery,
          documents: baseChunks.length,
          documentEmbedMs: docs.embedMs,
          documentsPerSecond: baseChunks.length / (docs.embedMs / 1000),
          ...imported,
          searches,
        });
      }
    } finally {
      await api("/libraries/" + library.id, undefined, "DELETE");
    }
  }
  const summaries = configurations
    .map((config) => {
      const selected = runs.filter((r) => r.config.name === config.name);
      if (!selected.length) return null;
      const searches = selected.flatMap((r) => r.searches);
      return {
        name: config.name,
        backend: config.backend,
        dtype: config.dtype,
        batchSize: config.batchSize,
        repeats: selected.length,
        loadMs: selected[0].loadMs,
        firstInferenceMs: selected[0].firstInferenceMs,
        startupQuery: selected[0].startupQuery,
        documentsPerSecond: median(selected.map((r) => r.documentsPerSecond)),
        documentEmbedMs: median(selected.map((r) => r.documentEmbedMs)),
        writeMs: median(selected.map((r) => r.writeMs)),
        refreshMs: median(selected.map((r) => r.refreshMs)),
        queryEmbedMs: median(searches.map((r) => r.queryEmbedMs)),
        searchMs: median(searches.map((r) => r.searchMs)),
        endToEndMs: median(searches.map((r) => r.endToEndMs)),
        recallAt5:
          searches.reduce((s, r) => s + r.recallAt5, 0) / searches.length,
        ndcgAt5: searches.reduce((s, r) => s + r.ndcgAt5, 0) / searches.length,
      };
    })
    .filter(Boolean);
  const report = {
    createdAt: new Date().toISOString(),
    environment: {
      userAgent: navigator.userAgent,
      platform: navigator.platform,
      cores: navigator.hardwareConcurrency,
      secureContext: isSecureContext,
      browserVersions: await (navigator as any).userAgentData?.getHighEntropyValues?.(["fullVersionList"]),
    },
    dataset: {
      documents: corpus.length,
      queries: queries.length,
      querySet: queries,
    },
    runs,
    skipped,
    summaries,
    model: await api("/model-manifest"),
    health: await api("/health"),
    notes: [
      "模型在浏览器 Worker 中运行。模型从本机 HTTP 加载，模型下载时间为本地传输，不能等同于互联网冷下载。",
      "loadMs 包括本地模型读取与会话初始化，firstInferenceMs 单列，预热后三轮统计中位数。",
      "startupQuery 是新 Worker 的首次查询完整延迟，包含模型准备；常规 endToEndMs 为预热查询，二者分别报告。",
      "本数据集是应用内公开的小型开发集，不代表通用中文检索水平。",
      "实验临时知识库每配置独立，结束后清理。",
    ],
  };
  await api("/reports", report);
  return report;
}
