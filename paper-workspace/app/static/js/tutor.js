// 튜터 탭: 지도 → 설명 → 질문 → 한 장 노트. 내가 먼저 설명·답하고 AI는 한 단계씩만 알려 준다.
// 진행은 서버(web/tutor)에 저장되어 다시 열면 이어진다. 서버가 정답이 되는 칸(요점·모범 답안·채점 기준·다음 질문)을 보내지 않는다(app/tutor.py public).
// 모델 출력·내 글·사유는 모두 textContent와 DOM 요소로만 넣는다(HTML 문자열 없음, 링크 없음). 쪽 칩은 PDF의 그 쪽으로 간다.
// 글 칸의 초안은 이 브라우저 탭(sessionStorage)에만 두고, 실패한 호출의 글은 서버 기록(last.text)에서 되살린다.
import { getJSON, postJSON, fmtTime, elapsed, engineName, toolNote, NO_COST } from "./common.js";

const $ = (id) => document.getElementById(id);
const POLL_MS = 1500;
const CONCEPT = { todo: ["설명 전", "muted"], passed: ["통과", "ok"], skipped: ["건너뜀", "muted"], reopen: ["다시 설명", "warn"] };
const LENS = { threat_model: "위협 모델", assumption: "가정", evaluation: "평가", generalization: "일반화" };
const PLACE = { section: "절", paragraph: "문단", figure: "그림", table: "표", equation: "수식", algorithm: "알고리즘", list: "목록", box: "상자", footnote: "각주", caption: "캡션" };
const AI_MADE = "논문에 없음 · AI가 짠 것";
const usd = (v) => `$${Math.round(Number(v || 0) * 100) / 100}`;

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

const badge = (text, cls = "") => el("span", `badge ${cls}`.trim(), text);

function button(text, cls, onClick, title) {
  const b = el("button", `btn small ${cls || ""}`.trim(), text);
  b.type = "button";
  if (title) b.title = title;
  b.addEventListener("click", onClick);
  return b;
}

export function pageChip(page, last, label = "p.") {
  const b = el("button", "ptag ptag-fact", `${label}${page}${last && last !== page ? `–${last}` : ""}`);
  b.type = "button";
  b.dataset.page = String(page);
  b.title = `PDF ${page}쪽 보기`;
  return b;
}

// 힌트 하나: 쪽 칩 + 자리(정해진 종류 + 짧은 이름)만. 무엇이 정답인지는 서버도 보내지 않는다
export function hintItem(h) {
  const li = el("li");
  if (h.yours) li.append(el("q", "tu-yours", h.yours), document.createTextNode(" → "));
  li.append(pageChip(h.page));
  const kind = h.place && PLACE[h.place.kind];
  if (kind) li.append(document.createTextNode(` ${kind}${h.place.label ? ` ${h.place.label}` : ""} 부분을 다시 보세요`));
  else li.append(document.createTextNode(" 그 쪽을 다시 보세요"));
  return li;
}

// 근거 인용: 원문과 맞으면 쪽 칩, 아니면 미확인 표시(U5 '근거 확인 안 됨', U6 '원문에서 확인 못 함')
export function evidenceList(items, unverified) {
  const ul = el("ul", "tu-evidence");
  if (!items || !items.length) { ul.append(el("li", "bad-text", unverified)); return ul; }
  items.forEach((e) => {
    const li = el("li");
    if (e.page >= 1) li.append(pageChip(e.page));
    li.append(document.createTextNode(" "), el("q", "tu-quote", e.quote));
    if (!e.ok) li.append(document.createTextNode(" "), badge(unverified, "bad"));
    ul.append(li);
  });
  return ul;
}

export function attemptView(a, k) {
  const box = el("div", `tu-attempt st-${a.status}`);
  const head = el("div", "tu-row");
  head.append(el("span", "muted small", `${k}번째 설명 · ${fmtTime(a.at)}`));
  if (a.status === "passed") head.append(badge("통과", "ok"));
  else if (a.status === "hidden") head.append(badge("응답을 보여 주지 않음", "bad"));
  else head.append(badge(`틀린 곳 ${a.wrong.length} · 빠진 곳 ${a.missing.length}`, "warn"));
  if (a.reused) head.append(badge("저장된 결과(다시 부르지 않음)", "muted"));
  box.append(head, el("p", "tu-mine", a.text));
  if (a.status === "hidden") box.append(el("div", "error-box small", `AI 응답이 점검에 걸려 보여 주지 않습니다: ${a.reason || "이유 없음"}. 같은 설명을 다시 보내거나 고쳐 보내세요.`));
  [["틀린 곳", a.wrong], ["빠진 곳", a.missing]].forEach(([label, hints]) => {
    if (a.status !== "retry" || !hints.length) return;
    const ul = el("ul", "tu-hints");
    hints.forEach((h) => ul.append(hintItem(h)));
    box.append(el("div", "small tu-sub", `${label} ${hints.length}`), ul);
  });
  return box;
}

