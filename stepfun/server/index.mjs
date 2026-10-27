import express from "express";
import path from "node:path";
import { fileURLToPath } from "node:url";
import fs from "node:fs/promises";
import * as db from "./database.mjs";
import * as v from "./validation.mjs";
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const app = express();
app.disable("x-powered-by");
app.use((req, res, next) => {
  const origin = req.headers.origin;
  if (origin && origin !== `http://${req.headers.host}`)
    return res.status(403).json({ error: "仅允许同源本地访问" });
  res.set("X-Content-Type-Options", "nosniff");
  next();
});
app.use(express.json({ limit: "16mb" }));
let dbVersion = await db.connect();
const api = (fn) => async (req, res, next) => {
  try {
    res.json(await db.exclusive(() => fn(req)));
  } catch (e) {
    next(e);
  }
};
app.get(
  "/api/health",
  api(async () => ({
    ok: true,
    testMode:
      process.env.STEPFUN_TEST_BLOCK_FP16 === "1" ? "fp16-load-failure" : null,
    dbVersion,
    model: v.MODEL,
    revision: v.REVISION,
  })),
);
app.get("/api/model-manifest", async (req, res, next) => {
  try {
    res
      .type("json")
      .send(await fs.readFile(path.join(root, "model-manifest.json"), "utf8"));
  } catch (e) {
    next(e);
  }
});
app.get(
  "/api/libraries",
  api(() => db.list()),
);
app.post(
  "/api/libraries",
  api((req) => db.create(v.text(req.body.name, "知识库名称", 80).trim())),
);
app.post(
  "/api/libraries/:id/import",
  api((req) =>
    db.importChunks(
      v.libraryId(req.params.id),
      v.chunks(req.body.chunks),
      v.profile(req.body.profile),
    ),
  ),
);
app.post(
  "/api/libraries/:id/search",
  api((req) => {
    v.profile(req.body.profile);
    const k = req.body.k ?? 5;
    if (!Number.isInteger(k) || k < 1 || k > 20)
      v.fail("结果数量须在 1–20 之间");
    return db.search(
      v.libraryId(req.params.id),
      v.text(req.body.query, "查询", 300),
      v.vector(req.body.embedding),
      k,
    );
  }),
);
app.delete(
  "/api/libraries/:id",
  api(async (req) => {
    await db.remove(v.libraryId(req.params.id));
    return { ok: true };
  }),
);
// Receives measurements only; inference never runs in Node.
app.post("/api/reports", async (req, res, next) => {
  try {
    if (!Array.isArray(req.body.runs)) v.fail("报告缺少 runs");
    await fs.mkdir(path.join(root, "artifacts/raw"), { recursive: true });
    const name = `browser-${Date.now()}.json`;
    await fs.writeFile(
      path.join(root, "artifacts/raw", name),
      JSON.stringify(req.body, null, 2),
    );
    res.json({ saved: name });
  } catch (e) {
    next(e);
  }
});
app.use("/ort", express.static(path.join(root, "public/ort")));
if (process.env.STEPFUN_TEST_BLOCK_FP16 === "1")
  app.use("/models/" + v.REVISION, (req, res, next) =>
    req.path.endsWith("/model_fp16.onnx")
      ? res.status(503).send("QA: deliberate WebGPU model load failure")
      : next(),
  );
app.use(
  "/models/" + v.REVISION,
  express.static(path.join(root, "public/models"), { fallthrough: false }),
);
app.use("/models", (req, res) =>
  res
    .status(404)
    .json({ error: "固定版本模型资源不存在，请先运行 npm run models" }),
);
if (process.argv.includes("--dev")) {
  const { createServer } = await import("vite");
  const vite = await createServer({
    root,
    server: { middlewareMode: true },
    appType: "spa",
  });
  app.use(vite.middlewares);
} else {
  app.use(express.static(path.join(root, "dist")));
  app.get("/{*path}", (req, res) =>
    res.sendFile(path.join(root, "dist/index.html")),
  );
}
app.use((err, req, res, next) => {
  console.error(err.message);
  res
    .status(err.status || 500)
    .json({
      error: err.status ? err.message : "数据库或服务异常：" + err.message,
    });
});
const port = Number(process.env.PORT || 8790);
const server = app.listen(port, "127.0.0.1", () =>
  console.log(`Local Lens http://127.0.0.1:${port} — seekdb ${dbVersion}`),
);
process.on("SIGINT", () =>
  server.close(async () => {
    await db.close();
    process.exit(0);
  }),
);
process.on("SIGTERM", () =>
  server.close(async () => {
    await db.close();
    process.exit(0);
  }),
);
