import "./style.css";
import {
  api,
  chunkDocument,
  EmbeddingEngine,
  type Chunk,
  type Profile,
} from "./engine";
import { corpus } from "./fixtures";
import { benchmark } from "./benchmark";
const icon = (name: string) => {
  const paths: Record<string, string> = {
    lens: '<circle cx="10" cy="10" r="6"/><path d="m15 15 5 5M10 7v6M7 10h6"/>',
    book: '<path d="M4 4h6a3 3 0 0 1 3 3v14a4 4 0 0 0-4-2H4zM20 4h-4a3 3 0 0 0-3 3v14a4 4 0 0 1 4-2h3z"/>',
    arrow: '<path d="M12 19V5m-6 6 6-6 6 6M4 19v2h16v-2"/>',
    search: '<circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/>',
    chart: '<path d="M4 4v16h16M8 15v-4m5 4V7m5 8v-6"/>',
    check: '<path d="m5 12 4 4L19 6"/>',
    cpu: '<rect x="6" y="6" width="12" height="12" rx="3"/><path d="M9 1v5m6-5v5M9 18v5m6-5v5M1 9h5m-5 6h5M18 9h5m-5 6h5"/>',
    plus: '<path d="M12 4v16M4 12h16"/>',
  };
  return `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.book}</svg>`;
};
const escape = (s: any) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ]!,
  );
document.querySelector("#app")!.innerHTML = `
<aside class="sidebar"><a class="brand" href="/">${icon("lens")}<span>Local Lens<small>本地知镜</small></span></a><div class="nav-label">你的工作空间</div><button class="nav active" data-view="library">${icon("book")}知识库</button><button class="nav" data-view="lab">${icon("chart")}性能实验</button><div class="sidebar-foot"><span class="status-dot"></span>你的设备，负责理解<br><span class="muted">seekdb，负责找回</span><div class="contest">OceanBase 2026 · StepFun</div></div></aside>
<div class="shell"><header><span class="breadcrumb">工作空间 <span>/</span> <b id="page-name">知识库</b></span><span class="db-badge" id="db-badge">连接数据库…</span></header>
<main id="main"><section class="page" id="library-view"><div class="page-title"><div><p class="eyebrow">KNOWLEDGE, WITHIN REACH</p><h1>让知识，回到手边。</h1><p class="subtitle">导入你的文档，找回相关的每一段。向量化在浏览器中完成。</p></div><span class="outline-badge">本地优先</span></div>
<div class="workspace-grid"><section class="card library-card"><div class="card-heading"><h2>${icon("book")}我的知识库</h2><span id="library-count" class="count">0</span></div><label class="field-label" for="library-select">当前知识库</label><select id="library-select" aria-label="当前知识库"></select><form id="create-form" class="create-row"><input id="library-name" aria-label="新知识库名称" placeholder="新知识库名称" maxlength="80" required><button class="icon-button" aria-label="创建知识库" title="创建知识库">${icon("plus")}</button></form><div class="divider"></div><h3>添加文档</h3><label class="upload" for="files">${icon("arrow")}<strong>选择文本文件</strong><span>TXT / Markdown · UTF-8</span><input type="file" id="files" accept=".txt,.md,.markdown,text/plain,text/markdown" multiple></label><div class="file-list" id="file-list">尚未选择文件</div><button id="import" class="primary full" disabled>向量化并导入</button><button id="sample" class="secondary full">试试示例知识库</button><p class="hint">原文和向量仅写入本机 seekdb。<br>可连续导入；同名文件会更新。</p></section>
<section class="search-space"><div class="card search-card"><div class="card-heading"><h2>${icon("search")}从问题开始</h2><span class="chip">语义 + 关键词</span></div><form id="search-form"><label class="sr-only" for="query">搜索知识库</label><div class="search-input"><input id="query" placeholder="例如：GPU 不可用时，如何继续推理？" maxlength="300" required><button class="primary" id="search-button">检索${icon("search")}</button></div></form><div class="suggestions"><span>试着问</span><button data-query="如何把语义相似度和关键词匹配一起排序？">混合检索如何工作</button><button data-query="GPU 不可用时应该用什么方式继续推理？">浏览器兼容模式</button></div></div>
<div class="result-heading"><h2>检索结果</h2><span id="result-meta">等待你的第一个问题</span></div><div id="results" class="empty"><div class="empty-illustration">${icon("lens")}</div><h3>答案，藏在你的文档里。</h3><p>先导入一组文本，再用自然语言提问。<br>每条结果都带有可核对的来源与原文。</p></div></section></div></section>
<section class="page" id="lab-view" hidden><div class="page-title"><div><p class="eyebrow">MEASURE WHAT MATTERS</p><h1>把表现，交给实测。</h1><p class="subtitle">同一设备、同一语料。记录精度、吞吐、延迟与检索质量。</p></div></div><div class="card lab-intro"><div><h2>性能与量化对照</h2><p>24 篇中文文本 · 12 条标注查询 · 每个配置重复 3 轮。<br>对比 FP32 / FP16 / INT8、WASM / WebGPU，以及批大小 1 / 8。</p></div><button class="primary" id="run-benchmark">运行完整实验</button></div><p class="hint">实验会临时切换模型并创建独立知识库，可能需要数分钟。完成后自动清理临时集合，保留原始测量报告。</p><p id="benchmark-status" role="status"></p><div id="benchmark-results"></div><pre id="benchmark-live" aria-label="当前实验检索结果"></pre><button class="secondary" id="download-report" hidden>下载原始 JSON 报告</button></section>
<footer><div class="runtime"><span class="runtime-icon">${icon("cpu")}</span><div><strong id="runtime-title">模型尚未加载</strong><span id="runtime-detail">BGE small zh · 512 维 · 浏览器本地推理</span></div></div><div class="runtime-controls"><label for="backend">推理后端</label><select id="backend"><option value="auto">自动 · WebGPU 优先</option><option value="wasm">兼容模式 · WASM</option><option value="webgpu">WebGPU</option></select><button class="secondary" id="load-model">加载模型</button></div></footer><div class="progress-line"><progress id="progress" max="100" value="0" aria-label="任务进度"></progress><p id="status" role="status">就绪。先加载模型，或直接导入示例开始。</p></div><div id="error" role="alert" hidden></div></main></div>`;
const $ = <T extends HTMLElement = HTMLElement>(s: string) =>
  document.querySelector<T>(s)!;
