// 연구 아이디어 화면. 논문 1~5편을 골라 paper_run ideas(서버 app/ideas.py)로 아이디어를 만들고,
// 저장한 기록을 다시 열거나 지운다. 모델 출력·제목·사유는 모두 textContent와 DOM 요소로만 넣는다(HTML 문자열을 넣지 않음, XSS 방지).
// 링크는 이 서버의 논문 보기(/paper/<citekey>#page=N)만 만들고 citekey는 encodeURIComponent로 넣는다(바깥 주소를 만들지 않음).
// 서버 쪽 경계(호출 직전 예약·하루 상한·한 번에 1건·취소·LAN 로그인)는 app/ideas.py와 server.py guard.
import { getJSON, postJSON, fmtTime, elapsed, engineName, toolNote, costNote } from "./common.js";
import { initFontSize } from "./view.js";

const $ = (id) => document.getElementById(id);
const TAG_RE = /\[(?:사실-P([1-5])-p\.(\d+)|해석|제안)\]/g;   // paper-pipeline ideas_check.IDEA_TAG_RE와 같은 식
const BOLD_RE = /\*\*([^*\n]+)\*\*/g;
const LIST_RE = /^(\s*)(?:([-*+])|(\d+)[.)])\s+(.*)$/;
const HEAD_RE = /^(#{1,6})\s+(\S.*)$/;
const SELF_EVAL = "탑티어 기준 자가 평가(일반 기준)";
export const POLL_MS = 2000;
export const STATUS = { pending: ["만드는 중", "run"], generated: ["만듦", "ok"], failed: ["실패", "bad"], cancelled: ["취소", "muted"], lost: ["중단(결과 모름)", "warn"] };
const CHECK_SCOPE = "이 점검은 구조·태그 형식·쪽 범위·인용 허용 목록(고른 논문·캐시된 연관 논문 밖의 논문·DOI)·자가 평가 형식만 봅니다. 문장의 내용이 원문과 맞는지, 아이디어가 타당한지는 보증하지 않습니다.";
const DISCLAIMER = "AI 자가 평가(일반 기준) — 실제 심사 결과가 아닙니다. 학회별 공식 심사 양식이 아니라 공개된 일반 기준으로 매겼습니다.";
const KIND = { gaps: "읽은 논문 · 빈틈 후보", reading: "읽은 논문 · 아이디어" };   // 읽은 논문 비교(/reading)에서 만든 기록
export const usd = (v) => `$${Math.round(Number(v) * 10000) / 10000}`;
export const CRITERIA = ["새로움", "의의·영향", "기술적 타당성", "평가의 충실성", "실현 가능성"];   // 서버 JSON은 키를 정렬하므로 순서는 여기서 정한다
// 주 모델: paper_run이 알린 main_model, 없으면(수정 전 기록) 요청 모델 이름이 든 것, 그다음 첫 칸
export const mainModel = (r) => r.main_model || (r.models || []).find((m) => r.model && m.includes(r.model)) || r.models?.[0] || r.model;

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

export function badge(text, cls = "") {
  return el("span", `badge ${cls}`.trim(), text);
}

export function paperLink(ck, page, text) {
  const a = el("a", null, text);
  a.href = `/paper/${encodeURIComponent(ck)}` + (page ? `#page=${page}` : "");
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

// [해석]·[제안] 칩(근거 번호가 없는 태그)
export function plainChip(tag) {
  const s = el("span", `ptag ${tag === "[해석]" ? "ptag-interp" : "ptag-prop"}`, tag.slice(1, -1));
  s.title = tag === "[해석]" ? "AI의 풀이·평가(원문 근거 아님)" : "새로 제안하는 연구 아이디어(원문에 없는 내용)";
  return s;
}

// [사실-Pk-p.N] 칩. papers: [{label, citekey, pages_included}]
function pageChip(m, papers) {
  if (!m[1]) return plainChip(m[0]);
  const k = Number(m[1]), page = Number(m[2]);
  const p = papers[k - 1];
  const max = p && p.pages_included;
  let chip;
  if (p && page >= 1 && (!max || page <= max)) {
    chip = paperLink(p.citekey, page, "");
    chip.title = `${p.citekey} PDF ${page}쪽 보기(새 탭)`;
  } else {
    chip = el("span");
    chip.title = p ? `쪽 범위 밖(P${k}는 p.1~${max}까지 넣음)` : `고르지 않은 논문 번호 P${k}`;
  }
  chip.className = "ptag ptag-fact" + (chip.tagName === "A" ? "" : " ptag-bad");
  chip.append(el("span", "ptag-k", `P${k}`), document.createTextNode(`p.${page}`));
  return chip;
}

// 글 한 줄 → 텍스트 노드 + 굵게 + 태그 칩(tags = { re, chip }). tags.wrap(태그, 앞 글) → [감싸지 않을 길이, 감쌀 요소] 또는 null, tags.after(태그들) → 줄 끝에 붙일 요소 또는 null
function inline(parent, line, tags) {
  const found = [...line.matchAll(tags.re)];
  let last = 0;
  const text = (s, into = parent) => {
    let k = 0;
    for (const m of s.matchAll(BOLD_RE)) {
      if (m.index > k) into.append(document.createTextNode(s.slice(k, m.index)));
      into.append(el("strong", null, m[1]));
      k = m.index + m[0].length;
    }
    if (k < s.length) into.append(document.createTextNode(s.slice(k)));
  };
  for (const m of found) {
    const seg = line.slice(last, m.index), w = tags.wrap?.(m, seg);
    text(w ? seg.slice(0, w[0]) : seg);
    if (w) { parent.append(w[1]); text(seg.slice(w[0]), w[1]); }
    parent.append(tags.chip(m));
    last = m.index + m[0].length;
  }
  if (last < line.length) text(line.slice(last));
  const more = tags.after?.(found);
  if (more) parent.append(more);
}

// 아이디어 글(Markdown 제목·문단·목록만) → DOM. 그 밖의 문법은 글자 그대로 보인다. 자가 평가 절 앞에는 안내를 붙인다.
// tags: 다른 태그를 쓰는 글(읽은 논문 비교)의 { re, chip, wrap, after }. heading: 제목마다 부르는 함수(요소, 글)
export function renderIdeas(text, papers = [], tags = { re: TAG_RE, chip: (m) => pageChip(m, papers) }, heading = null) {
  const box = el("div", "id-body");
  let list = null, sub = null, lastLi = null;
  for (const raw of String(text || "").split("\n")) {
    const line = raw.trimEnd();
    if (!line.trim()) { sub = null; continue; }
    const h = line.trim().match(HEAD_RE);
    if (h) {
      list = sub = lastLi = null;
      const level = Math.min(h[1].length + 1, 6);               // 화면의 h2(결과 제목) 아래에 둔다
      if (h[1].length === 3 && h[2].trim() === SELF_EVAL) box.append(el("div", "id-selfeval-note small", DISCLAIMER));
      box.append(el(`h${level}`, `id-h${h[1].length}`, h[2]));
      heading?.(box, h[2]);
      continue;
    }
    const m = line.match(LIST_RE);
    if (m) {
      const indent = m[1].replace(/\t/g, "    ").length;
      const kind = m[3] ? "ol" : "ul";
      const li = el("li");
      inline(li, m[4], tags);
      if (indent >= 2 && lastLi) {
        if (!sub || sub.tagName.toLowerCase() !== kind) { sub = el(kind); lastLi.append(sub); }
        sub.append(li);
      } else {
        if (!list || list.tagName.toLowerCase() !== kind) { list = el(kind); box.append(list); }
        list.append(li);
        lastLi = li;
        sub = null;
      }
    } else {
      list = sub = lastLi = null;
      const p = el("p");
      inline(p, line.trim(), tags);
      box.append(p);
    }
  }
  return box;
}

function init() {
  initFontSize($("fontSize"));                              // 본문 글자 크기(작게·보통·크게)
  const st = { cands: [], chosen: [], max: 5, records: [], current: null, openId: null, timer: null, delArm: null, rec: null };

  // ── 고르기 ──
  function renderChosen() {
    const box = $("chosen");
    box.replaceChildren();
    if (!st.chosen.length) box.append(el("span", "empty", "아직 고른 논문이 없습니다."));
    st.chosen.forEach((ck, i) => {
      const c = st.cands.find((x) => x.citekey === ck);
      const chip = el("span", "id-chip");
      chip.append(el("b", null, `P${i + 1}`), el("span", "id-chip-t", c ? c.title : ck));
      const x = el("button", "btn ghost small", "빼기");
      x.type = "button";
      x.setAttribute("aria-label", `P${i + 1} ${ck} 빼기`);
      x.addEventListener("click", () => toggle(ck));
      chip.append(x);
      box.append(chip);
    });
    $("go").disabled = !st.chosen.length || !!st.current;
  }

  function toggle(ck) {
    const i = st.chosen.indexOf(ck);
    if (i >= 0) st.chosen.splice(i, 1);
    else if (st.chosen.length < st.max) st.chosen.push(ck);
    else { $("msg").textContent = `논문은 ${st.max}편까지 고를 수 있습니다.`; return; }
    $("msg").textContent = "";
    renderChosen();
    renderCands();
  }

  function renderCands() {
    const q = $("q").value.trim().toLowerCase();
    const ul = $("cands");
    ul.replaceChildren();
    const rows = st.cands.filter((c) => !q || `${c.citekey} ${c.title} ${(c.authors || "")}`.toLowerCase().includes(q));
    if (!rows.length) ul.append(el("li", "empty", q ? "검색 결과가 없습니다." : "PDF가 있는 논문이 없습니다."));
    for (const c of rows.slice(0, 200)) {
      const li = el("li");
      const lab = el("label", "id-cand");
      const cb = el("input");
      cb.type = "checkbox";
      cb.checked = st.chosen.includes(c.citekey);
      cb.disabled = !cb.checked && st.chosen.length >= st.max;
      cb.addEventListener("change", () => toggle(c.citekey));
      const body = el("span", "id-cand-b");
      body.append(el("span", "id-cand-t", c.title), el("span", "id-cand-m small muted",
        [c.citekey, c.year, c.venue].filter(Boolean).join(" · ")));
      const tags = el("span", "id-cand-tags");
      if (c.explain) tags.append(badge("해설", "ok"));
      if (c.translation) tags.append(badge("번역", "ok"));
      if (c.upload) tags.append(badge("업로드"));
      body.append(tags);
      lab.append(cb, body);
      li.append(lab);
      ul.append(li);
    }
    if (rows.length > 200) ul.append(el("li", "empty", `앞 200편만 보입니다(${rows.length}편). 검색으로 좁히세요.`));
  }

  // ── 목록·상태 ──
  function renderSaved() {
    const ol = $("saved");
    ol.replaceChildren();
    if (!st.records.length) ol.append(el("li", "empty", "아직 기록이 없습니다."));
    for (const r of st.records) {
      const li = el("li", r.id === st.openId ? "active" : "");
      const [label, cls] = STATUS[r.status] || [r.status, ""];
      const head = el("div", "id-saved-h");
      head.append(badge(label, cls));
      if (KIND[r.kind]) head.append(badge(KIND[r.kind]));
      if (r.status === "generated") head.append(badge(r.check_pass ? "점검 통과" : "점검 불통과", r.check_pass ? "ok" : "bad"));
      head.append(el("span", "small muted", fmtTime(r.created)));
      const t = el("div", "id-saved-t", (r.papers || []).map((p) => `${p.label} ${p.citekey}`).join(" · "));
      const m = el("div", "small muted", [mainModel(r), r.cost_usd != null ? usd(r.cost_usd) : "비용 미확인",
        r.count ? `${r.count}개` : null].filter(Boolean).join(" · "));
      const acts = el("div", "id-saved-a");
      const open = el("button", "btn small", "열기");
      open.type = "button";
      open.addEventListener("click", () => openRecord(r.id));
      const del = el("button", "btn small danger", st.delArm === r.id ? "정말 삭제?" : "삭제");
      del.type = "button";
      del.disabled = r.status === "pending";
      del.addEventListener("click", () => delRecord(r.id));
      acts.append(open, del);
      li.append(head, t, m, acts);
      ol.append(li);
    }
  }

  async function refresh() {
    let d;
    try {
      d = await getJSON("/api/ideas");
    } catch (e) {
      $("msg").textContent = `목록을 읽지 못했습니다: ${e.message}`;
      return;
    }
    st.records = d.records || [];
    st.current = d.current || null;
    if (d.limits) {
      st.max = d.limits.max_papers;
      $("maxPapers").textContent = String(st.max);
      $("limitsNote").textContent = `한 번에 1건, ${engineName(d.limits.engine)}(${d.limits.model}) 1회·${toolNote(d.limits.engine)}(다시 부르지 않음), 시간 상한 ${d.limits.timeout_seconds}초. ` +
        `하루 ${d.limits.daily_calls}회·확인된 비용 ${usd(d.limits.daily_cost_usd)}에 이르면 다음 생성을 받지 않습니다(임계값, 절대 청구 상한 아님). ` +
        "실행 중에도 \"취소\"로 끝낼 수 있습니다(그때까지의 비용은 듭니다)." + costNote(d.limits.engine);
    }
    if (d.usage) $("usage").textContent = `· 오늘 ${d.usage.calls}회 · 확인된 비용 ${usd(d.usage.cost_usd)}` +
      (d.usage.cost_unknown ? ` · 비용 미확인 ${d.usage.cost_unknown}회` : "");
    if (!d.runner) $("msg").textContent = "이 서버는 지금 아이디어 실행기가 없습니다(기록 보기만).";
    if (d.hold) $("msg").textContent = `다음 생성 보류: ${d.hold.reason}`;
    $("cancel").hidden = !st.current;
    renderSaved();
    renderChosen();
    if (st.current && st.current.id === st.openId) showRunning();
    else if (st.openId && st.rec && st.rec.status === "pending") await openRecord(st.openId);
    clearTimeout(st.timer);
    if (st.current) st.timer = setTimeout(refresh, POLL_MS);
  }

  function showRunning() {
    const cur = st.current;
    $("msg").textContent = `만드는 중 · ${elapsed(cur.started)}${cur.cancel ? " · 취소 요청함" : ""}`;
  }

  // ── 결과 ──
  function renderRecord(rec) {
    st.rec = rec;
    $("result").hidden = false;
    const [label, cls] = STATUS[rec.status] || [rec.status, ""];
    const bs = $("resBadges");
    bs.replaceChildren(badge(label, cls));
    const chk = rec.check;
    if (rec.status === "generated" && chk) {
      const b = badge(chk.pass ? "태그·인용 점검 통과" : "태그·인용 점검 불통과", chk.pass ? "ok" : "bad");
      b.title = CHECK_SCOPE;
      bs.append(b);
    }
    const meta = $("resMeta");
    meta.replaceChildren();
    const papers = rec.papers || [];
    const pl = el("ul", "id-papers");
    for (const p of papers) {
      const li = el("li");
      li.append(el("b", null, p.label), document.createTextNode(" "), paperLink(p.citekey, null, p.citekey),
        document.createTextNode(` — ${p.title}`));
      const notes = [];
      if (p.pages) notes.push(`원문 ${p.pages}쪽${p.paper_truncated ? ` 중 p.1~${p.pages_included}만 넣음` : ""}`);
      notes.push(p.explain_run ? `해설 참고${p.explain_truncated ? "(잘림)" : ""}` : "해설 없음");
      notes.push(p.translate_run ? `번역 참고${p.translation_truncated ? "(잘림)" : ""}` : "번역 없음");
      notes.push(`연관 서지 ${p.related_cache ?? 0}개`);
      li.append(el("span", "muted", ` (${notes.join(" · ")})`));
      pl.append(li);
    }
    const line = el("div", "id-meta-line");
    line.append(el("span", null, fmtTime(rec.created)),
      el("span", null, `모델 ${mainModel(rec) || "?"}${rec.models && rec.models.length > 1 ? ` (CLI 사용: ${rec.models.join(", ")})` : ""}`),
      el("span", null, rec.cost_usd != null ? `비용 ${usd(rec.cost_usd)}` : "비용 미확인"),
      el("span", null, rec.wall_seconds != null ? `${rec.wall_seconds}초` : rec.status === "pending" ? `경과 ${elapsed(rec.created)}` : ""),
      el("span", null, `연구 맥락 ${rec.context ? (rec.context.rq ? "넣음" : "안 넣음") : rec.use_rq ? "넣기" : "안 넣음"}`),
      el("span", null, `연관 서지 ${rec.related_count ?? 0}개(캐시만)`));
    meta.append(line, pl, el("div", "id-msg", rec.message || ""));
    const scores = chk?.stats?.ideas || [];
    if (scores.length) {
      const sc = el("ul", "id-scores");
      for (const i of scores) {
        const vals = CRITERIA.filter((k) => i.scores && k in i.scores).map((k) => `${k} ${i.scores[k]}`).join(" · ");
        sc.append(el("li", null, `아이디어 ${i.n}. ${i.title}${vals ? ` — 자가 평가: ${vals}` : ""}`));
      }
      meta.append(sc);
    }
    const warn = [...(rec.warnings || []), ...(rec.context?.warnings || [])];
    const box = $("resCheck");
    box.replaceChildren();
    if (chk && (chk.errors.length || chk.warnings.length) || warn.length) {
      const d = el("details", chk && !chk.pass ? "id-check-bad" : "");
      d.open = !!(chk && !chk.pass);
      d.append(el("summary", null, `점검 오류 ${chk ? chk.errors.length : 0} · 경고 ${(chk ? chk.warnings.length : 0) + warn.length}`));
      const ul = el("ul", "small");
      for (const e of chk ? chk.errors : []) ul.append(el("li", "bad-text", e));
      for (const w of [...(chk ? chk.warnings : []), ...warn]) ul.append(el("li", "muted", w));
      d.append(ul, el("p", "small muted", CHECK_SCOPE));
      box.append(d);
    }
    const doc = $("resDoc");
    doc.replaceChildren();
    if (rec.text) doc.append(renderIdeas(rec.text, papers));
    else if (rec.status === "pending") doc.append(el("p", "empty", "만드는 중입니다. 몇 분 걸릴 수 있습니다."));
    else doc.append(el("p", "empty", "만들어진 글이 없습니다."));
  }

  async function openRecord(id) {
    if (st.records.find((r) => r.id === id)?.kind) {           // 읽은 논문 비교에서 만든 기록은 그 화면에서 연다
      location.assign(`/reading?rec=${encodeURIComponent(id)}`);
      return;
    }
    st.openId = id;
    try {
      renderRecord(await getJSON(`/api/ideas/${encodeURIComponent(id)}`));
    } catch (e) {
      $("msg").textContent = `기록을 열지 못했습니다: ${e.message}`;
    }
    renderSaved();
  }

  async function delRecord(id) {
    if (st.delArm !== id) {
      st.delArm = id;
      renderSaved();
      setTimeout(() => { if (st.delArm === id) { st.delArm = null; renderSaved(); } }, 4000);
      return;
    }
    st.delArm = null;
    try {
      await postJSON(`/api/ideas/${encodeURIComponent(id)}/delete`, {});
      if (st.openId === id) { st.openId = null; st.rec = null; $("result").hidden = true; }
      $("msg").textContent = "기록을 지웠습니다.";
    } catch (e) {
      $("msg").textContent = `지우지 못했습니다: ${e.message}`;
    }
    await refresh();
  }

  $("q").addEventListener("input", renderCands);
  $("go").addEventListener("click", async () => {
    $("go").disabled = true;
    $("msg").textContent = "요청 중…";
    try {
      const r = await postJSON("/api/ideas", { citekeys: st.chosen, use_rq: $("useRq").checked, count: Number($("count").value) });
      st.openId = r.id;
      await openRecord(r.id);
      await refresh();
    } catch (e) {
      $("msg").textContent = `시작하지 못했습니다: ${e.message}`;
      renderChosen();
    }
  });
  $("cancel").addEventListener("click", async () => {
    if (!st.current) return;
    try {
      await postJSON(`/api/ideas/${encodeURIComponent(st.current.id)}/cancel`, {});
      $("msg").textContent = "취소를 요청했습니다.";
    } catch (e) {
      $("msg").textContent = `취소하지 못했습니다: ${e.message}`;
    }
    await refresh();
  });

  (async () => {
    try {
      st.cands = (await getJSON("/api/ideas/candidates")).papers || [];
    } catch (e) {
      $("cands").replaceChildren(el("li", "error-box", `논문 목록을 읽지 못했습니다: ${e.message}`));
    }
    renderCands();
    await refresh();
    const first = st.current && !st.current.kind ? st.current.id : st.records.find((r) => !r.kind)?.id;
    if (first) await openRecord(first);
  })();
}

if (typeof document !== "undefined" && document.getElementById("cands")) init();