export function questionView(q) {
  const box = el("div", `tu-attempt st-${q.passed ? "passed" : "retry"}`);
  const head = el("div", "tu-row");
  head.append(el("strong", null, `Q${q.n}`), el("span", "tu-stars", "★".repeat(q.stars)));
  if (LENS[q.lens]) head.append(badge(LENS[q.lens]));
  box.append(head, el("p", "tu-question", q.question));
  q.answers.forEach((a, i) => {
    const r = el("div", "tu-row");
    r.append(badge(`${a.score}/10`, a.score >= 6 ? "ok" : "bad"), el("span", "muted small", `${i + 1}번째 답 · ${fmtTime(a.at)}`));
    if (a.reused) r.append(badge("저장된 결과", "muted"));
    box.append(r, el("p", "tu-mine", a.text), el("div", "small tu-sub", "채점 근거(원문)"), evidenceList(a.evidence, "근거 확인 안 됨"));
  });
  if (q.key) {
    const det = el("details", "tu-key");
    det.append(el("summary", null, "모범 답안·채점 기준(AI가 씀)"), el("p", null, q.key.answer));
    const ul = el("ul");
    q.key.rubric.forEach((r) => ul.append(el("li", null, r)));
    det.append(ul);
    box.append(det);
  } else if (!q.passed) {
    box.append(el("p", "small muted", "6점 미만이라 모범 답안은 아직 보이지 않습니다. 개념을 다시 설명한 뒤 끝에 다시 묻습니다."));
  }
  return box;
}

// 해설 덮개: 튜터 진행 중이면 해설을 접고, "해설 열기"를 누르면 이 화면(브라우저 탭)에서 열린 채 기억한다. 기능은 막지 않는다
export function initCover({ citekey, panel, cover, open, toTutor, tutorTab }) {
  const key = `pw.tutorOpen.${citekey}`;
  let opened = false, active = false;
  try { opened = sessionStorage.getItem(key) === "1"; } catch { /* 저장소가 막히면 이 화면에서만 기억 */ }
  const apply = () => {
    const on = active && !opened;
    cover.hidden = !on;
    panel.classList.toggle("covered", on);
  };
  open.addEventListener("click", () => {
    opened = true;
    try { sessionStorage.setItem(key, "1"); } catch { /* 무시 */ }
    apply();
    panel.querySelector?.(".note-scroll a, .note-scroll button")?.focus({ preventScroll: true });   // 누른 단추가 사라져도 초점을 잃지 않게
  });
  toTutor.addEventListener("click", () => { tutorTab.click(); tutorTab.focus?.(); });
  return (on) => { active = on; apply(); };
}