const engine = new EmbeddingEngine();
let libraries: any[] = [];
let selected = localStorage.getItem("local-lens-library") || "";
let pendingFiles: File[] = [];
let busy = false;
let report: any;
function status(s: string, p?: number) {
  $("#status").textContent = s;
  if (p !== undefined) ($("#progress") as HTMLProgressElement).value = p;
}
function updateRuntime(profile?: Profile) {
  $("#runtime-title").textContent = profile
    ? `${profile.backend.toUpperCase()} · ${profile.dtype === "q8" ? "INT8" : profile.dtype.toUpperCase()}`
    : "模型尚未加载";
  $("#runtime-detail").textContent =
    profile?.reason || "BGE small zh · 512 维 · 浏览器本地推理";
}
async function guard(task: () => Promise<void>) {
  if (busy) return;
  busy = true;
  $("#error").hidden = true;
  document
    .querySelectorAll<
      HTMLButtonElement | HTMLInputElement | HTMLSelectElement
    >("button,input,select")
    .forEach((b) => (b.disabled = true));
  try {
    await task();
  } catch (e) {
    $("#error").textContent = e instanceof Error ? e.message : String(e);
    $("#error").hidden = false;
    status("操作未完成，请检查下方提示。");
  } finally {
    busy = false;
    document
      .querySelectorAll<
        HTMLButtonElement | HTMLInputElement | HTMLSelectElement
      >("button,input,select")
      .forEach((b) => (b.disabled = false));
    $("#import").toggleAttribute("disabled", pendingFiles.length === 0);
    updateRuntime(engine.profile);
  }
}
async function load() {
  const backend = $<HTMLSelectElement>("#backend").value;
  status("正在加载本地模型…", 5);
  await engine.load(
    { backend, dtype: backend === "wasm" ? "q8" : "fp16" },
    (p) => {
      if (p.progress)
        status(`加载 ${p.file || "模型"}…`, Math.min(30, p.progress / 4));
    },
  );
  updateRuntime(engine.profile);
  status("模型已就绪，推理将在当前设备执行。", 100);
}
async function ensure() {
  if (!engine.profile) await load();
}
function clearResults(message: string) {
  $("#results").className = "empty";
  $("#results").replaceChildren();
  $("#result-meta").textContent = message;
  delete $("#result-meta").dataset.queryTiming;
}
async function refresh() {
  libraries = await api("/libraries");
  if (!libraries.some((l) => l.id === selected))
    selected = libraries[0]?.id || "";
  $("#library-select").innerHTML = libraries
    .map(
      (l) =>
        `<option value="${l.id}">${escape(l.name)} · ${l.count} 段</option>`,
    )
    .join("");
  $<HTMLSelectElement>("#library-select").value = selected;
  $("#library-count").textContent = String(libraries.length);
  localStorage.setItem("local-lens-library", selected);
}
async function create(name: string) {
  const l = await api("/libraries", { name });
  selected = l.id;
  await refresh();
  return l;
}
async function importDocuments(documents: { source: string; text: string }[]) {
  await ensure();
  if (!selected) await create("我的知识库");
  const id = selected;
  const chunks: Chunk[] = (
    await Promise.all(documents.map((d) => chunkDocument(d.source, d.text)))
  ).flat();
  if (chunks.length > 500) throw new Error("本次导入超过 500 段，请分批导入。");
  status(`准备向量化 ${chunks.length} 段文本…`, 30);
  const embed = await engine.embed(
    chunks.map((c) => c.text),
    { batchSize: engine.profile?.backend === "wasm" ? 1 : 8 },
    (p) =>
      status(`本地向量化 ${p.done}/${p.total}`, 30 + (50 * p.done) / p.total),
  );
  status("写入 seekdb 并等待索引刷新…", 85);
  const result = await api(`/libraries/${id}/import`, {
    chunks: chunks.map((c, i) => ({ ...c, embedding: embed.embeddings[i] })),
    profile: embed.profile,
  });
  await refresh();
  clearResults("知识库内容已更新，等待查询");
  status(
    `已导入 ${result.imported} 段 · 向量化 ${(embed.embedMs / 1000).toFixed(2)} s · 写入 ${result.writeMs.toFixed(0)} ms · 索引已就绪`,
    100,
  );
}
$("#load-model").onclick = () => guard(load);
$("#backend").onchange = () => guard(load);
$("#create-form").onsubmit = (e) => {
  e.preventDefault();
  guard(async () => {
    await create($<HTMLInputElement>("#library-name").value);
    $<HTMLInputElement>("#library-name").value = "";
    status("知识库已创建。");
    clearResults("等待查询");
  });
};
$("#library-select").onchange = () => {
  selected = $<HTMLSelectElement>("#library-select").value;
  localStorage.setItem("local-lens-library", selected);
  clearResults("已切换知识库，等待查询");
};
$("#files").onchange = () => {
  pendingFiles = Array.from($<HTMLInputElement>("#files").files || []);
  $("#file-list").textContent =
    pendingFiles.map((f) => f.name).join("、") || "尚未选择文件";
  $("#import").toggleAttribute("disabled", !pendingFiles.length);
};
$("#import").onclick = () =>
  guard(async () => {
    const docs = [];
    for (const file of pendingFiles) {
      if (file.size > 300000)
        throw new Error(`${file.name} 超过单文件 300 KB 限制`);
      const bytes = await file.arrayBuffer();
      const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      if (text.includes("\0")) throw new Error("不支持二进制文件");
      docs.push({ source: file.name, text });
    }
    await importDocuments(docs);
    pendingFiles = [];
    $<HTMLInputElement>("#files").value = "";
    $("#file-list").textContent = "导入完成，可继续选择文件";
  });
