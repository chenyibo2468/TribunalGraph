import * as api from "./api.js";
import { seatName, phases } from "./graph-canvas.js";

export function el(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text != null) element.textContent = text;
  return element;
}

export function icon(id) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", "#" + id);
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

const results = { verified: "已证实", disputed: "存疑", unverified: "未证实" };
const sources = { rag: "本地档案", mcp: "MCP 算力凭证", web: "公开网页" };
const actions = {
  agent_started: "任务", agent_thought: "思考", tool_start: "工具调用",
  tool_end: "工具返回", agent_compressed: "压缩笔记",
};

export function verification(summary) {
  const wrap = el("div", "verification");
  if (!summary) {
    wrap.append(el("p", "muted", "暂未收到核验结果。推演进入证据核验后，可在此查看统计。"));
    return wrap;
  }
  const total = summary.total_claims;
  const rate = total ? Math.round(100*summary.verified/total) + "%" : "—";
  const label = el("div", "check-title", "声明核验通过率");
  label.append(el("strong", "mono", rate));
  const meter = el("div", "meter");
  const counts = el("div", "counts");
  for (const [key, name] of Object.entries(results)) {
    const bar = el("i", key);
    bar.style.width = (total ? 100*summary[key]/total : 0) + "%";
    const count = el("span", key, name);
    count.append(el("b", "mono", summary[key]));
    counts.append(count);
    meter.append(bar);
  }
  wrap.append(label, meter, counts);
  if (summary.checks.length) {
    const list = el("details", "checks");
    list.append(el("summary", "", "逐条核验意见"));
    for (const check of summary.checks) {
      const item = el("div", "check");
      item.append(el("b", check.status, results[check.status]), " " + check.claim,
        el("p", "muted", check.note), el("small", "mono", check.evidence_ref));
      list.append(item);
    }
    wrap.append(list);
  }
  return wrap;
}

function formatted(value) {
  if (typeof value === "string") {
    try { value = JSON.parse(value); } catch { return value; }
  }
  return JSON.stringify(value, null, 2);
}

export function evidence(item, number, summary) {
  const card = el("article", "evidence");
  const head = el("div", "evidence-head");
  head.append(el("span", "mono", "[E-" + String(number).padStart(2, "0") + "]"),
    el("span", "stamp", sources[item.source_type]));
  card.append(head, el("h3", "", item.title));
  if (item.source_type === "mcp") card.append(el("pre", "", formatted(item.snippet)));
  else card.append(el("p", "", item.snippet));
  const ref = el("span", "mono", item.ref);
  if (item.source_type === "web" && /^https?:\/\//i.test(item.ref)) {
    const a = el("a", "", item.ref);
    a.href = item.ref;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    ref.replaceChildren(a);
  }
  const checks = summary?.checks.filter(c => c.evidence_ref === item.ref) || [];
  const statuses = [...new Set(checks.map(c => results[c.status]))];
  const score = (item.source_type === "rag" ? "RRF " : "得分 ") + item.score;
  card.append(ref, el("footer", "mono", score + " · " + (statuses.join(" / ") || "无对应声明")));
  return card;
}

function step(event, raw, startTime) {
  const row = el("details", "step");
  const summary = el("summary");
  const detail = event.detail;
  const meta = el("div", "meta mono");
  const elapsed = (Date.parse(event.timestamp) - startTime) / 1000;
  const time = el("time", "", "+" + elapsed.toFixed(2) + " s");
  time.title = event.timestamp;
  time.dateTime = event.timestamp;
  meta.append(el("span", "", "#" + event.seq),
    el("b", "", raw ? event.type : actions[event.type] || event.title), time, icon("up"));
  const title = raw ? event.node + " · " + event.title : event.summary;
  summary.append(meta, el("span", "excerpt", title));
  row.append(summary);
  // Format large payloads lazily. An incoming event never recreates an open row.
  row.addEventListener("toggle", () => {
    if (!row.open || row.childElementCount > 1) return;
    if (raw) row.append(el("pre", "", formatted(event)));
    else if (event.type === "agent_compressed") row.append(el("p", "brief", detail.brief));
    else if (event.type === "tool_end") {
      row.append(el("small", "mono", (detail.ok ? "成功" : "失败") + " · " + detail.duration_ms + " ms"),
        el("pre", "", formatted(detail.result ?? detail.preview)));
    } else row.append(el("pre", "", formatted(detail)));
  });
  return row;
}

function relatedItems(run, id) {
  const calls = run.nodes[id].events.filter(event => event.type === "tool_end" && event.detail.ok);
  const items = run.verdict?.evidence_items || [];
  return items.map((item,i) => [item, item.number ?? i+1]).filter(([item]) =>
    id === "verifier" || id === "judge" || calls.some(({detail}) =>
      detail.source === item.source_type && (detail.tool === item.ref ||
        detail.result?.chunk_id === item.ref || detail.preview?.includes("[" + item.ref + "]"))));
}

