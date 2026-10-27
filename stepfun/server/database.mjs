import {
  SeekdbClient,
  Schema,
  VectorIndexConfig,
  FulltextIndexConfig,
} from "seekdb";
import { randomUUID } from "node:crypto";
import { performance } from "node:perf_hooks";
import { MODEL, REVISION, fail } from "./validation.mjs";

// The SDK uses a session variable inside hybridSearch. Serialize complete operations
// so simultaneous libraries cannot overwrite each other's search parameters.
let queue = Promise.resolve();
export function exclusive(operation) {
  const job = queue.then(operation);
  queue = job.catch(() => {});
  return job;
}
const config = {
  host: process.env.SEEKDB_HOST || "127.0.0.1",
  port: Number(process.env.SEEKDB_PORT || 28813),
  user: process.env.SEEKDB_USER || "root",
  password: process.env.SEEKDB_PASSWORD || "",
  database: process.env.SEEKDB_DATABASE || "stepfun_local_lens",
};
if (!/^[a-zA-Z0-9_]+$/.test(config.database))
  throw new Error("Invalid database name");
let client;
export async function connect() {
  const admin = new SeekdbClient({ ...config, database: "test" });
  await admin.execute(`CREATE DATABASE IF NOT EXISTS \`${config.database}\``);
  await admin.close();
  client = new SeekdbClient(config);
  await client.execute(
    "CREATE TABLE IF NOT EXISTS sf_libraries (id VARCHAR(32) PRIMARY KEY, name VARCHAR(100) NOT NULL, model_revision VARCHAR(80) NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
  );
  const rows = await client.execute("SELECT VERSION() AS version");
  return rows[0].version;
}
async function collection(id) {
  const rows = await client.execute(
    "SELECT id FROM sf_libraries WHERE id = ?",
    [id],
  );
  if (!rows.length) fail("知识库不存在", 404);
  return client.getCollection({ name: `sf_${id}`, embeddingFunction: null });
}
export async function list() {
  const rows = await client.execute(
    "SELECT id, name, created_at FROM sf_libraries ORDER BY created_at, id",
  );
  return Promise.all(
    rows.map(async (row) => ({
      ...row,
      count: Number(await (await collection(row.id)).count()),
    })),
  );
}
export async function create(name) {
  const id = randomUUID().replaceAll("-", "");
  await client.createCollection({
    name: `sf_${id}`,
    schema: new Schema({
      fulltextIndex: new FulltextIndexConfig("ngram", { ngram_token_size: 2 }),
      vectorIndex: new VectorIndexConfig({
        hnsw: { dimension: 512, distance: "cosine" },
        embeddingFunction: null,
      }),
    }),
  });
  await client.execute(
    "INSERT INTO sf_libraries (id, name, model_revision) VALUES (?, ?, ?)",
    [id, name, REVISION],
  );
  return { id, name, count: 0 };
}
export async function importChunks(id, chunks, profile) {
  const c = await collection(id);
  const start = performance.now();
  const sources = [...new Set(chunks.map((x) => x.source))];
  // Collect previous ids before overwrite; remove surplus chunks on same-file reimport.
  const old = await c.get({
    where: { $or: sources.map((source) => ({ source: { $eq: source } })) },
    include: ["metadatas"],
  });
  await c.upsert({
    ids: chunks.map((x) => x.id),
    documents: chunks.map((x) => x.text),
    embeddings: chunks.map((x) => x.embedding),
    metadatas: chunks.map((x) => ({
      source: x.source,
      chunk: x.index,
      model: MODEL,
      revision: REVISION,
      dtype: profile.dtype,
      backend: profile.backend,
    })),
  });
  const keep = new Set(chunks.map((x) => x.id));
  const obsolete = old.ids.filter((x) => !keep.has(x));
  if (obsolete.length) await c.delete({ ids: obsolete });
  const writeMs = performance.now() - start;
  const refreshStart = performance.now();
  await c.refresh_index();
  // Readiness is checked through the indexed search path, not just a row count.
  const deadline = performance.now() + 30000;
  const last = chunks.at(-1);
  let visible = false;
  while (performance.now() < deadline) {
    const found = await c.query({
      queryEmbeddings: [last.embedding],
      nResults: 1,
      where: {
        $and: [
          { source: { $eq: last.source } },
          { chunk: { $eq: last.index } },
        ],
      },
      include: ["metadatas"],
    });
    if (found.ids[0].includes(last.id)) {
      visible = true;
      break;
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  if (!visible) fail("写入完成，但索引尚未就绪；请稍后重试导入", 503);
  return {
    imported: chunks.length,
    count: Number(await c.count()),
    writeMs,
    refreshMs: performance.now() - refreshStart,
    ready: true,
  };
}
export async function search(id, query, embedding, k) {
  const c = await collection(id);
  const start = performance.now();
  const results = await c.hybridSearch({
    query: { whereDocument: { $contains: query } },
    knn: { queryEmbeddings: [embedding], k: Math.max(20, k) },
    rank: { rrf: { rankWindowSize: 50, rankConstant: 60 } },
    nResults: k,
    include: ["documents", "metadatas"],
  });
  return {
    results: results.ids[0].map((id, i) => ({
      id,
      text: results.documents?.[0]?.[i] || "",
      metadata: results.metadatas?.[0]?.[i],
      score: results.distances?.[0]?.[i],
    })),
    searchMs: performance.now() - start,
    engine: "seekdb DBMS_HYBRID_SEARCH / RRF",
  };
}
export async function remove(id) {
  await collection(id);
  await client.deleteCollection(`sf_${id}`);
  await client.execute("DELETE FROM sf_libraries WHERE id = ?", [id]);
}
export async function close() {
  if (client) await client.close();
}
