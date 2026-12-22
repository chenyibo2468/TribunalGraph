import * as api from "./api.js";
import { createGraph, seatIds } from "./graph-canvas.js";
import { createDrawer, el, icon, verification, evidence } from "./drawer.js";

const $ = selector => document.querySelector(selector);
const all = selector => document.querySelectorAll(selector);
const examples = {
  offer: "结合我的个人私有档案，一线大厂 AI 应用岗与垂类 AI 独角兽之间该如何抉择？",
  startup: "智剪 SaaS 能否在 16 周、35,000 元预算内上线并获取 500 名付费用户？",
  research: "结合我的算力与经费备忘录，硕士毕业课题应选 70B 模型微调还是轻量级对抗式多智能体事实验证框架？",
};
const modes = { auto: "自动路由", simple: "快速单兵", deep: "深度法庭" };
const statuses = {
  idle: "等待推演", running: "推演进行中", completed: "裁决已生成",
  clarification: "待补充约束", stopped: "已中止", error: "推演失败",
};
const tokenSum = tokens => tokens.input + tokens.output;
const demoLabel = $("#demo-badge").textContent;
const question = $("#question");
const reduced = matchMedia("(prefers-reduced-motion: reduce)");

function newRun(request = {}) {
  const nodes = Object.fromEntries(seatIds.map(id => [id, { calls: 0, tokens: 0, phase: "idle", events: [] }]));
  return { request, nodes, status: "idle", run_id: null, events: [], verification: null, verdict: null };
}

const state = {
  config: {
    pipeline_mode: "auto", demo_mode: false, max_concurrent: 3, max_rounds: 2,
    use_rag: true, use_mcp: true, use_web: true, enabled_skills: [],
  },
  view: "sandbox", run: newRun(), controller: null, stopping: false,
  restoring: false, health: null, draft: "",
};
const busy = () => Boolean(state.controller || state.restoring);
const drawer = createDrawer(() => state.run);
const paint = createGraph($("#graph"), drawer.open, () => state.run);

let noticeTimer;
function notice(message, timeout = 0) {
  clearTimeout(noticeTimer);
  $("#notice span").textContent = message;
  $("#notice").hidden = !message;
  if (timeout) noticeTimer = setTimeout(() => notice(""), timeout);
}
$("#notice button").onclick = () => notice("");
function problem(message) {
  $("#problem").textContent = message;
  $("#problem").hidden = !message;
}

function moveIndicator(button = $("nav [aria-current]")) {
  const indicator = $(".nav-indicator");
  indicator.style.width = button.offsetWidth + "px";
  indicator.style.transform = "translateX(" + button.offsetLeft + "px)";
}
for (const button of all("nav button")) {
  button.onpointerenter = button.onfocus = () => moveIndicator(button);
  button.onclick = () => show(button.dataset.view);
}
$("nav").onpointerleave = $("nav").onfocusout = () => moveIndicator();
new ResizeObserver(() => moveIndicator()).observe($("nav"));