async function library(body) {
  const zone = el("button", "dropzone");
  zone.append(icon("upload"), el("b", "", "上传私有材料"),
    el("span", "muted", "拖拽或选择 .md / .txt 文件 · UTF-8 · 最大 2 MB"),
    el("small", "muted", "上传后立即更新索引，同名档案将被替换。"));
  const input = el("input");
  input.type = "file";
  input.accept = ".md,.txt";
  input.hidden = true;
  const status = el("p", "feedback", "正在读取档案…");
  status.setAttribute("role", "status");
  const list = el("div");
  body.append(zone, input, status, list);
  function render(data) {
    list.replaceChildren(el("h3", "mono", data.doc_count + " 份文档 · " + data.chunk_count + " 个分块"));
    if (!data.documents.length) list.append(el("p", "muted", "尚未索引文档，请上传第一份私有材料。"));
    for (const doc of data.documents) {
      const entry = el("div", "document");
      const file = el("small", "mono", doc.source_path.split(/[\\/]/).pop());
      file.title = doc.source_path;
      entry.append(icon("page"), el("b", "", doc.title), el("span", "mono", doc.chunk_count + " 块"), file);
      list.append(entry);
    }
  }
  async function send(file) {
    if (!file || zone.disabled) return;
    input.value = "";
    if (!/\.(txt|md)$/i.test(file.name)) {
      status.textContent = "文件格式不支持，请选择 .md 或 .txt 文档。";
      return;
    }
    if (file.size > 2*1024*1024) {
      status.textContent = "文档过大，请拆分为 2 MB 以内的文件。";
      return;
    }
    zone.disabled = true;
    status.textContent = "正在更新索引…";
    try {
      const data = await api.upload(file);
      render(data);
      status.textContent = data.filename + " 已加入私有档案库。";
    } catch (error) {
      status.textContent = "上传失败，" + error.message + " 请检查后重新上传。";
    } finally {
      zone.disabled = false;
    }
  }
  zone.onclick = () => input.click();
  input.onchange = () => send(input.files[0]);
  zone.ondragover = event => {
    event.preventDefault();
    zone.classList.add("drag");
  };
  zone.ondragleave = () => zone.classList.remove("drag");
  zone.ondrop = event => {
    event.preventDefault();
    zone.classList.remove("drag");
    if (event.dataTransfer.files.length !== 1) status.textContent = "请每次拖入一份文档。";
    else send(event.dataTransfer.files[0]);
  };
  zone.disabled = true;
  try {
    render(await api.corpus());
    status.textContent = "";
  } catch (error) {
    status.textContent = "无法读取档案，请检查连接后重新打开。 " + error.message;
  } finally {
    zone.disabled = false;
  }
}

export function createDrawer(getRun) {
  const drawer = document.querySelector("#detail-drawer");
  const shade = document.querySelector("#shade");
  const title = drawer.querySelector("h2");
  const closeButton = drawer.querySelector("header button");
  const body = drawer.querySelector(".drawer-body");
  const background = document.querySelectorAll(".masthead, main, .dock, #notice");
  let selected, previous, timeline, panel, cards, shown, lastRun, lastSummary;
  function refresh() {
    if (!selected || selected === "library") return;
    const run = getRun();
    const raw = selected === "events";
    const node = run.nodes[selected];
    const events = raw ? run.events : node.events;
    const follow = body.scrollTop + body.clientHeight >= body.scrollHeight-60;
    if (run !== lastRun) {
      lastRun = run;
      lastSummary = undefined;
      shown = 0;
      timeline.replaceChildren();
      cards.replaceChildren();
    }
    title.textContent = raw ? "事件流" : seatName(selected, run.resolved_mode === "simple");
    if (raw || selected === "verifier") {
      if (lastSummary !== run.verification) {
        lastSummary = run.verification;
        panel.replaceChildren(verification(lastSummary));
      }
    } else panel.textContent = phases[node.phase] + "　工具 " + node.calls + " · " + node.tokens.toLocaleString() + " Token";
    if (!events.length) {
      timeline.replaceChildren(el("p", "muted", node?.phase === "skipped"
        ? "本次路径未启用该节点。可查看事件流，或选择深度法庭重新推演。"
        : "还没有执行记录。启动推演后，可在这里展开查看每一步。"));
      return;
    }
    const followLive = raw && follow && shown < events.length && (shown > 0 || run.status === "running");
    if (!shown) timeline.replaceChildren();
    const start = Date.parse(run.events[0].timestamp);
    for (; shown < events.length; shown++) timeline.append(step(events[shown],raw,start));
    if (!raw && run.verdict && !cards.childElementCount) {
      for (const [item, n] of relatedItems(run, selected)) cards.append(evidence(item,n,run.verification));
    }
    if (followLive) body.scrollTop = body.scrollHeight;
  }
  function open(id) {
    selected = id;
    previous = document.activeElement;
    lastRun = null;
    body.replaceChildren();
    body.scrollTop = 0;
    if (id === "library") {
      title.textContent = "私有档案库";
      const section = el("section");
      body.append(section);
      library(section);
    } else {
      panel = el("div", "drawer-summary mono");
      timeline = el("div", "timeline");
      cards = el("div");
      body.append(panel, timeline, cards);
      refresh();
    }
    background.forEach(item => { item.inert = true; });
    drawer.inert = false;
    document.body.classList.add("drawer-open");
    closeButton.focus({ preventScroll: true });
  }
  function close() {
    if (!selected) return;
    selected = null;
    lastRun = lastSummary = null;
    document.body.classList.remove("drawer-open");
    drawer.inert = true;
    background.forEach(item => { item.inert = false; });
    previous?.focus({ preventScroll: true });
  }
  closeButton.onclick = shade.onclick = close;
  document.addEventListener("keydown", event => {
    if (event.key === "Escape") close();
  });
  return { open, refresh };
}
