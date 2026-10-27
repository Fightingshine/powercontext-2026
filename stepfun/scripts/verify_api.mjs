// Tests storage semantics with synthetic vectors. Browser inference is verified separately.
import assert from "node:assert/strict";
import { writeFile, mkdir } from "node:fs/promises";
const base = "http://127.0.0.1:8790/api";
const profile = {
  model: "Xenova/bge-small-zh-v1.5",
  revision: "75c43b069aac4d136ba6bc1122f995fedcfd2781",
  dtype: "q8",
  backend: "wasm",
};
const vector = Array.from({ length: 512 }, (_, i) => (i === 0 ? 1 : 0));
const results = [];
const libraries = [];
async function request(
  path,
  body,
  method = body ? "POST" : "GET",
  expected = 200,
) {
  const r = await fetch(base + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const d = await r.json();
  assert.equal(r.status, expected, JSON.stringify(d));
  return d;
}
async function check(name, fn) {
  await fn();
  results.push({ name, pass: true });
  console.log("PASS", name);
}
const row = (id, source = "验收.txt", index = 0) => ({
  id,
  source,
  index,
  text: `原生混合检索验收 关键词 ${id}`,
  embedding: vector,
});
try {
  const a = await request("/libraries", { name: "API 验收 A" });
  const b = await request("/libraries", { name: "API 验收 B" });
  libraries.push(a.id, b.id);
  await check("incremental import and refreshed index visibility", async () => {
    const r = await request(`/libraries/${a.id}/import`, {
      chunks: [row("a")],
      profile,
    });
    assert.equal(r.count, 1);
    assert.equal(r.ready, true);
  });
  await check(
    "database native hybrid search returns stored original",
    async () => {
      const r = await request(`/libraries/${a.id}/search`, {
        query: "混合检索",
        embedding: vector,
        profile,
      });
      assert.equal(r.results[0].id, "a");
      assert.equal(r.results[0].text, row("a").text);
    },
  );
  await check("identical reimport is idempotent", async () => {
    const r = await request(`/libraries/${a.id}/import`, {
      chunks: [row("a")],
      profile,
    });
    assert.equal(r.count, 1);
  });
  await check("continuous imports preserve independent files", async () => {
    const r = await request(`/libraries/${a.id}/import`, {
      chunks: [row("b", "新增.txt")],
      profile,
    });
    assert.equal(r.count, 2);
  });
  await check("same filename replacement removes obsolete chunks", async () => {
    await request(`/libraries/${a.id}/import`, {
      chunks: [row("a"), row("a2", "验收.txt", 1)],
      profile,
    });
    const r = await request(`/libraries/${a.id}/import`, {
      chunks: [row("a")],
      profile,
    });
    assert.equal(r.count, 2);
  });
  await check("collections are isolated", async () => {
    const r = await request(`/libraries/${b.id}/search`, {
      query: "混合检索",
      embedding: vector,
      profile,
    });
    assert.equal(r.results.length, 0);
  });
  await check("malformed batch fails before any write", async () => {
    await request(
      `/libraries/${a.id}/import`,
      {
        chunks: [
          row("good", "bad.txt"),
          { ...row("bad", "bad.txt"), embedding: [0] },
        ],
        profile,
      },
      "POST",
      400,
    );
    const list = await request("/libraries");
    assert.equal(list.find((x) => x.id === a.id).count, 2);
  });
  await check("wrong model version rejected", async () => {
    await request(
      `/libraries/${a.id}/search`,
      {
        query: "测试",
        embedding: vector,
        profile: { ...profile, revision: "main" },
      },
      "POST",
      400,
    );
  });
  await check("unknown collection rejected", async () => {
    await request(
      `/libraries/${"f".repeat(32)}/search`,
      { query: "测试", embedding: vector, profile },
      "POST",
      404,
    );
  });
  await check("cross-origin mutation rejected", async () => {
    const r = await fetch(base + "/libraries", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Origin: "https://evil.example",
      },
      body: JSON.stringify({ name: "不应创建" }),
    });
    assert.equal(r.status, 403);
  });
  await check("identical vectors beyond top-k remain importable", async () => {
    const duplicateChunks = Array.from({ length: 14 }, (_, i) =>
      row("duplicate-" + String(i).padStart(3, "0"), "重复向量.txt", i),
    );
    const r = await request(`/libraries/${a.id}/import`, {
      chunks: duplicateChunks,
      profile,
    });
    assert.equal(r.ready, true);
    assert.equal(r.count, 16);
  });
} finally {
  for (const id of libraries)
    await request("/libraries/" + id, undefined, "DELETE");
}
await mkdir("artifacts", { recursive: true });
await writeFile(
  "artifacts/api-verification.json",
  JSON.stringify(
    { date: new Date().toISOString(), syntheticVectors: true, results },
    null,
    2,
  ) + "\n",
);
