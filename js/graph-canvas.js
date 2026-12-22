const NS = "http://www.w3.org/2000/svg";
function svg(parent, tag, attrs, text) {
  const element = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  if (text != null) element.textContent = text;
  parent.append(element);
  return element;
}

// Each seat has its own engraved line drawing, in a 32 × 32 coordinate system.
const seats = {
  scope: ["案情与路由", 0, 0, "M16 1v5m0 20v5M1 16h5m20 0h5M16 3a13 13 0 1 0 .01 0M23 9l-4.6 9.4L9 23l4.6-9.4zM14 14l4 4"],
  supervisor: ["庭审调度", 0, 1, "M3 10l13-7 13 7zM5 13h22M7 13v11m3-11v11m4-11v11m4-11v11m4-11v11m3-11v11M5 25h22M3 28h26M16 7h.1"],
  advocate: ["正方立证", -1, 2, "M3 29 23 9M8 24C8 14 15 4 29 3c-.1 4-1 7-3 10l-6 2 4-.1q-2 4-5 6l-5 1h3q-4 3-9 2ZM4 29h11m3 0h8"],
  auditor: ["定量审计", 0, 2, "M7 3h18q2 0 2 2v22q0 2-2 2H7q-2 0-2-2V5q0-2 2-2ZM9 7h14v5H9zM9 16h2m4 0h2m4 0h2M9 20h2m4 0h2m4 0h2M9 24h2m4 0h2m4 0h2"],
  red_team: ["红队质疑", 1, 2, "M16 2C12 5 8 6 4 7v8q0 9 12 15 12-6 12-15V7Q21 6 16 2ZM11.8 12a4.2 4.2 0 1 1 6.5 3.5Q16 17 16 19M16 22v.6"],
  cross_exam: ["交叉质证", 0, 3, "M23 19 8 4 3 3l1 5 15 15M18 24l6-6m-3 3 7 7m-2 1 3-3M18 10l6-6 5-1-1 5-6 6m-8 4-5 5m1-9-5 5m3-1 6 6M4 28l7-7m-8 5 3 3"],
  verifier: ["证据核验", 0, 4, "M15 29H6q-2 0-2-2V5q0-2 2-2h11l6 6v3m-7-9v7h7M8 10h4m-4 5h5m-5 5h3M27 21a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 5 5m-13-10 2 2 4-4"],
  judge: ["首席裁决", 0, 5, "M16 2v24M6 9l10-3 10 3M1 20 6 9l5 11zm20 0 5-11 5 11zM1 20q5 6 10 0m10 0q5 6 10 0M11 26h10m-13 3h16M14 6a2 2 0 1 0 4 0 2 2 0 1 0-4 0"],
};
export const seatIds = Object.keys(seats);
export function seatName(id, simple) {
  if (simple && id === "advocate") return "单兵顾问";
  return seats[id]?.[0] || "系统";
}
export const phases = {
  idle: "待命", active: "进行中", done: "已完成", skipped: "未启用",
  warning: "已降级", stopped: "已中止", error: "推演失败", clarification: "待补充约束",
};