function show(view) {
  state.view = view;
  for (const section of all(".view")) section.hidden = section.id !== view;
  for (const button of all("nav button")) {
    if (button.dataset.view === view) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  moveIndicator();
  settings(false);
  window.scrollTo(0,0);
  if (view === "report") report();
  if (view === "history") historyList();
  if (view === "sandbox") fitQuestion();
}

const root = document.documentElement;
const theme = $("#theme");
function setTheme(dark) {
  root.dataset.theme = dark ? "dark" : "light";
  theme.setAttribute("aria-label", dark ? "切换至日间主题" : "切换至夜间主题");
  theme.replaceChildren(icon(dark ? "sun" : "moon"));
}
try { setTheme(localStorage.getItem("tribunal.theme") === "dark"); } catch { setTheme(false); }
theme.onclick = async () => {
  const dark = root.dataset.theme !== "dark";
  const { x, y, width, height } = theme.getBoundingClientRect();
  const cx = x + width/2, cy = y + height/2;
  const radius = Math.hypot(Math.max(cx, innerWidth-cx), Math.max(cy, innerHeight-cy));
  try { localStorage.setItem("tribunal.theme", dark ? "dark" : "light"); } catch { /* Private browsing. */ }
  if (!document.startViewTransition || reduced.matches) {
    root.classList.add("fade-theme");
    setTheme(dark);
    setTimeout(() => root.classList.remove("fade-theme"), 360);
    return;
  }
  const transition = document.startViewTransition(() => setTheme(dark));
  try {
    await transition.ready;
    root.animate({ clipPath: [0, radius].map(r => "circle(" + r + "px at " + cx + "px " + cy + "px)") },
      { duration: 420, easing: "ease-out", pseudoElement: "::view-transition-new(root)" });
  } catch { /* A newer navigation may have superseded this transition. */ }
};

const launch = $("#run");
launch.onpointermove = event => {
  if (event.pointerType !== "mouse" || reduced.matches) return;
  const box = launch.getBoundingClientRect();
  const dx = (event.clientX-box.x-box.width/2)*.07;
  const dy = (event.clientY-box.y-box.height/2)*.12;
  launch.style.transform = "translate(" + dx + "px," + dy + "px)";
};
launch.onpointerleave = () => launch.style.removeProperty("transform");

function fitQuestion() {
  if (state.view !== "sandbox") return;
  question.style.height = "auto";
  question.style.height = question.scrollHeight + "px";
}
window.addEventListener("resize", fitQuestion);
question.oninput = () => {
  fitQuestion();
  problem("");
  if (state.run.status === "clarification") $("#clarify").hidden = question.value.trim() !== state.run.request.question;
};
question.onkeydown = event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && !busy()) {
    event.preventDefault();
    $("#question-form").requestSubmit();
  }
};
for (const button of all("[data-example]")) {
  button.onclick = () => {
    question.value = examples[button.dataset.example];
    question.oninput();
    question.focus();
  };
}

