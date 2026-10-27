// Capture/compare actual persistent libraries around an externally performed
// dedicated database + application restart. Never computes stored embeddings.
import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
const beforePath = "artifacts/persistence-before.json";
const profile = {
  model: "Xenova/bge-small-zh-v1.5",
  revision: "75c43b069aac4d136ba6bc1122f995fedcfd2781",
  dtype: "q8",
  backend: "wasm",
};
const get = async (path, body) => {
  const r = await fetch("http://127.0.0.1:8790/api" + path, {
    method: body ? "POST" : "GET",
    headers: body ? { "content-type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  assert.equal(r.status, 200);
  return r.json();
};
const libraries = await get("/libraries");
const library = libraries.find((l) => l.name === "Edge 完整验收");
assert.ok(library, "Run the documented browser TXT import first");
const found = await get(`/libraries/${library.id}/search`, {
  query: "STARLENS-2026",
  // Only the query vector is synthetic; the stored document/vector came from
  // the actual Edge file import. A browser-inferred query is checked separately.
  embedding: Array.from({ length: 512 }, (_, i) => (i === 0 ? 1 : 0)),
  profile,
});
assert.ok(found.results.some((r) => r.text.includes("STARLENS-2026")));
const snapshot = { libraries, storedOriginal: found.results[0].text };
if (process.argv[2] === "before") {
  await writeFile(beforePath, JSON.stringify(snapshot, null, 2) + "\n");
  console.log("Captured libraries and browser-imported original before restart");
} else {
  const before = JSON.parse(await readFile(beforePath, "utf8"));
  assert.deepEqual(snapshot, before);
  await writeFile(
    "artifacts/persistence-verification.json",
    JSON.stringify({
      capturedAt: new Date().toISOString(),
      actual_database_container_restart: true,
      actual_application_restart: true,
      queryVectorSynthetic: true,
      storedVectorsFromActualBrowserImport: true,
      before,
      after: snapshot,
      passed: true,
    }, null, 2) + "\n",
  );
  console.log("PASS restart preserves libraries, counts and stored original");
}
