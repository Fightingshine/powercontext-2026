export type Profile = {
  model: string;
  revision: string;
  backend: string;
  dtype: string;
  reason?: string;
  loadMs?: number;
};
export type Chunk = {
  id: string;
  source: string;
  index: number;
  text: string;
  embedding?: number[];
};
export class EmbeddingEngine {
  private worker!: Worker;
  private counter = 0;
  private pending = new Map<
    number,
    {
      resolve: (v: any) => void;
      reject: (e: Error) => void;
      progress?: (p: any) => void;
    }
  >();
  profile?: Profile;
  constructor() {
    this.resetWorker();
  }
  private resetWorker() {
    this.worker?.terminate();
    this.worker = new Worker(
      new URL("./embedding.worker.ts", import.meta.url),
      { type: "module" },
    );
    this.worker.onmessage = ({ data }) => {
      const pending = this.pending.get(data.id);
      if (!pending) return;
      if (data.progress) pending.progress?.(data.progress);
      else {
        this.pending.delete(data.id);
        data.error
          ? pending.reject(new Error(data.error))
          : pending.resolve(data.result);
      }
    };
    this.worker.onerror = (event) => {
      for (const p of this.pending.values())
        p.reject(new Error(event.message || "推理线程失败"));
      this.pending.clear();
    };
  }
  private call(
    action: string,
    options: any,
    texts: string[] = [],
    progress?: (p: any) => void,
  ): Promise<any> {
    const id = ++this.counter;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject, progress });
      this.worker.postMessage({ id, action, options, texts });
    });
  }
  async load(options: any = {}, progress?: (p: any) => void) {
    this.profile = undefined;
    this.resetWorker();
    this.profile = await this.call("load", options, [], progress);
    return this.profile!;
  }
  async embed(texts: string[], options: any = {}, progress?: (p: any) => void) {
    return this.call("embed", options, texts, progress);
  }
}
export async function api(
  path: string,
  body?: any,
  method = body ? "POST" : "GET",
): Promise<any> {
  const response = await fetch("/api" + path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await response.json();
  if (!response.ok) throw new Error(json.error || `HTTP ${response.status}`);
  return json;
}
export async function chunkDocument(
  source: string,
  text: string,
): Promise<Chunk[]> {
  if (!text.trim()) throw new Error(`${source} 是空文件`);
  // Character bound stays below the Chinese BERT tokenizer's 512 token window.
  const chunks: Chunk[] = [];
  for (let start = 0, index = 0; start < text.length; start += 360, index++) {
    const content = text.slice(start, start + 420).trim();
    if (!content) continue;
    const hash = await crypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(source + "\0" + index),
    );
    const id = Array.from(new Uint8Array(hash), (b) =>
      b.toString(16).padStart(2, "0"),
    ).join("");
    chunks.push({ id, source, index, text: content });
    if (start + 420 >= text.length) break;
  }
  return chunks;
}
