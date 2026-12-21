// 마인드맵 탭: paper-pipeline이 해설 노트 구조로 만든 트리(paper_run mindmap, 모델 없음)를 SVG로 그린다.
// 가운데 제목, 좌우로 8개 절 → 하위 제목 → 잎(태그 단위 문장). 가지를 누르면 접고 펼치며, 끌기·휠·두 손가락·버튼으로 옮기고 확대한다.
// 잎을 누르면 아래 칸에 전체 글이 보이고, 사실 잎이면 왼쪽 PDF가 그 쪽으로 간다. "Canvas로 내보내기"는 paper_run mindmap-export.
// 노트에서 온 글은 모두 textContent(SVG <text>·HTML 요소)로만 넣는다(HTML로 해석하지 않음, 링크·이미지를 만들지 않음).
import { getJSON, postJSON } from "./common.js";

const NS = "http://www.w3.org/2000/svg";
const BOX = { root: 240, section: 170, heading: 176, leaf: 240 };        // 노드 폭(px, 화면 좌표 1배일 때)
const FONT = { root: 15, section: 13.5, heading: 13, leaf: 12.5 };
const MAX_LINES = { root: 4, section: 2, heading: 2, leaf: 3 };
const BADGE = 10.5, PAD_X = 10, PAD_Y = 7, GAP_X = 40, GAP_Y = 10, LINE = 1.35, KNOB = 12;   // KNOB: 접기 표시 자리
const MIN_K = 0.12, MAX_K = 3;
const COMPACT_W = 560, COMPACT = 0.72;                                  // 그림 칸이 좁으면(휴대폰) 노드 폭·간격을 줄여 글을 크게 맞춘다
const TAG_LABEL = { fact: "사실", interp: "해석", bg: "배경", rel: "연관" };
const REL_LISTS = { references: "참고문헌", cited_by: "피인용", related: "관련 논문" };
const MAX_NODES = 1500;                                                 // paper-pipeline mindmap.py MAX_NODES와 같은 상한

function svgEl(tag, attrs = {}, text) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  if (text !== undefined) e.textContent = String(text);
  return e;
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

// 글자 폭 어림(한글·한자 1em, 그 밖 0.56em). 측정 없이 정하므로 같은 트리면 같은 배치다.
const charW = (c, font) => (c.codePointAt(0) > 0x2e7f ? font : font * 0.56);

export function wrapText(text, width, font, maxLines) {
  const lines = [];
  let cur = "", w = 0;
  for (const c of String(text)) {
    const cw = charW(c, font);
    if (w + cw > width && cur) {
      const sp = cur.lastIndexOf(" ");                                   // 영문은 가능하면 띄어쓰기에서 나눈다
      if (sp > cur.length * 0.6) { lines.push(cur.slice(0, sp)); cur = cur.slice(sp + 1); }
      else { lines.push(cur); cur = ""; }
      w = [...cur].reduce((a, ch) => a + charW(ch, font), 0);
    }
    cur += c; w += cw;
  }
  if (cur) lines.push(cur);
  if (lines.length > maxLines) {
    const kept = lines.slice(0, maxLines);
    kept[maxLines - 1] = kept[maxLines - 1].replace(/.$/u, "…");
    return kept;
  }
  return lines;
}

function badgeText(n) {
  if (n.kind !== "leaf") return null;
  if (n.tag === "rel") return n.badge || "연관";
  return n.tag === "fact" ? `사실 ${(n.pages || []).map((p) => `p.${p}`).join("·")}` : TAG_LABEL[n.tag] || "?";
}

function walk(n, fn, parent = null) {
  fn(n, parent);
  (n.children || []).forEach((k) => walk(k, fn, n));
}