// Plan of the chamber. Radial seating, construction axes and registration marks
// stay on a separate ink layer so they never affect the event paths.
function chamber(root, width, height, cx, cy, wing, inset) {
  const g = svg(root, "g", { class: "plan", "aria-hidden": true });
  const line = (d, attrs = {}) => svg(g, "path", { d, ...attrs });
  const r = Math.min((cy-inset)*.89, (cy-2)/1.38, wing*.69);
  const point = (a, radius) => [cx + radius * Math.cos(a), cy + radius * Math.sin(a)];
  const arc = (a, b, radius) => "M" + point(a, radius) + "A" + [radius, radius, 0, 0, 1, ...point(b, radius)];
  const tick = (a, from, to) => "M" + point(a, from) + "L" + point(a, to);
  const mark = (x, y, n) => "M" + (x-n) + "," + y + "h" + n*2 + "M" + x + "," + (y-n) + "v" + n*2;
  const pad = width < 800 ? 10 : width < 1031 ? 18 : 36;
  line("M" + pad + "," + cy + "H" + (width-pad) + "M" + cx + "," + inset + "V" + (height-12), { "stroke-dasharray": "8 5 2 5" });
  for (const x of [pad, width - pad]) {
    for (const y of [inset + 12, cy, height - 36]) line(mark(x, y, 5), { class: "register" });
  }
  for (const fraction of [.73, 1, 1.035, 1.38]) {
    svg(g, "circle", { cx, cy, r: r*fraction, "stroke-dasharray": fraction === 1.38 ? "4 6" : "none" });
  }
  let ticks = "";
  for (let i = 0; i < 120; i++) {
    ticks += tick(i * Math.PI / 60, r * 1.035, r * 1.035 + (i % 5 ? 3 : 8));
  }
  line(ticks, { class: "register" });
  for (const side of [0, Math.PI]) {
    for (const sign of [-1, 1]) {
      const a = side + sign*.14, b = side + sign*.94;
      const ring = radius => arc(Math.min(a,b), Math.max(a,b), radius);
      line([1.17, 1.21, 1.29, 1.49, 1.54].map(k => ring(r*k)).join(""));
      let dividers = "";
      for (let i = 0; i <= 12; i++) {
        const angle = a + (b-a)*i/12;
        dividers += tick(angle, r*(i%3 ? 1.29 : 1.17), r*(i%3 ? 1.49 : 1.54));
      }
      line(dividers);
      line(tick(side+sign*Math.PI/4, r*.63, r*1.72), { "stroke-dasharray": "3 5" });
    }
    line(mark(...point(side,r), 5), { class: "register" });
  }
}

function drawSeat(root, id, { x, y, w, h }, mobile, open) {
  const g = svg(root, "g", { class: mobile ? "node compact" : "node", "data-node": id, role: "button", tabindex: 0, transform: "translate(" + x + " " + y + ")" });
  const card = svg(g, "g", { class: "paper" });
  const rect = { x: -w/2, y: -h/2, width: w, height: h, rx: 10 };
  svg(card, "rect", { ...rect, class: "sheet" });
  if (id === "judge") {
    svg(card, "rect", { x: 4-w/2, y: 4-h/2, width: w-8, height: h-8, rx: 7, class: "inset" });
  }
  const size = mobile ? 21 : Math.min(33, h*.52);
  const iconX = mobile ? -size/2 : -w/2 + (w > 172 ? 18 : 10);
  const iconY = mobile ? -h/2+8 : -size/2;
  svg(card, "path", { class: "emblem", d: seats[id][3],
    transform: "translate(" + iconX + " " + iconY + ") scale(" + size/32 + ")" });
  const start = mobile ? 0 : iconX + size + (w > 172 ? 15 : 9);
  const label = svg(card, "text", { class: "node-title", x: start, y: mobile ? 46-h/2 : -2 });
  const metrics = svg(card, "text", { class: "metrics", x: start, y: mobile ? h/2-10 : 16 });
  const pin = svg(card, "circle", { cx: w/2 - 14, cy: 13-h/2, r: 3.1, class: "pin" });
  const title = svg(g, "title", {});
  g.addEventListener("click", () => open(id));
  g.addEventListener("keydown", event => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      open(id);
    }
  });
  return (node, simple) => {
    const name = seatName(id, simple);
    const info = "工具 " + node.calls + " · " + node.tokens.toLocaleString() + " Token";
    const description = [name, phases[node.phase], info].join("，");
    g.dataset.phase = node.phase;
    g.setAttribute("aria-label", description);
    title.textContent = description;
    label.textContent = name;
    if (metrics.textContent !== info) {
      metrics.textContent = info;
      const max = mobile ? w-6 : w/2-start-6;
      metrics.removeAttribute("textLength");
      if (metrics.getComputedTextLength() > max) {
        metrics.setAttribute("textLength", max);
        metrics.setAttribute("lengthAdjust", "spacingAndGlyphs");
      }
    }
    pin.setAttribute("r", node.phase === "active" ? 4 : 3.1);
  };
}

function connect(root, from, to, path, route, rotation) {
  const edge = svg(root, "g", { class: "edge", "data-route": route });
  const line = svg(edge, "path", { d: path, class: "wire" });
  const end = line.getPointAtLength(line.getTotalLength());
  svg(edge, "path", { class: "head", d: "M-3.5 -5L0 0 3.5 -5",
    transform: "translate(" + end.x + " " + end.y + ") rotate(" + rotation + ")" });
  const dot = svg(edge, "path", { d: path, class: "packet", pathLength: 100 });
  return { edge, from, to, dot, route };
}

