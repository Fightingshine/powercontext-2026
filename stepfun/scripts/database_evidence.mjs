import { SeekdbClient } from "seekdb";
import { writeFile } from "node:fs/promises";
import assert from "node:assert/strict";
const client = new SeekdbClient({
  host: process.env.SEEKDB_HOST,
  port: Number(process.env.SEEKDB_PORT),
  user: process.env.SEEKDB_USER,
  password: process.env.SEEKDB_PASSWORD,
  database: process.env.SEEKDB_DATABASE,
});
try {
  const libraries = await client.execute("SELECT * FROM sf_libraries");
  const lib = libraries.find((x) => x.name === "浏览器 AI 与检索 · 示例");
  const c = await client.getCollection({
    name: "sf_" + lib.id,
    embeddingFunction: null,
  });
  const table = "c$v2$" + c.collectionId;
  const vector = Array.from({ length: 512 }, (_, i) => (i === 0 ? 1 : 0));
  await c.hybridSearch({
    query: { whereDocument: { $contains: "混合检索" } },
    knn: { queryEmbeddings: [vector] },
    rank: { rrf: { rankWindowSize: 50, rankConstant: 60 } },
    nResults: 5,
  });
  const parameters = await client.execute("SELECT @search_parm AS parameters");
  const generated = await client.execute(
    "SELECT DBMS_HYBRID_SEARCH.GET_SQL(?, @search_parm) AS query_sql FROM dual",
    [table],
  );
  const sql = generated[0].query_sql.trim().replace(/^['"]|['"]$/g, "");
  // seekdb@1.4.0's execute() discards rows for commands beginning EXPLAIN.
  // DESC is the database's EXPLAIN alias and is recognized as row-returning.
  const plan = await client.execute("DESC " + sql);
  assert.ok(plan?.length, "The database must return an actual execution plan");
  const schema = await client.execute("SHOW CREATE TABLE `" + table + "`");
  await writeFile(
    "artifacts/database-native-hybrid.json",
    JSON.stringify(
      {
        capturedAt: new Date().toISOString(),
        sdk: "seekdb@1.4.0",
        syntheticVectorForPlanOnly: true,
        planStatement: "DESC (EXPLAIN alias)",
        parameters,
        sql,
        plan,
        schema,
      },
      null,
      2,
    ) + "\n",
  );
  console.log("Captured real native hybrid SQL, EXPLAIN and indexed schema.");
} finally {
  await client.close();
}