// createMindmap: 화면 요소(svg·detail)에 트리를 그리는 부품(시험도 이 함수를 쓴다).
export function createMindmap({ svg, detail, goToPage }) {
  const view = svgEl("g", { class: "mm-viewport" });
  const gEdges = svgEl("g", { class: "mm-edges" });
  const gNodes = svgEl("g", { class: "mm-nodes" });
  view.append(gEdges, gNodes);
  svg.replaceChildren(view);
  const st = { tree: null, collapsed: new Set(), pos: new Map(), parent: new Map(), byId: new Map(),
               k: 1, x: 0, y: 0, selected: null, moved: false, compact: false };
  const gapX = () => (st.compact ? Math.round(GAP_X * COMPACT) : GAP_X);

  function apply() { view.setAttribute("transform", `translate(${st.x} ${st.y}) scale(${st.k})`); }

  function size(n) {
    const w = st.compact ? Math.round(BOX[n.kind] * COMPACT) : BOX[n.kind], font = FONT[n.kind];
    const knob = (n.children || []).length && n.kind !== "root" ? KNOB : 0;
    const lines = wrapText(n.label, w - 2 * PAD_X - knob, font, MAX_LINES[n.kind]);
    const badge = badgeText(n);
    const h = Math.round(2 * PAD_Y + lines.length * font * LINE + (badge ? BADGE * LINE + 2 : 0));
    return { w, h, lines, font, badge, knob };
  }

  function layout() {
    st.pos = new Map();
    st.compact = svg.clientWidth > 0 && svg.clientWidth < COMPACT_W;
    const sz = new Map(), span = new Map();
    const kids = (n) => (n.children && !st.collapsed.has(n.id) ? n.children : []);
    const measure = (n) => {
      const s = size(n);
      sz.set(n.id, s);
      const ks = kids(n);
      const sp = ks.length ? ks.reduce((a, k) => a + measure(k), 0) + GAP_Y * (ks.length - 1) : 0;
      span.set(n.id, sp);
      return Math.max(s.h, sp);
    };
    const place = (n, edgeX, top, side) => {
      const s = sz.get(n.id), sp = span.get(n.id), total = Math.max(s.h, sp);
      const x = side > 0 ? edgeX : edgeX - s.w;
      st.pos.set(n.id, { ...s, x, y: top + (total - s.h) / 2, side, node: n });
      let t = top + (total - sp) / 2;
      for (const k of kids(n)) {
        place(k, side > 0 ? x + s.w + gapX() : x - gapX(), t, side);
        t += Math.max(sz.get(k.id).h, span.get(k.id)) + GAP_Y;
      }
    };
    const root = st.tree.root, rs = size(root);
    st.pos.set(root.id, { ...rs, x: -rs.w / 2, y: -rs.h / 2, side: 0, node: root });
    for (const [side, name] of [[1, "right"], [-1, "left"]]) {
      const secs = kids(root).filter((s) => s.side === name);
      const total = secs.reduce((a, s) => a + measure(s), 0) + GAP_Y * Math.max(0, secs.length - 1);
      let top = -total / 2;
      for (const s of secs) {
        place(s, side > 0 ? rs.w / 2 + gapX() : -rs.w / 2 - gapX(), top, side);
        top += Math.max(sz.get(s.id).h, span.get(s.id)) + GAP_Y;
      }
    }
  }

  function drawNode(p) {
    const n = p.node;
    const cls = ["mm-node", `mm-${n.kind}`];
    if (n.kind === "leaf") cls.push(`mm-${n.tag}`);
    if (n.id === st.selected) cls.push("selected");
    const branch = (n.children || []).length > 0 && n.kind !== "root";
    const g = svgEl("g", { class: cls.join(" "), transform: `translate(${p.x} ${p.y})`, tabindex: 0, role: "button" });
    g.dataset.id = n.id;
    const label = [badgeText(n), n.text].filter(Boolean).join(": ");
    g.setAttribute("aria-label", branch ? `${label} (${st.collapsed.has(n.id) ? "접힘" : "펼침"}, 하위 ${n.children.length}개)` : label);
    if (branch) g.setAttribute("aria-expanded", String(!st.collapsed.has(n.id)));
    g.append(svgEl("rect", { class: "mm-box", width: p.w, height: p.h, rx: n.kind === "leaf" ? 6 : 10 }));
    let y = PAD_Y;
    if (p.badge) {
      g.append(svgEl("text", { class: "mm-badge", x: PAD_X, y: y + BADGE }, p.badge));
      y += BADGE * LINE + 2;
    }
    const t = svgEl("text", { class: "mm-label", "font-size": p.font });
    const tx = PAD_X + (p.side < 0 ? p.knob : 0);                       // 왼쪽 가지는 접기 표시가 왼쪽 끝에 있다
    p.lines.forEach((line, i) => t.append(svgEl("tspan", { x: tx, y: y + p.font * (i * LINE + 1) }, line)));
    g.append(t);
    g.append(svgEl("title", {}, n.text));
    if (branch) {                                                        // 바깥쪽 가장자리의 접기 표시
      const cx = p.side > 0 ? p.w : 0, closed = st.collapsed.has(n.id);
      const tg = svgEl("g", { class: "mm-toggle", transform: `translate(${cx} ${p.h / 2})` });
      tg.append(svgEl("circle", { r: closed ? 10 : 8 }), svgEl("text", { y: 4 }, closed ? String(n.children.length) : "−"));
      g.append(tg);
    }
    return g;
  }

  function render(anchorId) {
    const before = anchorId && st.pos.get(anchorId);
    const focused = document.activeElement?.closest?.(".mm-node")?.dataset.id;
    layout();
    if (before) {                                                        // 누른 노드가 화면에서 제자리에 있게
      const after = st.pos.get(anchorId);
      st.x += st.k * (before.x - after.x);
      st.y += st.k * (before.y - after.y);
    }
    const edges = [], nodes = [];
    for (const p of st.pos.values()) {
      nodes.push(drawNode(p));
      const par = st.parent.get(p.node.id), pp = par && st.pos.get(par.id);
      if (!pp) continue;
      const x1 = p.side > 0 ? pp.x + pp.w : pp.x, y1 = pp.y + pp.h / 2;
      const x2 = p.side > 0 ? p.x : p.x + p.w, y2 = p.y + p.h / 2, mx = (x1 + x2) / 2;
      edges.push(svgEl("path", { class: "mm-edge", d: `M${x1} ${y1} C${mx} ${y1} ${mx} ${y2} ${x2} ${y2}` }));
    }
    gEdges.replaceChildren(...edges);
    gNodes.replaceChildren(...nodes);
    apply();
    if (focused) gNodes.querySelector(`[data-id="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  }

  function bounds() {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const p of st.pos.values()) {
      x0 = Math.min(x0, p.x - 12); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x + p.w + 12); y1 = Math.max(y1, p.y + p.h);
    }
    return { x0, y0, x1, y1 };
  }

  function fit() {
    if (!st.tree) return;
    const r = svg.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const b = bounds(), m = 16;
    st.k = Math.max(MIN_K, Math.min(1.2, (r.width - 2 * m) / (b.x1 - b.x0), (r.height - 2 * m) / (b.y1 - b.y0)));
    st.x = r.width / 2 - st.k * (b.x0 + b.x1) / 2;
    st.y = r.height / 2 - st.k * (b.y0 + b.y1) / 2;
    st.moved = false;
    apply();
  }

  // 펼친 가지(노드 + 보이는 하위)가 그림 칸 안에 오게 옮긴다. 칸보다 크면 그 축은 노드를 가운데(가로는 노드 쪽 끝)에 둔다.
  function reveal(id) {
    const r = svg.getBoundingClientRect(), m = 12, p0 = st.pos.get(id);
    if (!r.width || !r.height || !p0) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    const visit = (n) => {
      const p = st.pos.get(n.id);
      if (!p) return;
      x0 = Math.min(x0, p.x - KNOB); y0 = Math.min(y0, p.y); x1 = Math.max(x1, p.x + p.w + KNOB); y1 = Math.max(y1, p.y + p.h);
      (n.children || []).forEach(visit);
    };
    visit(p0.node);
    const axis = (a0, a1, size, t, node0, node1, nearStart) => {
      const s0 = t + st.k * a0, s1 = t + st.k * a1;
      if (s1 - s0 <= size - 2 * m) return s0 < m ? m - s0 : s1 > size - m ? size - m - s1 : 0;
      if (nearStart === undefined) return size / 2 - (t + st.k * (node0 + node1) / 2);
      return nearStart ? m - s0 : size - m - s1;
    };
    st.x += axis(x0, x1, r.width, st.x, p0.x, p0.x + p0.w, p0.side >= 0);
    st.y += axis(y0, y1, r.height, st.y, p0.y, p0.y + p0.h);
    apply();
  }

  function zoomAt(px, py, k) {
    const nk = Math.max(MIN_K, Math.min(MAX_K, k));
    st.x = px - (px - st.x) * (nk / st.k);
    st.y = py - (py - st.y) * (nk / st.k);
    st.k = nk;
    st.moved = true;
    apply();
  }

  function zoomBy(f) {
    const r = svg.getBoundingClientRect();
    zoomAt(r.width / 2, r.height / 2, st.k * f);
  }

  function showDetail(n) {
    const path = [];
    for (let p = st.parent.get(n.id); p && p.kind !== "root"; p = st.parent.get(p.id)) path.unshift(p.label);
    const box = el("div", "mm-detail-body");
    if (path.length) box.append(el("div", "mm-path small muted", path.join(" › ")));
    const row = el("div", "mm-detail-row");
    if (n.kind === "leaf" && n.tag === "fact") {
      for (const pg of n.pages || []) {
        const b = el("button", "ptag ptag-fact");
        b.type = "button";
        b.dataset.page = String(pg);
        b.title = `PDF ${pg}쪽으로`;
        b.append(el("span", "ptag-k", "사실"), document.createTextNode(`p.${pg}`));
        row.append(b);
      }
    } else if (n.kind === "leaf") {
      row.append(el("span", `ptag ptag-${n.tag === "interp" ? "interp" : n.tag === "rel" ? "rel" : "bg"}`, n.badge || TAG_LABEL[n.tag] || "?"));
    }
    row.append(el("span", "mm-text", n.text));
    box.append(row);
    detail.replaceChildren(box);
  }

  function activate(id) {
    const n = st.byId.get(id);
    if (!n) return;
    st.selected = id;
    st.moved = true;                                                     // 사용자가 고른 뒤에는 칸 크기가 바뀌어도 저절로 맞추지 않는다
    const branch = (n.children || []).length && n.kind !== "root";
    const opening = branch && st.collapsed.has(id);
    if (branch) {
      if (opening) st.collapsed.delete(id); else st.collapsed.add(id);
    }
    render(id);
    if (opening) reveal(id);
    showDetail(n);
    if (n.kind === "leaf" && n.tag === "fact" && n.pages?.length) goToPage(n.pages[0]);
  }

  detail.addEventListener("click", (e) => {
    const chip = e.target.closest("button.ptag-fact[data-page]");
    if (!chip) return;
    detail.querySelectorAll(".ptag-fact.active").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    goToPage(Number(chip.dataset.page));
  });

  // ── 끌기·두 손가락 확대·휠 ──
  const pointers = new Map();
  let drag = null, pinch = null;
  const local = (e) => { const r = svg.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  svg.addEventListener("pointerdown", (e) => {
    try { svg.setPointerCapture(e.pointerId); } catch { /* 합성 이벤트 등 */ }
    pointers.set(e.pointerId, local(e));
    if (pointers.size === 1) {
      drag = { start: local(e), x: st.x, y: st.y, moved: false, node: e.target.closest?.(".mm-node")?.dataset.id };
    } else if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, k: st.k };
      if (drag) drag.moved = true;
    }
  });
  svg.addEventListener("pointermove", (e) => {
    if (!pointers.has(e.pointerId)) return;
    pointers.set(e.pointerId, local(e));
    if (pinch && pointers.size >= 2) {
      const [a, b] = [...pointers.values()];
      zoomAt((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, pinch.k * (Math.hypot(a[0] - b[0], a[1] - b[1]) / pinch.d));
    } else if (drag) {
      const [px, py] = local(e), dx = px - drag.start[0], dy = py - drag.start[1];
      if (Math.abs(dx) + Math.abs(dy) > 5) drag.moved = true;
      if (drag.moved) { st.x = drag.x + dx; st.y = drag.y + dy; st.moved = true; apply(); }
    }
  });
  const end = (e) => {
    pointers.delete(e.pointerId);
    if (drag && !drag.moved && e.type === "pointerup" && drag.node) activate(drag.node);
    if (pointers.size < 2) pinch = null;
    if (!pointers.size) drag = null;
  };
  svg.addEventListener("pointerup", end);
  svg.addEventListener("pointercancel", end);
  svg.addEventListener("wheel", (e) => {                               // 트랙패드 두 손가락·휠: 이동, Ctrl/⌘+휠·핀치: 확대
    e.preventDefault();
    if (e.ctrlKey || e.metaKey) {
      const [px, py] = local(e);
      zoomAt(px, py, st.k * Math.exp(-e.deltaY * 0.01));
    } else {
      st.x -= e.deltaX; st.y -= e.deltaY; st.moved = true; apply();
    }
  }, { passive: false });
  svg.addEventListener("keydown", (e) => {
    const id = e.target.closest?.(".mm-node")?.dataset.id;
    if (id && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); activate(id); }
  });

  return {
    state: st,
    setTree(tree) {
      st.tree = tree;
      st.parent = new Map();
      st.byId = new Map();
      walk(tree.root, (n, par) => { st.byId.set(n.id, n); if (par) st.parent.set(n.id, par); });
      st.collapsed = new Set(tree.root.children.map((s) => s.id));      // 처음에는 제목과 절만
      st.selected = null;
      render();
      fit();
    },
    fit, zoomBy, activate,
    resize() {                                                           // 칸 크기가 바뀌면: 좁고 넓음이 바뀌었으면 다시 배치, 옮기지 않았으면 맞춤
      if (!st.tree) return;
      if ((svg.clientWidth > 0 && svg.clientWidth < COMPACT_W) !== st.compact) render();
      if (!st.moved) fit();
    },
    expandAll() { st.collapsed.clear(); render(); fit(); },
    collapseAll() { st.collapsed = new Set(st.tree.root.children.map((s) => s.id)); render(); fit(); },
  };
}

// withRelated: 트리에 캐시된 연관 논문 가지(section "rel" → 목록별 heading → 잎 tag "rel")를 붙인 새 트리.
// 항목이 없으면 null, 붙이면 노드 상한(MAX_NODES)을 넘을 때 오류. 글은 다른 잎처럼 textContent로만 그린다.
export function withRelated(tree, items) {
  let count = 0;
  walk(tree.root, () => { count += 1; });
  const groups = {};
  for (const x of items || []) if (REL_LISTS[x?.list] && typeof x.title === "string" && x.title) (groups[x.list] ||= []).push(x);
  const names = Object.keys(REL_LISTS).filter((k) => groups[k]);
  if (!names.length) return null;
  const add = 1 + names.length + names.reduce((a, k) => a + groups[k].length, 0);
  if (count + add > MAX_NODES) throw new Error(`연관 논문 가지를 붙이면 노드가 ${count + add}개(상한 ${MAX_NODES}개)`);
  const sec = { id: "rel", kind: "section", label: "연관 논문(OpenAlex)", text: "연관 논문(OpenAlex)", side: "right", children: [] };
  names.forEach((k, i) => {
    const h = { id: `rel.${i + 1}`, kind: "heading", label: REL_LISTS[k], text: REL_LISTS[k], children: [] };
    groups[k].forEach((x, j) => {
      const text = [x.title + (x.year ? ` (${x.year})` : ""), x.venue, x.tier, x.doi ? `DOI ${x.doi}` : null,
        x.cited_by !== null && x.cited_by !== undefined ? `피인용 ${x.cited_by}` : null].filter(Boolean).join(" · ");
      h.children.push({ id: `rel.${i + 1}.${j + 1}`, kind: "leaf", tag: "rel", badge: x.tier || "연관", tags: [], pages: [],
        label: x.title.length > 48 ? `${x.title.slice(0, 47)}…` : x.title, text });
    });
    sec.children.push(h);
  });
  return { ...tree, root: { ...tree.root, children: [...tree.root.children.filter((c) => c.id !== "rel"), sec] } };
}

// initMindmap: 논문 보기 화면의 마인드맵 탭(paper.js가 부른다). 탭이 처음 보일 때 트리를 불러온다.
export function initMindmap({ runId, canExport, goToPage, citekey }) {
  const $ = (id) => document.getElementById(id);
  const panel = $("panelMindmap"), status = $("mmStatus");
  const mm = createMindmap({ svg: $("mmSvg"), detail: $("mmDetail"), goToPage });
  let loaded = false, baseTree = null, baseStatus = "";
  const setStatus = (text, cls = "") => { status.textContent = text; status.className = `mm-status small ${cls}`.trim(); };

  async function load() {
    loaded = true;
    if (!runId) { setStatus("이 논문에는 마인드맵을 만들 해설(공용 기록의 점검 통과본)이 없습니다.", "muted"); return; }
    setStatus("마인드맵을 만드는 중…", "muted");
    try {
      const tree = await getJSON(`/api/mindmap/${encodeURIComponent(runId)}`);
      mm.setTree(tree);
      baseTree = tree;
      const s = tree.stats || {};
      baseStatus = `절 ${s.sections ?? 0} · 잎 ${s.leaves ?? 0} (사실 ${s.fact ?? 0} · 해석 ${s.interp ?? 0} · 배경 ${s.bg ?? 0}) · 해설 노트 구조에서 만든 그림(모델 호출 없음)`;
      setStatus(baseStatus, "muted");
      for (const id of ["mmExpand", "mmCollapse", "mmFit", "mmZoomIn", "mmZoomOut"]) $(id).disabled = false;
      $("mmRelated").disabled = !citekey;
      $("mmExport").hidden = !canExport;
      $("mmExportRelWrap").hidden = !canExport;
    } catch (e) {
      setStatus(`마인드맵을 불러오지 못했습니다: ${e.message}`, "bad");
    }
  }

  $("mmZoomIn").addEventListener("click", () => mm.zoomBy(1.25));
  $("mmZoomOut").addEventListener("click", () => mm.zoomBy(0.8));
  $("mmFit").addEventListener("click", () => mm.fit());
  $("mmExpand").addEventListener("click", () => mm.expandAll());
  $("mmCollapse").addEventListener("click", () => mm.collapseAll());
  $("mmExport").addEventListener("click", async () => {
    const btn = $("mmExport"), msg = $("mmExportMsg");
    btn.disabled = true;
    msg.textContent = "내보내는 중…";
    try {
      const r = await postJSON(`/api/runs/${encodeURIComponent(runId)}/mindmap-export`, { related: $("mmExportRelated").checked });
      const name = String(r.path || "").split(/[\\/]/).pop();
      msg.textContent = (r.action === "exported" ? `노트 폴더/${name}에 내보냄` : `같은 내용이 이미 있음: 노트 폴더/${name}`)
        + (r.log_error ? ` (내보내기 기록을 남기지 못함: ${r.log_error})` : "");
      msg.title = `${r.path || ""} — ${r.reason || ""}${r.log_error ? ` (기록 실패: ${r.log_error})` : ""}`;
    } catch (e) {
      msg.textContent = e.message;
    }
    btn.disabled = false;
  });

  $("mmRelated").addEventListener("change", async (e) => {      // 캐시된 연관 논문만 붙인다(바깥 조회 없음)
    if (!baseTree) return;
    if (!e.target.checked) { mm.setTree(baseTree); setStatus(baseStatus, "muted"); return; }
    try {
      const r = await getJSON(`/api/related/paper/${encodeURIComponent(citekey)}/mindmap`);
      const t = r.found ? withRelated(baseTree, r.items) : null;
      if (!t) {
        e.target.checked = false;
        setStatus("캐시된 연관 논문이 없습니다. 연관 논문 탭에서 먼저 조회하세요(이 토글은 바깥 조회를 하지 않습니다).", "muted");
        return;
      }
      mm.setTree(t);
      setStatus(`${baseStatus} + 연관 논문 가지 ${r.items.length}개(캐시, 탑티어 먼저·목록마다 상위 8개)`, "muted");
    } catch (err) {
      e.target.checked = false;
      setStatus(`연관 논문 가지를 붙이지 못했습니다: ${err.message}`, "bad");
    }
  });

  const onShow = () => {
    if (panel.hidden) return;
    if (!loaded) load();
    else mm.resize();                                                    // 숨어 있는 동안 크기를 못 쟀으면 다시 맞춘다
  };
  new MutationObserver(onShow).observe(panel, { attributes: true, attributeFilter: ["hidden"] });
  new ResizeObserver(() => { if (!panel.hidden && loaded) mm.resize(); }).observe($("mmView"));
  onShow();
  return { setRun(id) {                                                  // 화면에서 해설을 만든 뒤: 앞 run의 선택·안내는 지운다
    runId = id; canExport = true; loaded = false;
    $("mmRelated").checked = false;
    $("mmExportMsg").textContent = "";
    onShow();
  } };
}