export function initTutor({ citekey, detail, goToPage, onActive }) {
  const url = (a) => `/api/tutor/${encodeURIComponent(citekey)}${a ? `/${a}` : ""}`;
  const st = { d: null, warn: [], view: null, concept: null, goal: "present", busy: false, timer: null, drafts: {}, armed: null, codexOn: false, exportMsg: null, sent: null, polled: false };   // sent: 보낸 동작, polled: 호출 중 화면을 이미 그림
  const session = () => st.d?.session || null;
  const DRAFTS = `pw.tutorDrafts.${citekey}`;
  try { st.drafts = JSON.parse(sessionStorage.getItem(DRAFTS) || "{}") || {}; } catch { /* 저장소가 막히면 이 화면에서만 */ }
  const saveDrafts = () => { try { sessionStorage.setItem(DRAFTS, JSON.stringify(st.drafts)); } catch { /* 무시 */ } };

  function setStatus(text, cls = "") {
    $("tuStatus").textContent = text || "";
    $("tuStatus").className = `as-status small ${cls}`.trim();
  }

  // ── 서버 ──
  async function load() {
    clearTimeout(st.timer);
    try {
      st.d = await getJSON(url());
    } catch (e) {                                               // 한 번의 실패로 멈추지 않는다: 호출 중이면 다시 묻고, 아니면 다시 시도 단추
      if (st.busy) {
        setStatus(`진행을 읽지 못해 다시 시도합니다: ${e.message}`, "bad");
        st.timer = setTimeout(load, POLL_MS * 2);
      } else {
        const box = el("div", "error-box", `튜터 진행을 읽지 못했습니다: ${e.message}`);
        box.setAttribute("role", "alert");
        $("tuDoc").replaceChildren(box, button("다시 시도", "", load));
        $("tuForm").hidden = true;
      }
      return;
    }
    const s = session();
    onActive?.(Boolean(s?.active));
    const pending = Boolean(s?.pending);
    if (s?.last?.text) {                                        // 실패한 호출의 글을 되살린다(쓰는 중인 글은 덮지 않음)
      const key = `${s.last.op}:${s.last.target}`;
      if (st.drafts[key] === undefined) { st.drafts[key] = s.last.text; saveDrafts(); }
    }
    if (pending) st.timer = setTimeout(load, POLL_MS);
    if (st.busy && !pending) settled(s);
    st.busy = pending;
    if (pending && st.polled) { renderForm(); return; }         // 기다리는 동안은 다시 그리지 않는다(초점·펼친 칸·고른 글자를 잃지 않게)
    st.polled = pending;
    render();
  }

  // 호출이 끝났다: 결과를 알리고, 실패하면 쓴 글을 되살리고, 끝난 일에 맞는 화면을 보인다
  function settled(s) {
    const last = s?.last, c = s?.concepts.find((x) => x.id === st.concept), act = st.sent;
    st.sent = null;
    if (last) {
      setStatus(last.message, last.status === "cancelled" ? "" : "bad");
      return;
    }
    if (act?.action === "restart") Object.assign(st, { view: null, concept: null, drafts: {}, exportMsg: null });
    let msg = act?.reused ? "저장된 결과를 다시 썼습니다(새 호출 없음)." : "";
    if (act?.action === "explain" && c) {
      msg = c.status === "passed" ? `'${c.name}' 통과했습니다.` : "아직 통과가 아닙니다. 힌트 쪽을 읽고 고쳐서 다시 설명하세요.";
      if (c.status === "passed") { delete st.drafts[act.key]; st.concept = null; }     // 통과가 아니면 쓴 글을 남겨 고치게 한다
    }
    if (act?.action === "answer") { delete st.drafts[act.key]; st.view = "questions"; }  // 점수를 먼저 보인다(6점 미만이면 돌아가기 단추)
    else if (act && !["goal", "verify"].includes(act.action)) st.view = null;
    saveDrafts();
    setStatus(msg);
    if (document.activeElement === document.body && !$("panelTutor").hidden) $("tuScroll").focus({ preventScroll: true });   // 보낼 때 숨은 글 칸의 초점
  }

  async function act(action, body, key) {
    if (st.busy) return;
    st.busy = true;
    setStatus("보내는 중…", "run");
    renderForm();
    try {
      const r = await postJSON(url(action), body);
      st.sent = { action, key, reused: r.reused === true };
      await load();
    } catch (e) {
      st.busy = false;
      await load();
      setStatus(e.message, "bad");
      renderForm();
    }
  }

  // ── 위 막대 ──
  function renderHead() {
    const s = session(), d = st.d;
    const stages = s ? s.stages : [["map", "지도"], ["explain", "설명"], ["questions", "질문"], ["note", "한 장 노트"]].map(([id, label], k) => ({ id, label, state: k ? "todo" : "current", open: !k }));
    $("tuStages").replaceChildren(...stages.map((x, k) => {
      const li = el("li", `tu-stage st-${x.state}`);
      const b = el("button", null, `${x.state === "done" ? "✓" : k + 1} ${x.label}`);
      b.type = "button";
      b.disabled = !x.open;
      b.setAttribute("aria-pressed", String(view() === x.id));
      if (x.state === "current") b.setAttribute("aria-current", "step");
      b.addEventListener("click", () => { st.view = x.id; render(); $("tuScroll").scrollTop = 0; });
      li.append(b);
      return li;
    }));
    $("tuRestart").hidden = !s?.map;
    const u = d.usage, lim = d.limits, line = $("tuLine");
    const over = u.cost_usd >= lim.daily_cost_usd || u.paper_cost_usd >= lim.paper_cost_usd;
    const spent = badge(`오늘 ${usd(u.cost_usd)}/${usd(lim.daily_cost_usd)} · 이 논문 ${usd(u.paper_cost_usd)}/${usd(lim.paper_cost_usd)}`, over ? "bad" : "muted");
    line.replaceChildren(spent);
    if (u.cost_unknown) line.append(badge(`비용 미확인 호출 ${u.cost_unknown}회`, "warn"));
    if (u.codex_calls) line.append(badge(`Codex 호출 ${u.codex_calls}회(${NO_COST})`));
    if (u.agy_calls) line.append(badge(`Gemini(agy) 호출 ${u.agy_calls}회(${NO_COST})`));
    line.append(el("span", "muted", "확인된 비용 기준 임계값(절대 상한 아님)"));
    if (u.unreadable) line.append(badge(`읽지 못한 호출 기록 ${u.unreadable}개(호출로 셈)`, "bad"));
    if (d.archived) line.append(el("span", "muted", `보관된 이전 진행 ${d.archived}개`));
    const warn = [];
    if (d.hold) warn.push(`다음 호출 보류: ${d.hold.reason}`);
    if (!d.runner) warn.push("이 서버에는 튜터 실행기가 없어 보기만 됩니다(다른 서버가 쓰는 중).");
    for (const w of d.model_warnings || []) warn.push(`모델 설정: ${w}`);   // 기본값으로 대신 부른 까닭(AI 모델 설정 화면에서 고친다)
    $("tuWarn").replaceChildren(...warn.map((x) => el("div", "warn-text", x)));
    // 휴대폰 막대: 비용 줄·보류 안내는 ⋯ 안에 있다(js/more.js). 단계 줄에는 오늘 비용만 두고, 보류·임계값 도달은 본문 맨 위에도 보인다
    st.warn = over ? [spent.textContent, ...warn] : warn;
    const cost = usd(u.cost_usd) + (u.cost_unknown ? "+?" : "");        // +?: 금액을 알 수 없는 호출이 있다(임계값은 확인된 비용만 센다)
    $("tuMore").textContent = `${cost} ▾`;
    $("tuMore").setAttribute("aria-label", `오늘 비용 ${cost}${u.cost_unknown ? ` (비용 미확인 호출 ${u.cost_unknown}회)` : ""} · 자세히, 다시 시작`);
  }

  const view = () => {
    const s = session();
    if (!s) return "map";
    const x = s.stages.find((v) => v.id === st.view);
    return x && x.open ? x.id : s.stage;
  };

  // ── 단계별 화면 ──
  function goalPicker(value, onPick, targets) {
    const box = el("fieldset", "tu-goals");
    box.append(el("legend", "small muted", "목표"));
    Object.entries(st.d.goals).forEach(([id, label]) => {
      const l = el("label", "switch"), r = el("input");
      r.type = "radio";
      r.name = "tuGoal";
      r.value = id;
      r.checked = id === value;
      r.disabled = st.busy || Boolean(session()?.questions_ready);   // 질문을 만든 뒤에는 바꾸지 않는다
      r.addEventListener("change", () => onPick(id));
      l.append(r, el("span", null, targets ? `${label} (${targets[id].step}단계)` : label));
      box.append(l);
    });
    return box;
  }

  function renderStart(doc) {
    doc.append(el("h2", null, "내가 먼저 설명하고, AI는 한 단계씩만 알려 줍니다"));
    const ol = el("ol");
    ["지도: 핵심 개념(7개까지)과 이해 사다리 5단계를 받습니다.", "설명: 개념마다 내 말로 2~4문장 설명합니다. AI는 정답 대신 틀린 곳·빠진 곳의 개수와 쪽 힌트만 줍니다.",
      "질문: 지도교수 질문 10개를 쉬운 것부터 하나씩 받습니다. 6점 미만이면 그 개념을 다시 설명하고 끝에 다시 답합니다.", "한 장 노트: 통과한 내 문장만 모으고 근거 원문과 쪽을 붙입니다."].forEach((t) => ol.append(el("li", null, t)));
    doc.append(ol, el("p", "small muted", "하버드 AI 튜터 실험의 설계 원칙(먼저 생각하게 하고 조금씩 알려 주기)만 빌렸으며 같은 학습 효과를 보장하지 않습니다."));
    doc.append(goalPicker(st.goal, (g) => { st.goal = g; }));
    if (!detail.pdf_available) { doc.append(el("div", "error-box", "이 논문의 PDF가 없어 튜터를 시작할 수 없습니다.")); return; }
    const b = button("지도 만들기", "primary", () => act("start", { goal: st.goal }), `${engineName(st.d.limits.engine)}(${toolNote(st.d.limits.engine)}) 1회. 비용이 든다(같은 논문의 저장된 지도가 있으면 다시 부르지 않음)`);
    b.disabled = st.busy || !st.d.runner;
    doc.append(el("p", null), b);
  }

  function renderMap(doc, s) {
    const m = s.map;
    const h = el("div", "tu-row");
    h.append(el("h2", null, "핵심 개념"), badge(`순서: ${AI_MADE}`, "warn"));
    doc.append(h);
    if (m.pages_included && m.pages && m.pages_included < m.pages) doc.append(el("p", "warn-text small", `원문이 길어 p.1~${m.pages_included}까지만 읽고 만들었습니다(전체 ${m.pages}쪽).`));
    const ol = el("ol", "tu-concepts");
    s.concepts.forEach((c) => {
      const li = el("li");
      const r = el("div", "tu-row");
      r.append(el("strong", null, c.name), pageChip(c.first, c.last), badge(...CONCEPT[c.status]));
      li.append(r, el("div", "small muted", `원문 표기: ${c.term}${c.term_found ? "" : " (이 쪽 범위에서 찾지 못함 — 확인 필요)"}`));
      ol.append(li);
    });
    doc.append(ol);
    const h2 = el("div", "tu-row");
    h2.append(el("h2", null, "이해 사다리"), badge(`단계: ${AI_MADE}`, "warn"));
    doc.append(h2);
    const lad = el("ol", "tu-ladder");
    m.ladder.forEach((x) => {
      const li = el("li", x.step === m.target.step ? "target" : null);
      const r = el("div", "tu-row");
      r.append(el("strong", null, `${x.step}단계 ${x.title}`));
      if (x.focus) r.append(badge(x.focus));
      if (x.step === m.target.step) r.append(badge("내 목표", "ok"));
      li.append(r, el("div", null, x.can_do));
      lad.append(li);
    });
    doc.append(lad);
    doc.append(goalPicker(s.goal, (g) => act("goal", { goal: g }), m.targets));
    doc.append(el("p", "small muted", `${st.d.goals[s.goal]}: ${m.target.step}단계까지 — ${m.target.why} (${AI_MADE})`));
    if (s.stage !== "map") doc.append(button("이어 하기", "primary", () => { st.view = null; render(); }));
  }

  function currentConcept(s) {
    return s.concepts.find((c) => c.id === st.concept) || s.concepts.find((c) => c.status === "reopen") || s.concepts.find((c) => c.status === "todo") || s.concepts[0];
  }

  function renderExplain(doc, s) {
    const cur = currentConcept(s);
    const nav = el("div", "tu-nav");
    s.concepts.forEach((c, k) => {
      const b = el("button", `btn small st-${c.status}`, `${c.status === "passed" ? "✓ " : c.status === "reopen" ? "↻ " : ""}${k + 1}`);
      b.type = "button";
      b.append(el("span", "tu-nav-name", `. ${c.name}`));          // 좁은 화면은 번호만 보인다(app.css). 이름은 아래 제목에 있다
      b.setAttribute("aria-label", `${k + 1}. ${c.name} (${CONCEPT[c.status][0]})`);
      b.setAttribute("aria-pressed", String(c.id === cur.id));
      b.addEventListener("click", () => { st.concept = c.id; render(); });
      nav.append(b);
    });
    doc.append(nav);
    const h = el("div", "tu-row");
    h.append(el("h2", null, cur.name), pageChip(cur.first, cur.last), badge(...CONCEPT[cur.status]));
    doc.append(h, el("div", "small muted", `원문 표기: ${cur.term}`));
    if (cur.status === "reopen") doc.append(el("p", "warn-text", `질문 ${cur.reopen_by}에서 6점 미만이라 이 개념으로 돌아왔습니다. 그 쪽을 다시 읽고 새로 설명하세요.`));
    if (cur.status === "todo" && !cur.attempts.length) doc.append(el("p", null, "해설을 보지 말고 내 말로 2~4문장 설명해 보세요. 막히면 쪽 칩을 눌러 원문을 읽습니다."));
    cur.attempts.forEach((a, k) => doc.append(attemptView(a, k + 1)));
    if (s.stage !== "explain") doc.append(button(s.stage === "note" ? "한 장 노트로 가기" : "질문으로 가기", "primary", () => { st.view = null; render(); }));
  }

  function renderQuestions(doc, s) {
    if (!s.questions_ready) {
      doc.append(el("h2", null, "지도교수 질문 10개"), el("p", null, "목표에 맞춰 쉬운 것(★1)부터 어려운 것(★5) 순서로 하나씩 묻습니다. 위협 모델·가정·평가·일반화 관점을 섞습니다."));
      const b = button("질문 만들기", "primary", () => act("questions"), `${engineName(st.d.limits.engine)}(${toolNote(st.d.limits.engine)}) 1회. 비용이 든다(저장된 질문이 있으면 다시 부르지 않음)`);
      b.disabled = st.busy || !st.d.runner;
      doc.append(b);
      return;
    }
    const passed = s.asked.filter((q) => q.passed).length;
    doc.append(el("p", "small muted", `${s.question_total}개 중 답함 ${s.asked.length} · 6점 이상 ${passed}`));
    const reopened = s.concepts.filter((c) => c.status === "reopen");
    if (reopened.length) {
      const box = el("div", "tu-attempt st-retry");
      box.append(el("p", "warn-text", "6점 미만인 질문이 있어 개념을 다시 설명해야 합니다. 다시 통과하거나 건너뛰면 질문을 이어 하고, 낮은 질문은 끝에 다시 묻습니다."));
      reopened.forEach((c) => box.append(button(`'${c.name}' 설명으로 돌아가기`, "primary", () => { st.concept = c.id; st.view = "explain"; render(); })));
      doc.append(box);
    }
    if (s.question) {
      const q = s.question, box = el("div", "tu-attempt tu-current");
      const head = el("div", "tu-row");
      head.append(el("strong", null, `Q${q.n}`), el("span", "tu-stars", "★".repeat(q.stars)));
      if (LENS[q.lens]) head.append(badge(LENS[q.lens]));
      if (q.retry) head.append(badge("다시 묻는 질문", "warn"));
      box.append(head, el("p", "tu-question", q.question));
      doc.append(box);
    }
    [...s.asked].reverse().forEach((q) => doc.append(questionView(q)));
    if (s.asked.length) doc.append(codexBox(s));
  }

  function codexBox(s) {
    const det = el("details", "tu-codex");
    det.open = st.codexOn || s.verifications.length > 0 || !!st.d.limits.pair_problem;   // 막힌 까닭이 접힌 칸에 숨지 않게
    const lim = st.d.limits, by = engineName(lim.engine), ve = engineName(lim.verify_engine);
    det.append(el("summary", null, `${ve} 표본 검증(기본 꺼짐)`));
    det.append(el("p", "small muted", `채점된 답 최대 ${lim.verify_max}건을 ${ve}(${lim.verify_model}, ${lim.verify_engine === "codex" ? "읽기 전용" : lim.verify_engine === "agy" ? "도구 거부 규칙·출력 감사, 답한 모델 미확인" : "도구 없음"})가 원문만 보고 ${by} 점수를 모른 채 따로 채점합니다. 논문마다 하루 1회. ` +
      (lim.verify_engine === "codex" ? `Codex 비용은 Claude 비용과 따로이며 금액을 알 수 없어 토큰 수만 적습니다(${NO_COST}).`
        : lim.verify_engine === "agy" ? `Gemini(agy) 비용은 금액을 알 수 없어 토큰 수만 적습니다(${NO_COST}).` : `Claude로 검증하면 1회 비용 상한 $${lim.verify_budget_usd}, 튜터 비용과 함께 셉니다.`)));
    const l = el("label", "switch"), c = el("input");
    c.type = "checkbox";
    c.checked = st.codexOn;
    const b = button(`${ve} 표본 검증`, "", () => act("verify"));
    const enable = () => { b.disabled = !st.codexOn || st.busy || !st.d.runner || st.d.usage.verify_today >= 1 || !!lim.pair_problem; };
    c.addEventListener("change", () => { st.codexOn = c.checked; enable(); });
    enable();
    l.append(c, el("span", null, "켜기"));
    const row = el("div", "tu-row");
    row.append(l, b);
    if (st.d.usage.verify_today >= 1) row.append(el("span", "small muted", "오늘은 이미 했습니다."));
    if (lim.pair_problem) det.append(el("p", "small error-box", lim.pair_problem));   // 같은 엔진이면 서버도 400으로 거절한다
    det.append(row);
    [...s.verifications].reverse().forEach((v) => {
      det.append(el("div", "small tu-sub", `${fmtTime(v.at)} · ${v.engine === "agy" ? "검증 엔진 Gemini(agy, 모델 미확인)" : engineName(v.engine || "codex")} ${v.model || ""}${v.tokens?.tokens_used ? ` · 토큰 ${v.tokens.tokens_used}` : ""}`));
      const ul = el("ul");
      v.items.forEach((x) => {
        const li = el("li"), diff = x.claude == null ? null : x.score - x.claude;
        li.append(el("span", null, `Q${x.n}: ${by} ${x.claude ?? "?"} · ${engineName(v.engine || "codex")} ${x.score} `), badge(diff === null ? "차이 모름" : diff === 0 ? "같음" : `차이 ${diff > 0 ? "+" : ""}${diff}`, diff !== null && Math.abs(diff) >= 3 ? "bad" : "muted"));
        li.append(evidenceList(x.evidence, "근거 확인 안 됨"));
        ul.append(li);
      });
      det.append(ul);
    });
    return det;
  }

  function renderNote(doc, s) {
    const n = s.note;
    const h = el("div", "tu-row");
    h.append(el("h2", null, "한 장 노트"), badge("내 문장만 · AI 요약 아님"));
    doc.append(h, el("p", "small muted", "통과한 내 설명과 6점 이상 답만 모았습니다. 근거 인용은 기계로 원문과 대조했고, 마지막 확인은 칩을 눌러 PDF에서 직접 하세요."));
    if (!n.concepts.length) doc.append(el("p", "muted", "아직 통과한 설명이 없습니다."));
    n.concepts.forEach((c) => {
      const r = el("div", "tu-row");
      r.append(el("h3", null, c.name), pageChip(c.first, c.last));
      doc.append(r, el("p", "tu-mine", c.text), el("div", "small tu-sub", "근거 원문"), evidenceList(c.evidence, "원문에서 확인 못 함"));
    });
    if (n.answers.length) doc.append(el("h2", null, "질문과 내 답"));
    n.answers.forEach((a) => {
      doc.append(el("h3", null, `Q${a.n} ${"★".repeat(a.stars)} ${a.score}/10`), el("p", "tu-question", a.question), el("p", "tu-mine", a.text),
        el("div", "small tu-sub", "근거 원문"), evidenceList(a.evidence, "원문에서 확인 못 함"));
    });
    if (n.open.length) {
      doc.append(el("h2", null, "아직 통과하지 않은 것"));
      const ul = el("ul", "muted");
      n.open.forEach((x) => ul.append(el("li", null, x)));
      doc.append(ul);
    }
    const row = el("div", "tu-row"), msg = el("span", "small muted", st.exportMsg || "");
    const b = button("노트 폴더로 내보내기", "", async () => {
      b.disabled = true;
      msg.textContent = "내보내는 중…";
      try {
        const r = await postJSON(url("export"));
        const name = String(r.path || "").split(/[\\/]/).pop();
        st.exportMsg = r.action === "exported" ? `노트 폴더/${name}에 내보냄` : `이미 있음: 노트 폴더/${name}`;
      } catch (e) { st.exportMsg = e.message; }
      msg.textContent = st.exportMsg;
      b.disabled = false;
    }, "노트 폴더/<citekey>-tutor.md에 새 파일로 둔다(덮어쓰지 않고, 같은 내용이면 건너뜀). 인용은 PDF로 다시 대조한다");
    b.disabled = !n.concepts.length;
    row.append(b, msg);
    doc.append(row);
  }

  // ── 글 칸 ──
  function formTarget() {
    const s = session();
    if (!s?.map || st.busy) return null;
    const v = view();
    if (v === "explain") {
      const c = currentConcept(s);
      return c.status === "passed" ? null : { op: "explain", target: c.id, key: `explain:${c.id}`, label: `'${c.name}'을(를) 내 말로 2~4문장 설명`, send: "확인받기", skip: c.status !== "skipped", body: (t) => ({ concept: c.id, text: t }) };
    }
    if (v === "questions" && s.question) return { op: "answer", target: s.question.n, key: `grade:${s.question.n}`, label: `Q${s.question.n}에 답하기`, send: "답하기", skip: false, body: (t) => ({ n: s.question.n, text: t }) };
    return null;
  }

  function renderForm() {
    const s = session(), t = formTarget(), pend = s?.pending;
    $("tuForm").hidden = !t && !st.busy && !$("tuStatus").textContent;
    $("tuText").hidden = $("tuLabel").hidden = $("tuCount").hidden = !t;
    $("tuSend").hidden = !t;
    $("tuSkip").hidden = !t?.skip;
    $("tuCancel").hidden = !pend;
    $("tuSend").disabled = !st.d?.runner;
    if (t) {
      $("tuLabel").textContent = $("tuText").placeholder = t.label;   // 휴대폰 폭은 라벨 줄 대신 칸 안 안내로 보인다(app.css)
      $("tuSend").textContent = t.send;
      $("tuText").maxLength = st.d.limits.text_chars;
      if ($("tuText").dataset.key !== t.key) {                  // 다른 개념·질문으로 바뀌었을 때만 칸을 바꾼다(쓰는 중인 글을 지우지 않게)
        $("tuText").dataset.key = t.key;
        $("tuText").value = st.drafts[t.key] || "";
      }
    } else {
      $("tuText").dataset.key = "";
    }
    $("tuCount").textContent = `${$("tuText").value.length}/${$("tuText").maxLength}`;
    $("tuElapsed").textContent = pend ? elapsed(pend.at) : "";   // 초는 읽어 주지 않는 칸에(상태 줄은 바뀔 때만 읽힌다)
    const run = pend ? `${pend.label} 중${st.d.current?.cancel ? " · 취소하는 중" : ""}` : "";
    if (run && $("tuStatus").textContent !== run) setStatus(run, "run");
  }

  function render() {
    const s = session(), v = view(), doc = document.createDocumentFragment(), active = document.activeElement;
    const focus = $("tuStages").contains(active) ? "stage" : $("tuDoc").contains(active) ? "doc" : null;
    renderHead();
    st.warn.forEach((x) => doc.append(el("p", "tu-phone-warn warn-text small", x)));
    const last = s?.last, at = last && { map: "map", explain: "explain" }[last.op] || "questions";
    if (last && !st.busy && at === v && last.status !== "hidden" && (last.op !== "explain" || currentConcept(s).id === last.target)) {
      const box = el("div", last.status === "cancelled" ? "as-note small muted" : "error-box small", `앞 호출: ${last.message}`);
      box.setAttribute("role", "alert");
      doc.append(box);
    }
    if (!s || !s.map) renderStart(doc);
    else ({ map: renderMap, explain: renderExplain, questions: renderQuestions, note: renderNote })[v](doc, s);
    $("tuDoc").replaceChildren(doc);
    renderForm();
    const back = focus === "doc" && $("tuDoc").querySelector('.tu-nav [aria-pressed="true"]') || focus && $("tuStages").querySelector('[aria-pressed="true"]');
    if (back) back.focus({ preventScroll: true });             // 다시 그리면서 사라진 단추 대신 같은 자리의 단추로
  }

  $("tuText").addEventListener("input", () => {
    st.drafts[$("tuText").dataset.key] = $("tuText").value;
    saveDrafts();
    $("tuCount").textContent = `${$("tuText").value.length}/${$("tuText").maxLength}`;
  });
  $("tuText").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); $("tuForm").requestSubmit(); }
  });
  $("tuForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const t = formTarget(), text = $("tuText").value.trim();
    if (!t) return;
    if (!text) { setStatus("글을 적어 주세요.", "bad"); return; }
    if (t.op === "explain") st.concept = t.target;
    act(t.op, t.body(text), t.key);
  });
  $("tuSkip").addEventListener("click", () => { const t = formTarget(); if (t) { st.concept = null; act("skip", { concept: t.target }); } });
  $("tuCancel").addEventListener("click", async () => {
    $("tuCancel").disabled = true;
    try { await postJSON(url("cancel")); } catch (e) { setStatus(e.message, "bad"); }
    $("tuCancel").disabled = false;
  });
  $("tuRestart").addEventListener("click", () => {                // 두 번 눌러 확인
    const b = $("tuRestart");
    if (!st.armed) {
      st.armed = setTimeout(() => { st.armed = null; b.textContent = "다시 시작"; b.classList.remove("danger"); }, 4000);
      b.textContent = "기록을 보관하고 다시 시작?";
      b.classList.add("danger");
      return;
    }
    clearTimeout(st.armed);
    st.armed = null;
    b.textContent = "다시 시작";
    b.classList.remove("danger");
    act("restart");
  });
  $("tuDoc").addEventListener("click", (e) => {
    const chip = e.target.closest("button.ptag-fact[data-page]");
    if (!chip) return;
    $("tuDoc").querySelectorAll(".ptag-fact.active").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    goToPage(Number(chip.dataset.page));
  });
  $("tuForm").hidden = true;
  return load();
}
