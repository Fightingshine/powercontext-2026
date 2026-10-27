import test from "node:test";
import assert from "node:assert/strict";
import {
  vector,
  chunks,
  profile,
  libraryId,
  MODEL,
  REVISION,
} from "../server/validation.mjs";
const good = () => Array.from({ length: 512 }, (_, i) => (i === 0 ? 1 : 0));
test("rejects malformed, nonfinite, and non-normalized vectors", () => {
  for (const value of [
    [],
    Array(512).fill(0),
    Array(512).fill(NaN),
    [...good().slice(0, 511), Infinity],
  ])
    assert.throws(() => vector(value));
  assert.deepEqual(vector(good()), good());
});
test("requires exact pinned model, supported precision and actual backend", () => {
  const p = { model: MODEL, revision: REVISION, dtype: "q8", backend: "wasm" };
  assert.equal(profile(p), p);
  for (const bad of [
    { ...p, model: "cloud" },
    { ...p, revision: "main" },
    { ...p, backend: "auto" },
    { ...p, dtype: "q4" },
  ])
    assert.throws(() => profile(bad));
});
test("validates every chunk before accepting a request", () => {
  const row = {
    id: "a",
    source: "中文.txt",
    index: 0,
    text: "知识库测试",
    embedding: good(),
  };
  assert.equal(chunks([row]).length, 1);
  for (const rows of [
    [],
    [row, row],
    [row, { ...row, id: "b", embedding: [] }],
    [{ ...row, index: -1 }],
  ])
    assert.throws(() => chunks(rows));
});
test("library identifiers cannot alter SQL or point at arbitrary tables", () => {
  assert.equal(libraryId("a".repeat(32)), "a".repeat(32));
  for (const id of ["test", "'; DROP TABLE sf_libraries", "a".repeat(33), null])
    assert.throws(() => libraryId(id));
});
