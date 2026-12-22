async function request(path, init) {
  const response = await fetch(path, init);
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({}));
    const message = Array.isArray(detail) ? detail.map(item => item.msg).join("，") : detail;
    throw new Error(message || "服务请求失败（HTTP " + response.status + "），请稍后重试。");
  }
  return response;
}

const json = async (path, init) => (await request(path, init)).json();
export const health = () => json("/api/health");
export const corpus = () => json("/api/corpus");
export const history = () => json("/api/history");
export const record = id => json("/api/history/" + encodeURIComponent(id));
export const stop = id => json("/api/tribunal/stop/" + encodeURIComponent(id), {
  method: "POST", signal: AbortSignal.timeout(5000),
});

export function upload(file) {
  const body = new FormData();
  body.set("file", file);
  return json("/api/corpus/upload", { method: "POST", body });
}

export async function download(id) {
  const response = await request("/api/export/" + encodeURIComponent(id), { method: "POST" });
  const link = document.createElement("a");
  link.download = "tribunal_" + id + ".md";
  link.href = URL.createObjectURL(await response.blob());
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}

function parseFrame(frame, emit) {
  const data = frame.split(/\r?\n/)
    .filter(line => line.startsWith("data:"))
    .map(line => line.slice(5).trimStart()).join("\n");
  if (data) emit(JSON.parse(data));
}

export async function stream(payload, signal, onStart, emit) {
  const response = await request("/api/tribunal/stream", {
    method: "POST", signal, body: JSON.stringify(payload),
    headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
  });
  onStart(response.headers.get("X-Tribunal-Run-Id"));
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let pending = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      pending += decoder.decode(value, { stream: !done });
      // Keep a partial CRLF and any incomplete UTF-8 character across reads.
      const frames = pending.split(/\r?\n\r?\n/);
      pending = frames.pop();
      frames.forEach(frame => parseFrame(frame, emit));
      if (done) {
        parseFrame(pending, emit);
        return;
      }
    }
  } finally {
    reader.releaseLock();
  }
}
