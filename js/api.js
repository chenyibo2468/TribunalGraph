// GitHub Pages static demo adapter (uses real exported demo_replay.py snapshots)
let cachePromise;

function loadDemoData() {
  if (!cachePromise) {
    cachePromise = fetch("./demo-data.json").then(res => {
      if (!res.ok) throw new Error("无法加载演示数据（HTTP " + res.status + "）");
      return res.json();
    });
  }
  return cachePromise;
}

export const health = async () => (await loadDemoData()).health;
export const corpus = async () => (await loadDemoData()).corpus;
export const history = async () => ({ items: (await loadDemoData()).history });

export async function record(id) {
  const data = await loadDemoData();
  const item = data.history.find(h => h.run_id === id) || data.history[0];
  if (!item) throw new Error("未找到该演示记录。");
  return item;
}

export const stop = async () => ({ status: "stopped" });

export async function upload() {
  throw new Error("在线演示站为只读静态版本；如需上传私有材料并重建本地 RAG 索引，请按 GitHub 仓库 README 本地启动。");
}

export async function download(id) {
  const item = await record(id);
  const blob = new Blob([item.verdict_markdown || ""], { type: "text/markdown;charset=utf-8" });
  const link = document.createElement("a");
  link.download = "tribunal_" + id + ".md";
  link.href = URL.createObjectURL(blob);
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

const sleep = (ms, signal) => new Promise((resolve, reject) => {
  if (signal?.aborted) return reject(new DOMException("Aborted", "AbortError"));
  const timer = setTimeout(resolve, ms);
  signal?.addEventListener("abort", () => {
    clearTimeout(timer);
    reject(new DOMException("Aborted", "AbortError"));
  }, { once: true });
});

export async function stream(payload, signal, onStart, emit) {
  const data = await loadDemoData();
  const isSimple = payload?.pipeline_mode === "simple";
  const events = isSimple ? data.stream_simple : data.stream_deep;
  const runId = isSimple ? "gh-demo-simple" : "gh-demo-deep";
  onStart(runId);
  for (const event of events) {
    await sleep(160, signal);
    emit(event);
  }
}