$("#sample").onclick = () =>
  guard(async () => {
    let sample = libraries.find((l) => l.name === "浏览器 AI 与检索 · 示例");
    if (!sample) sample = await create("浏览器 AI 与检索 · 示例");
    selected = sample.id;
    clearResults("已切换示例知识库，等待导入完成后查询");
    await importDocuments(
      corpus.map((d) => ({ source: d.source, text: d.title + "。" + d.text })),
    );
    $<HTMLInputElement>("#query").value =
      "如何把语义相似度和关键词匹配一起排序？";
  });
async function search() {
  const start = performance.now();
  if (!selected) throw new Error("请先创建知识库并导入文档");
  const modelWasLoaded = Boolean(engine.profile);
  await ensure();
  const modelReadyMs = performance.now() - start;
  const id = selected;
  const query = $<HTMLInputElement>("#query").value;
  status("在本机生成查询向量…", 35);
  const q = await engine.embed([query], { query: true, batchSize: 1 });
  status("seekdb 正在执行混合检索…", 75);
  const found = await api(`/libraries/${id}/search`, {
    query,
    embedding: q.embeddings[0],
    profile: q.profile,
    k: 5,
  });
  if (selected !== id) return;
  $("#results").className = "results";
  $("#results").innerHTML = found.results.length
    ? found.results
        .map(
          (r: any, i: number) =>
            `<article class="result card"><div class="result-top"><span class="result-rank">${String(i + 1).padStart(2, "0")}</span><div><h3>${escape(r.metadata?.source)}</h3><span>第 ${Number(r.metadata?.chunk || 0) + 1} 段 · seekdb 混合检索</span></div><span class="result-score">RRF ${Number(r.score).toFixed(4)}</span></div><p>${escape(r.text)}</p></article>`,
        )
        .join("")
    : '<div class="empty"><h3>没有找到相关内容</h3><p>换一种问法，或检查当前知识库是否已有文档。</p></div>';
  await new Promise<void>((r) => requestAnimationFrame(() => r()));
  const e2e = performance.now() - start;
  $("#result-meta").dataset.queryTiming = JSON.stringify({
    modelWasLoaded,
    modelReadyMs,
    queryEmbedMs: q.embedMs,
    searchMs: found.searchMs,
    endToEndMs: e2e,
  });
  $("#result-meta").textContent =
    `${found.results.length} 条结果 · ${e2e.toFixed(0)} ms`;
  status(
    `${modelWasLoaded ? "" : `模型准备 ${modelReadyMs.toFixed(0)} ms · `}本地查询向量化 ${q.embedMs.toFixed(0)} ms · seekdb ${found.searchMs.toFixed(0)} ms · 端到端 ${e2e.toFixed(0)} ms`,
    100,
  );
}
$("#search-form").onsubmit = (e) => {
  e.preventDefault();
  guard(search);
};
document.querySelectorAll<HTMLButtonElement>("[data-query]").forEach(
  (b) =>
    (b.onclick = () => {
      $<HTMLInputElement>("#query").value = b.dataset.query!;
      guard(search);
    }),
);
document.querySelectorAll<HTMLButtonElement>("[data-view]").forEach(
  (b) =>
    (b.onclick = () => {
      document
        .querySelectorAll("[data-view]")
        .forEach((x) => x.classList.toggle("active", x === b));
      $("#library-view").hidden = b.dataset.view !== "library";
      $("#lab-view").hidden = b.dataset.view !== "lab";
      $("#page-name").textContent =
        b.dataset.view === "library" ? "知识库" : "性能实验";
    }),
);
$("#run-benchmark").onclick = () =>
  guard(async () => {
    status("正在运行实测，请保持此页面打开。", 10);
    report = await benchmark(engine, (s) => {
      $("#benchmark-status").textContent = s;
      status(s);
    });
    $("#benchmark-status").textContent =
      "实验完成。原始数据已保存到项目 artifacts/raw。";
    $("#benchmark-results").innerHTML =
      `<div class="table-wrap"><table><thead><tr><th>配置</th><th>文档 / 秒</th><th>seekdb / ms</th><th>端到端 / ms</th><th>Recall@5</th><th>nDCG@5</th></tr></thead><tbody>${report.summaries.map((s: any) => `<tr><td>${escape(s.name)}</td><td>${s.documentsPerSecond.toFixed(1)}</td><td>${s.searchMs.toFixed(1)}</td><td>${s.endToEndMs.toFixed(1)}</td><td>${s.recallAt5.toFixed(3)}</td><td>${s.ndcgAt5.toFixed(3)}</td></tr>`).join("")}</tbody></table></div>${report.skipped.map((s: any) => `<p class="hint">${escape(s.config.name)} 未运行：${escape(s.error)}</p>`).join("")}`;
    $("#download-report").hidden = false;
    await load();
    await refresh();
    status("实测完成，已恢复当前后端。", 100);
  });
$("#download-report").onclick = () => {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "local-lens-benchmark.json";
  a.click();
  URL.revokeObjectURL(url);
};
(async () => {
  try {
    const health = await api("/health");
    $("#db-badge").textContent = "seekdb 已连接";
    $("#db-badge").title = health.dbVersion;
    await refresh();
  } catch (e) {
    $("#db-badge").textContent = "数据库未连接";
    $("#error").textContent = String(e);
    $("#error").hidden = false;
  }
})();