// Configuration lives here. The two segmented controls and the popover only project it.
const slider = $("#concurrency");
function level(value, moving = false) {
  const rounded = Math.round(value);
  $(".snap-slider").classList.toggle("dragging", moving);
  $(".snap-slider").style.setProperty("--level", ((moving ? value : rounded)-1)*50 + "%");
  $("#settings output").value = rounded;
  if (!moving) {
    slider.value = rounded;
    state.config.max_concurrent = rounded;
  }
}
slider.oninput = () => level(+slider.value, true);
slider.onchange = slider.onpointerup = slider.onpointercancel = () => level(+slider.value);
slider.onkeydown = event => {
  if (event.key.startsWith("Arrow")) {
    event.preventDefault();
    const change = ["ArrowRight","ArrowUp"].includes(event.key) ? 1 : -1;
    level(Math.max(1, Math.min(3, state.config.max_concurrent + change)));
  }
};
function syncControls() {
  const cfg = state.config;
  const locked = busy();
  for (const button of all("[data-mode]")) {
    button.setAttribute("aria-pressed", button.dataset.mode === cfg.pipeline_mode);
    button.disabled = locked;
  }
  for (const button of all("[data-demo]")) {
    button.setAttribute("aria-pressed", String(cfg.demo_mode) === button.dataset.demo);
    button.disabled = locked;
  }
  for (const input of all("#settings input[type=checkbox]")) {
    input.checked = input.name === "skill" ? cfg.enabled_skills.includes(input.value) : cfg[input.name];
    input.disabled = locked || (cfg.demo_mode && input.name !== "skill");
  }
  level(cfg.max_concurrent);
  slider.disabled = locked || cfg.demo_mode;
  for (const button of all("[data-example]")) button.disabled = locked || cfg.demo_mode;
  $("#demo-badge").hidden = $("#demo-note").hidden = !cfg.demo_mode;
  $("#try-demo").hidden = locked || cfg.demo_mode || state.health?.llm_configured !== false;
  question.readOnly = locked || cfg.demo_mode;
  const running = !!state.controller && state.run.status === "running";
  launch.disabled = (locked && !running) || state.stopping || !state.health;
  launch.querySelector("span").textContent = running ? "中止推演" : "启动推演";
  launch.querySelector("use").setAttribute("href", running ? "#square" : "#play");
  $("#clarify button").disabled = locked;
  for (const row of all(".history-row")) row.disabled = locked;
}
async function loadHealth() {
  const badge = $("#health");
  try {
    const health = await api.health();
    state.health = health;
    badge.className = health.llm_configured ? "ready" : "missing";
    badge.textContent = health.llm_model + " · " + (health.llm_configured ? "模型就绪" : "未配置密钥");
    if (!state.run.run_id) state.config.enabled_skills = health.skills.map(skill => skill.id);
    $("#skills").replaceChildren();
    for (const skill of health.skills) {
      const label = el("label", "", skill.name);
      label.title = skill.description;
      const input = el("input");
      input.type = "checkbox";
      input.name = "skill";
      input.value = skill.id;
      input.setAttribute("role", "switch");
      label.append(input);
      $("#skills").append(label);
    }
  } catch {
    badge.textContent = "服务未连接";
    notice("无法获取模型配置，请检查服务连接后刷新页面。");
  }
  syncControls();
}
$("#settings").onchange = ({target}) => {
  if (target.name === "skill") {
    state.config.enabled_skills = Array.from(all("#skills input:checked"), input => input.value);
  } else if (target.type === "checkbox") state.config[target.name] = target.checked;
};
function settings(open) {
  $("#settings").hidden = !open;
  $("#capabilities").setAttribute("aria-expanded", open);
}
$("#capabilities").onclick = () => settings($("#settings").hidden);
document.addEventListener("click", event => {
  if (!event.target.closest("#settings, #capabilities")) settings(false);
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && !$("#settings").hidden) {
    settings(false);
    $("#capabilities").focus();
  }
});
$("#events").onclick = () => drawer.open("events");
$("#library").onclick = () => drawer.open("library");
$("#see-report").onclick = () => show("report");
for (const button of all("[data-mode]")) {
  button.onclick = () => {
    state.config.pipeline_mode = button.dataset.mode;
    syncControls();
  };
}
function setDemo(demo) {
  if (busy() || demo === state.config.demo_mode) return;
  if (demo) state.draft = question.value;
  state.config.demo_mode = demo;
  question.value = demo ? examples.startup : state.draft;
  state.run = newRun();
  resetDisplay();
  show("sandbox");
}
for (const button of all("[data-demo]")) button.onclick = () => setDemo(button.dataset.demo === "true");
$("#try-demo").onclick = () => setDemo(true);

function finish(run, status) {
  run.status = status;
  for (const node of Object.values(run.nodes)) {
    if (node.phase === "active") node.phase = status === "completed" ? "done" : status;
  }
}

