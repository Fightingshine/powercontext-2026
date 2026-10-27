export const MODEL = "Xenova/bge-small-zh-v1.5";
export const REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781";
export const DIMENSION = 512;
export function fail(message, status = 400) {
  throw Object.assign(new Error(message), { status });
}
export function libraryId(value) {
  if (typeof value !== "string" || !/^[a-f0-9]{32}$/.test(value))
    fail("知识库 ID 无效");
  return value;
}
export function text(value, name, max = 2000) {
  if (typeof value !== "string" || !value.trim() || value.length > max)
    fail(`${name}须为 1–${max} 个字符`);
  return value;
}
export function vector(value) {
  if (
    !Array.isArray(value) ||
    value.length !== DIMENSION ||
    value.some((x) => typeof x !== "number" || !Number.isFinite(x))
  )
    fail("向量必须包含 512 个有限数值");
  const norm = Math.sqrt(value.reduce((a, x) => a + x * x, 0));
  if (Math.abs(norm - 1) > 0.03) fail("向量必须经过 L2 归一化");
  return value;
}
export function profile(value) {
  if (
    !value ||
    value.model !== MODEL ||
    value.revision !== REVISION ||
    !["fp32", "fp16", "q8"].includes(value.dtype)
  )
    fail("模型版本或精度不匹配");
  if (!["webgpu", "wasm"].includes(value.backend)) fail("推理后端无效");
  return value;
}
export function chunks(value) {
  if (!Array.isArray(value) || !value.length || value.length > 500)
    fail("每次导入须包含 1–500 个分块");
  const ids = new Set();
  for (const row of value) {
    text(row.id, "分块 ID", 80);
    text(row.source, "文件名", 200);
    text(row.text, "分块文本", 500);
    if (!Number.isSafeInteger(row.index) || row.index < 0) fail("分块序号无效");
    if (ids.has(row.id)) fail("请求中有重复分块 ID");
    ids.add(row.id);
    vector(row.embedding);
  }
  return value;
}