export function createGraph(root, open, getRun) {
  let painters = {}, edges = [];
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  function draw({width, height}) {
    if (!width || !height) return;
    root.replaceChildren();
    const mobile = width < 560;
    // Extend the architectural underlay beyond the seats; keep all interaction
    // targets between the intake and the Dock's reserved space.
    const area = root.parentElement.clientHeight;
    const inset = Math.max(0, height - area - 24);
    const cx = width/2;
    const span = Math.min(382, width*.312);
    const w = Math.min(198, span - (mobile ? 6 : 14));
    const h = mobile ? 48 : Math.max(52, Math.min(68, area*.112));
    const top = h/2 + (width < 800 ? 34 : 10);
    const pitch = (area - top - h/2 - 8)/5.5;
    const pos = {};
    for (const [id,[,col,row]] of Object.entries(seats)) {
      const compact = mobile && row === 2;
      pos[id] = { x: cx+span*col, y: inset+top+pitch*[0,1,2.25,3.5,4.5,5.5][row],
        w: mobile && !compact ? 165 : w, h: compact ? 72 : h, compact };
    }
    chamber(root, width, height, cx, pos.auditor.y, span, inset);
    edges = [];
    const wire = (a,b,route = "deep") => {
      const start = pos[a], end = pos[b];
      const side = Math.sign(end.x-start.x);
      const left = start.x, right = end.x;
      const y = start.y + start.h/2, z = end.y - end.h/2 - 4;
      let d = "M" + [left,y] + "V" + z;
      let rotation = 0;
      if (side && left === cx) {
        const x = cx + side*start.w/2;
        d = "M" + [x,start.y] + "C" + [(x+right)/2,start.y,right,start.y,right,z];
      } else if (side) {
        const x = cx - side*(end.w/2+4);
        d = "M" + [left,y] + "C" + [left,end.y,(left+x)/2,end.y,x,end.y];
        rotation = -side*90;
      }
      edges.push(connect(root, a, b, d, route, rotation));
    };
    wire("scope","supervisor");
    for (const role of ["advocate","auditor","red_team"]) {
      wire("supervisor",role);
      wire(role,"cross_exam");
    }
    wire("cross_exam","verifier");
    wire("scope","advocate","simple");
    wire("advocate","verifier","simple");
    wire("verifier","judge","both");
    for (const id of seatIds) painters[id] = drawSeat(root,id,pos[id],pos[id].compact,open);
    update(getRun());
  }

  function update(run, event) {
    const simple = run.resolved_mode === "simple";
    for (const [id, paint] of Object.entries(painters)) paint(run.nodes[id], simple);
    for (const link of edges) {
      const {edge,from,to,dot,route} = link;
      const enabled = route === "both" || route === (simple ? "simple" : "deep");
      const source = run.nodes[from].phase, target = run.nodes[to].phase;
      const active = enabled && (target === "active" || (source === "active" && target === "idle"));
      edge.classList.toggle("unused", !enabled || target === "skipped");
      edge.classList.toggle("active", active);
      edge.classList.toggle("settled", enabled && target === "done");
      if (!event || !enabled || reduced.matches) continue;
      const pulse = {
        route_decision: from === "scope",
        supervisor_dispatch: from === "supervisor",
        agent_started: to === event.node,
        tool_start: to === event.node,
        agent_compressed: from === event.node,
        cross_exam_started: to === "cross_exam",
        claim_verified: from === "verifier" || to === "verifier",
      };
      if (pulse[event.type]) {
        edge.classList.add("pulsing");
        clearTimeout(link.timer);
        link.timer = setTimeout(() => edge.classList.remove("pulsing"), 360);
        link.pulse?.cancel();
        link.pulse = dot.animate([{ strokeDashoffset: 0, opacity: 1 }, { strokeDashoffset: -100, opacity: 1 }],
          { duration: 360, easing: "ease-out" });
      }
    }
  }
  const observer = new ResizeObserver(() => draw(root.getBoundingClientRect()));
  observer.observe(root);
  observer.observe(root.parentElement);
  return update;
}