function applyEvent(run, event) {
  const { type, detail, summary, tokens } = event;
  const nodes = run.nodes;
  const seat = event.node === "router" ? "scope" : event.node;
  const node = nodes[seat];
  run.run_id ||= event.run_id;
  run.events.push(event);
  if (node) {
    node.events.push(event);
    node.tokens += tokenSum(tokens);
  }
  switch (type) {
    case "session_started":
      run.status = "running";
      nodes.scope.phase = "active";
      break;
    case "skill_loaded":
    case "tool_registered":
      // System events belong to the raw timeline, not any individual seat.
      break;
    case "scope_clarification":
      if (detail.need_clarification) {
        run.followup = detail.clarification_question;
        finish(run, "clarification");
      }
      break;
    case "route_decision":
      run.resolved_mode = detail.resolved_mode;
      nodes.scope.phase = "done";
      if (run.resolved_mode === "simple") {
        for (const id of ["supervisor","red_team","auditor","cross_exam"]) nodes[id].phase = "skipped";
        nodes.advocate.phase = "active";
      } else nodes.supervisor.phase = "active";
      break;
    case "supervisor_dispatch":
      nodes.supervisor.phase = "done";
      for (const task of detail.tasks) nodes[task.agent].phase = "active";
      break;
    case "agent_started":
    case "agent_thought":
      node.phase = "active";
      break;
    case "tool_start":
      node.calls++;
      node.phase = "active";
      break;
    case "tool_end":
      if (!detail.ok) node.phase = "warning";
      break;
    case "agent_compressed":
      node.phase = "done";
      if (run.resolved_mode === "simple") nodes.verifier.phase = "active";
      break;
    case "cross_exam_started":
      nodes.cross_exam.phase = "active";
      break;
    case "claim_verified":
      run.verification = detail;
      if (nodes.cross_exam.phase === "active") nodes.cross_exam.phase = "done";
      if (nodes.cross_exam.phase === "idle") nodes.cross_exam.phase = "skipped";
      nodes.verifier.phase = "done";
      nodes.judge.phase = "active";
      break;
    case "verdict_complete":
      run.verdict = detail;
      nodes.judge.phase = "done";
      finish(run, "completed");
      break;
    case "warning":
      run.warning = summary;
      if (node) node.phase = "warning";
      break;
    case "error":
      run.error = event.title + "。" + summary;
      finish(run, "error");
      break;
    case "stopped":
      finish(run, "stopped");
      break;
  }
}
function refresh(event) {
  const run = state.run;
  $("#status").textContent = statuses[run.status];
  $("#status").dataset.status = run.status;
  $("#see-report").hidden = !run.verdict;
  $("#clarify").hidden = run.status !== "clarification" || question.value.trim() !== run.request.question;
  if (run.followup) $("#clarify label").textContent = run.followup;
  if (run.error) problem(run.error + " 可检查设置后重新启动推演。");
  if (event?.type === "warning") notice(run.warning + " 可在事件流中查看详情。", 7000);
  paint(run,event);
  drawer.refresh();
  if (state.view === "report" && event?.type !== "warning") report();
}
function resetDisplay() {
  problem("");
  notice("");
  $("#reply").value = "";
  syncControls();
  refresh();
  fitQuestion();
}

async function start(reply = null) {
  if (busy() || !state.health) return;
  if (!question.value.trim()) {
    problem("还没有决策问题。请填写问题，或选择下方的示例后启动推演。");
    question.focus();
    return;
  }
  const request = { ...state.config, question: question.value.trim(), clarification_reply: reply };
  const run = state.run = newRun(request);
  const controller = state.controller = new AbortController();
  run.status = "running";
  resetDisplay();
  try {
    await api.stream(request, controller.signal, id => { run.run_id = id; }, event => {
      applyEvent(run,event);
      refresh(event);
    });
    if (run.status === "running" && !state.stopping) throw new Error("推演连接提前结束。");
  } catch (error) {
    if (!state.stopping && run.status === "running") {
      finish(run,"error");
      run.error = "无法完成推演，请检查服务连接。" + error.message;
    }
    controller.abort();
  } finally {
    if (state.stopping && run.status === "running") finish(run,"stopped");
    state.controller = null;
    state.stopping = false;
    syncControls();
    refresh();
    if (state.view === "history") historyList();
  }
}
async function stop() {
  const { run, controller } = state;
  if (!controller || state.stopping) return;
  state.stopping = true;
  launch.disabled = true;
  if (!run.run_id) {
    controller.abort();
    return;
  }
  try {
    const response = await api.stop(run.run_id);
    // Drain the server's final frame before falling back to disconnect cancellation.
    if (response.stopped) setTimeout(() => controller.abort(), 1200);
    else if (state.controller === controller) {
      state.stopping = false;
      syncControls();
    }
  } catch {
    if (state.controller === controller) notice("中止请求未确认，已断开本次连接。请在历史中核对最终状态。");
    controller.abort();
  }
}
$("#question-form").onsubmit = event => {
  event.preventDefault();
  if (state.controller) stop();
  else if (!$("#clarify").hidden) $("#reply").focus();
  else start();
};
$("#clarify").onsubmit = event => {
  event.preventDefault();
  const reply = $("#reply").value.trim();
  if (!reply) {
    problem("补充内容为空，请输入具体约束再继续。");
    $("#reply").focus();
  } else start(reply);
};

// Parse only supported Markdown constructs. No user text is parsed as HTML,
// and citation targets must exist in this verdict's numbered source list.
function markdown(source, targets) {
  const article = el("article", "markdown");
  function inline(parent, text) {
    const pattern = /\*\*([^*\n]+)\*\*|`([^`\n]+)`|\[(\d+)\]/g;
    let start = 0;
    for (const match of text.matchAll(pattern)) {
      parent.append(text.slice(start, match.index));
      const [token, strong, code, number] = match;
      if (strong) {
        const b = el("strong");
        inline(b, strong);
        parent.append(b);
      } else if (code) parent.append(el("code", "", code));
      else if (targets.has(number)) {
        const card = targets.get(number);
        const link = el("a", "citation mono", token);
        link.href = "#" + card.id;
        link.onclick = event => {
          event.preventDefault();
          card.closest("details").open = true;
          card.scrollIntoView({ block: "center", behavior: reduced.matches ? "instant" : "smooth" });
          card.focus({ preventScroll: true });
          card.classList.add("highlight");
          setTimeout(() => card.classList.remove("highlight"), 2200);
        };
        parent.append(link);
      } else parent.append(token);
      start = match.index + token.length;
    }
    parent.append(text.slice(start));
  }
  const lines = source.split(/\r?\n/).map(line => line.trim());
  const cells = line => line.replace(/^\||\|$/g, "").split("|").map(s => s.trim());
  let list;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const item = line.match(/^([-*+]|\d+[.)])\s+(.+)/);
    if (item) {
      const tag = /^\d/.test(item[1]) ? "ol" : "ul";
      if (list?.localName !== tag) {
        list = el(tag);
        if (tag === "ol") list.start = parseInt(item[1],10);
        article.append(list);
      }
      const li = el("li");
      inline(li,item[2]);
      list.append(li);
      continue;
    }
    list = null;
    if (!line) continue;
    if (line.includes("|") && lines[i+1]?.includes("|") && cells(lines[i+1]).every(s => /^:?-{2,}:?$/.test(s))) {
      const box = el("div", "table-wrap");
      const table = el("table");
      function row(line, heading) {
        const tr = el("tr");
        for (const cell of cells(line)) {
          const td = el(heading ? "th" : "td");
          inline(td,cell);
          tr.append(td);
        }
        table.append(tr);
      }
      row(line,true);
      i++;
      while (lines[i+1]?.includes("|")) row(lines[++i],false);
      box.append(table);
      article.append(box);
      continue;
    }
    const heading = line.match(/^(#{2,3})\s+(.+)/);
    const block = el(heading ? "h" + heading[1].length : "p");
    inline(block, heading ? heading[2] : line);
    article.append(block);
  }
  return article;
}

function empty(container, title, message, button = "返回推演沙盘", action = () => show("sandbox")) {
  const box = el("div", "empty");
  const cta = el("button", "secondary", button);
  cta.onclick = action;
  box.append(icon(container.id === "history" ? "clock" : "page"), el("h2", "", title), el("p", "", message), cta);
  container.replaceChildren(box);
}
function report() {
  const container = $("#report");
  const run = state.run;
  const verdict = run.verdict;
  if (!verdict) {
    const advice = {
      idle: "回到沙盘输入决策问题并启动推演，或选择演示回放体验完整裁决。",
      running: "完成证据核验与裁决后，报告会自动显示在这里。",
      stopped: "本次未形成裁决。可在沙盘查看已收集的轨迹，或重新启动推演。",
      clarification: "还需补充案情。请回到沙盘填写约束后继续推演。",
      error: run.error + " 请回到沙盘检查设置后重试。",
    };
    empty(container, run.status === "idle" ? "尚未生成裁决报告" : statuses[run.status], advice[run.status]);
    return;
  }
  const header = el("header", "report-head");
  const title = el("h1", "", run.request.question);
  const facts = el("div", "facts mono");
  const confidence = verdict.verdict_markdown.match(/置信度[\s*：:约为是]*((?:100|[1-9]?\d)(?:\.\d+)?[%％])/);
  const info = [run.request.demo_mode ? demoLabel : "真实推演", modes[run.resolved_mode],
    verdict.duration_sec + " s", tokenSum(verdict.total_tokens).toLocaleString() + " Token",
    confidence ? "置信度 " + confidence[1] : "置信度请参阅裁决正文"];
  for (const value of info) facts.append(el("span","",value));
  header.append(title,facts);
  if (run.request.clarification_reply) header.append(el("p","muted","补充约束 · " + run.request.clarification_reply));
  const flips = el("section", "flips");
  const list = el("ul");
  for (const condition of verdict.flip_conditions) list.append(el("li","",condition));
  flips.append(el("h2","","关键翻转条件"),list);
  const archive = el("details", "sources");
  const items = verdict.evidence_items;
  archive.append(el("summary", "", "证据溯源表 · " + items.length + " 条"));
  const targets = new Map();
  items.forEach((item,index) => {
    const number = item.number ?? index+1;
    const card = evidence(item,number,run.verification);
    card.id = "evidence-" + number;
    card.tabIndex = -1;
    targets.set(String(number),card);
    archive.append(card);
  });
  if (!items.length) archive.append(el("p","muted","本次没有可引用的证据。可上传档案或启用检索后重新推演。"));
  const download = el("button", "secondary export", "导出 Markdown 裁决书");
  download.disabled = !!state.controller;
  download.onclick = async () => {
    download.disabled = true;
    try { await api.download(run.run_id); }
    catch (error) { notice("导出失败，" + error.message + " 请确认本次记录已保存后重试。"); }
    finally { download.disabled = false; }
  };
  container.replaceChildren(header, verification(run.verification), flips,
    markdown(verdict.verdict_markdown, targets), archive, download);
}

let historyVersion = 0;
async function historyList() {
  const version = ++historyVersion;
  const container = $("#history");
  const title = el("h1","","档案与历史");
  container.replaceChildren(title,el("p","muted","正在读取历史记录…"));
  try {
    const records = await api.history();
    if (version !== historyVersion) return;
    if (!records.length) {
      empty(container,"还没有推演档案","返回沙盘启动首次推演。运行结束后，可在此回看每一步和裁决报告。");
      return;
    }
    container.replaceChildren(title);
    for (const record of records) {
      const row = el("button", "history-row");
      const meta = el("div", "facts mono");
      const tokenText = record.total_tokens ? tokenSum(record.total_tokens).toLocaleString() : "—";
      const time = new Date(record.created_at).toLocaleString("zh-CN", { hour12: false });
      const info = [time, record.demo_mode ? "演示回放模式" : "真实推演", modes[record.resolved_mode || record.pipeline_mode],
        (record.duration_sec ?? "—") + " s", record.event_count + " 个事件", tokenText + " Token"];
      for (const value of info) meta.append(el("span","",value));
      row.append(el("b","",record.question),el("span","stamp",statuses[record.status]),meta);
      row.disabled = busy();
      row.onclick = () => restore(record.run_id);
      container.append(row);
    }
  } catch (error) {
    if (version === historyVersion) empty(container,"无法读取历史记录",error.message + " 请检查服务连接。","重新加载",historyList);
  }
}
async function restore(id) {
  if (busy()) return;
  state.restoring = true;
  syncControls();
  try {
    const record = await api.record(id);
    const cfg = { ...state.config };
    for (const key of Object.keys(cfg)) cfg[key] = record[key];
    const run = newRun({ ...cfg, question: record.question, clarification_reply: record.clarification_reply });
    run.run_id = record.run_id;
    for (const event of record.events) applyEvent(run,event);
    if (!state.config.demo_mode) state.draft = question.value;
    state.run = run;
    state.config = cfg;
    question.value = cfg.demo_mode ? examples.startup : record.question;
    resetDisplay();
    show("sandbox");
    if (run.warning) notice(run.warning + " 可在事件流中查看详情。", 7000);
  } catch (error) {
    notice("无法还原推演，" + error.message + " 请刷新历史列表再试。");
  } finally {
    state.restoring = false;
    syncControls();
  }
}

syncControls();
loadHealth();
