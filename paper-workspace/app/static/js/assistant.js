// 조교 탭: 지금 논문에 대해 묻고 답한다. 조교는 config/assistants.yaml에서 정하고 대화 중에도 바꿀 수 있다.
// 답의 [사실-p.N]은 칩으로 보이고 누르면 왼쪽 PDF가 그 쪽으로 간다. [해석]·[배경]은 해설과 같은 모양이다.
// 모델 출력·질문·사유는 모두 textContent와 DOM 요소로만 넣는다(HTML 문자열로 넣지 않고 링크도 만들지 않음, XSS 방지).
// 서버 쪽 경계(호출 직전 예약·대화당 상한·한 번에 1건·취소·LAN 로그인)는 app/assistant.py와 server.py guard.
import { getJSON, postJSON, fmtTime, elapsed } from "./common.js";
import { autoGrow } from "./view.js";

const $ = (id) => document.getElementById(id);
const TAG_RE = /\[(?:사실-p\.(\d+)|해석|배경)\]/g;            // 해설과 같은 식(notes.TAG_RE·explain_check.TAG_RE)
const BOLD_RE = /\*\*([^*\n]+)\*\*/g;
const LIST_RE = /^(\s*)(?:([-*+])|(\d+)[.)])\s+(.*)$/;
const POLL_MS = 1500;
const STATUS = { pending: ["답하는 중", "run"], answered: ["답함", "ok"], failed: ["실패", "bad"], cancelled: ["취소", "muted"], lost: ["중단(결과 모름)", "warn"] };
const ENGINE = { claude: "Claude", codex: "Codex" };

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

function badge(text, cls = "") {
  return el("span", `badge ${cls}`.trim(), text);
}

// 점검이 보는 범위(사실 정확성을 보증하지 않음을 화면에 밝힌다)
const CHECK_SCOPE = "이 점검은 태그 형식·쪽 범위(·사실 문장 숫자)만 봅니다. 답의 내용이 원문과 맞는지는 보증하지 않으니 [사실-p.N]의 쪽을 열어 확인하세요.";
const usd = (v) => `$${Math.round(Number(v) * 10000) / 10000}`;

// 글 한 줄 → 텍스트 노드 + 굵게 + 태그 칩(모두 DOM 요소, 글은 textContent)
function inline(parent, line, nPages) {
  let last = 0;
  const text = (s) => {
    let k = 0;
    for (const m of s.matchAll(BOLD_RE)) {
      if (m.index > k) parent.append(document.createTextNode(s.slice(k, m.index)));
      parent.append(el("strong", null, m[1]));
      k = m.index + m[0].length;
    }
    if (k < s.length) parent.append(document.createTextNode(s.slice(k)));
  };
  for (const m of line.matchAll(TAG_RE)) {
    if (m.index > last) text(line.slice(last, m.index));
    if (m[1]) {
      const page = Number(m[1]);
      const b = el("button", "ptag ptag-fact");
      b.type = "button";
      b.dataset.page = String(page);
      b.append(el("span", "ptag-k", "사실"), document.createTextNode(`p.${page}`));
      if (page >= 1 && (!nPages || page <= nPages)) b.title = `PDF ${page}쪽 보기`;
      else { b.classList.add("ptag-bad"); b.disabled = true; b.title = `쪽 범위 밖(이 PDF는 ${nPages}쪽)`; }
      parent.append(b);
    } else {
      const interp = m[0] === "[해석]";
      const s = el("span", `ptag ${interp ? "ptag-interp" : "ptag-bg"}`, interp ? "해석" : "배경");
      s.title = interp ? "AI의 풀이·평가(원문 근거 아님)" : "논문 밖 일반 지식(출처 없음)";
      parent.append(s);
    }
    last = m.index + m[0].length;
  }
  if (last < line.length) text(line.slice(last));
}

// 답(Markdown 문단·목록만, 목록은 들여쓰기 한 단계까지) → DOM. 그 밖의 문법은 글자 그대로 보인다.
export function renderAnswer(answer, nPages) {
  const box = el("div", "as-answer");
  let list = null, sub = null, lastLi = null;
  const newList = (kind, num) => {
    const l = el(kind);
    if (kind === "ol" && num > 1) l.start = num;                // 번호 목록이 중간에서 끊겨도 원래 번호를 잇는다
    return l;
  };
  for (const raw of String(answer || "").split("\n")) {
    const line = raw.trimEnd();
    if (!line.trim()) { sub = null; continue; }
    const m = line.match(LIST_RE);
    if (m) {
      const indent = m[1].replace(/\t/g, "    ").length;
      const kind = m[3] ? "ol" : "ul";
      const li = el("li");
      inline(li, m[4], nPages);
      if (indent >= 2 && lastLi) {                               // 하위 항목: 앞 항목 안의 목록
        if (!sub || sub.tagName.toLowerCase() !== kind) { sub = newList(kind, Number(m[3])); lastLi.append(sub); }
        sub.append(li);
      } else {
        if (!list || list.tagName.toLowerCase() !== kind) { list = newList(kind, Number(m[3])); box.append(list); }
        list.append(li);
        lastLi = li;
        sub = null;
      }
    } else {
      list = sub = lastLi = null;
      const p = el("p");
      inline(p, line.trim(), nPages);
      box.append(p);
    }
  }
  return box;
}

export function initAssistant({ citekey, detail, goToPage }) {
  const ck = encodeURIComponent(citekey);
  const st = { assistants: [], limits: null, convs: [], convId: null, conv: null, timer: null, busy: false, delArm: null, rqPref: true };
  const nPagesOf = (t) => t?.check?.stats?.pages || t?.context?.pages || 0;

  // ── 조교 목록 ──
  function chosen() {
    return st.assistants.find((a) => a.id === $("asWho").value) || null;
  }

  function renderInfo() {
    const box = $("asInfo");
    box.replaceChildren();
    const a = chosen();
    const line = el("div", "as-info-line small");
    if (a) {
      line.append(badge(`${ENGINE[a.engine] || a.engine} · ${a.model}${a.effort ? ` · ${a.effort}` : ""}`));
      if (a.description) line.append(el("span", "muted", a.description));
    }
    if (st.conv) {
      const u = st.conv.usage || {};
      const lim = st.conv.limits || {};
      line.append(badge(`이 대화 호출 ${u.calls ?? 0}/${lim.max_calls ?? "?"} · 확인된 비용 ${usd(u.cost_usd ?? 0)}/$${lim.max_cost_usd ?? "?"}`
        + (u.cost_unknown ? ` · 비용 미확인 ${u.cost_unknown}회` : ""), (u.calls >= lim.max_calls || u.cost_usd >= lim.max_cost_usd) ? "bad" : "muted"));
    }
    box.append(line);
    const off = st.assistants.filter((x) => x.problem);
    if (st.configError || off.length) {
      const det = el("details", "as-problems small");
      det.append(el("summary", "warn-text", `조교 설정 문제 ${off.length + (st.configError ? 1 : 0)}건`));
      const ul = el("ul");
      if (st.configError) ul.append(el("li", null, st.configError));
      off.forEach((x) => ul.append(el("li", null, `${x.name} (${x.id}): ${x.problem} — 이 조교만 꺼짐`)));
      det.append(ul);
      box.append(det);
    }
    const rqOk = Boolean(a && a.use_rq);
    $("asRq").disabled = !rqOk;
    $("asRq").checked = rqOk && st.rqPref;                     // 설정에서 끈 조교는 꺼진 채로 보인다(사용자 선택은 기억)
    $("asRqWrap").title = rqOk ? "자료 폴더 config/research.md의 연구주제 요약을 맥락으로 넣는다. 끄면 이번 질문에서 뺀다"
      : "이 조교는 설정(use_rq: false)에서 연구 맥락을 쓰지 않는다";
  }

  async function loadAssistants() {
    try {
      const d = await getJSON("/api/assistants");
      st.assistants = d.assistants || [];
      st.limits = d.limits;
      st.configError = d.error;
      st.runner = d.runner;
    } catch (e) {
      st.assistants = [];
      st.configError = `조교 목록을 읽지 못했습니다: ${e.message}`;
    }
    const sel = $("asWho");
    let saved = null;
    try { saved = localStorage.getItem("pw.assistant"); } catch { /* 무시 */ }
    sel.replaceChildren(...st.assistants.map((a) => {
      const o = el("option", null, a.available ? a.name : `${a.name} — ${a.problem ? "설정 오류" : "꺼짐"}`);
      o.value = a.id;
      o.disabled = !a.available;
      return o;
    }));
    const first = st.assistants.find((a) => a.available && a.id === saved) || st.assistants.find((a) => a.available);
    if (first) sel.value = first.id;
    if (st.limits) {
      $("asQ").maxLength = st.limits.question_chars;
      updateCount();
    }
    renderInfo();
  }
  $("asRq").addEventListener("change", () => { if (!$("asRq").disabled) st.rqPref = $("asRq").checked; });
  $("asWho").addEventListener("change", () => {
    try { localStorage.setItem("pw.assistant", $("asWho").value); } catch { /* 무시 */ }
    renderInfo();
  });

  // ── 대화 목록 ──
  async function loadConvs(selectId) {
    try {
      st.convs = (await getJSON(`/api/assistant/${ck}/conversations`)).conversations || [];
    } catch (e) {
      st.convs = [];
      setStatus(`대화 기록을 읽지 못했습니다: ${e.message}`, "bad");
    }
    const sel = $("asConv");
    sel.replaceChildren(...st.convs.map((c) => {
      const who = (c.assistants || []).map((a) => a.name).filter(Boolean).join("·");
      const o = el("option", null, `${fmtTime(c.created)} · ${c.title || "(질문 없음)"} · ${c.turns}턴${who ? ` · ${who}` : ""}`);
      o.value = c.id;
      return o;
    }));
    sel.hidden = st.convs.length === 0;
    $("asDel").hidden = st.convs.length === 0;
    const id = selectId || (st.convs.some((c) => c.id === st.convId) ? st.convId : st.convs[0]?.id) || null;
    if (id) { sel.value = id; await openConv(id); }
    else { st.convId = null; st.conv = null; renderLog(); renderInfo(); }
  }
  $("asConv").addEventListener("change", (e) => openConv(e.target.value));

  async function openConv(id) {
    st.convId = id;
    try {
      st.conv = await getJSON(`/api/assistant/${ck}/conversations/${encodeURIComponent(id)}`);
    } catch (e) {
      st.conv = null;
      setStatus(`대화를 열지 못했습니다: ${e.message}`, "bad");
    }
    renderLog();
    renderInfo();
    const pending = st.conv && (st.conv.turns || []).some((t) => t.status === "pending");
    setBusy(Boolean(pending));
    if (pending) schedule();
  }

  // ── 대화 그리기 ──
  function turnMeta(t) {
    const a = t.assistant || {};
    const meta = el("div", "as-meta small");
    const [label, cls] = STATUS[t.status] || [t.status, ""];
    meta.append(el("span", "as-who", a.name || a.id || "조교"), badge(`${ENGINE[a.engine] || a.engine || ""} ${a.model || ""}`.trim()), badge(label, cls));
    if (t.failure?.code === "usage_limit") meta.append(badge("한도 도달", "bad"));
    if (t.check) {
      const b = badge(t.check.pass ? "태그·쪽 범위 점검 통과" : `태그·쪽 범위 점검 불통과 ${t.check.errors.length}건`, t.check.pass ? "ok" : "bad");
      b.title = CHECK_SCOPE;
      meta.append(b);
    }
    meta.append(el("span", "muted", fmtTime(t.at)));
    return meta;
  }

  function turnFoot(t) {
    const parts = [];
    if (t.cost_usd != null) parts.push(usd(t.cost_usd));
    else if (t.status !== "pending" && t.counted !== false) parts.push("비용 미확인");
    if (t.model_seconds != null) parts.push(`모델 ${t.model_seconds}초`);
    if (t.wall_seconds != null) parts.push(`전체 ${t.wall_seconds}초`);
    const c = t.context || {};
    const refs = [];
    if (c.explain_run) refs.push(`해설${c.explain_truncated ? "(잘림)" : ""}`);
    if (c.translate_run) refs.push(`번역${c.translation_truncated ? "(잘림)" : ""}`);
    if (c.rq) refs.push("연구 맥락");
    if (c.pages) parts.push(`원문 ${c.pages}쪽${refs.length ? ` + ${refs.join("·")}` : ""}`);
    if (t.counted === false) parts.push("호출 수에 넣지 않음(모델 호출 전)");
    const foot = el("div", "as-foot small muted", parts.join(" · "));
    const detailParts = [];
    if (c.explain_run) detailParts.push(`해설 run ${c.explain_run}`);
    if (c.translate_run) detailParts.push(`번역 run ${c.translate_run}`);
    (c.warnings || []).forEach((w) => detailParts.push(`주의: ${w}`));
    if (detailParts.length) foot.title = detailParts.join("\n");
    return foot;
  }

  function checkDetails(t) {
    const c = t.check;
    if (!c || (!c.errors.length && !c.warnings.length)) return null;
    const det = el("details", "as-check small");
    det.append(el("summary", c.pass ? "muted" : "warn-text", c.pass ? `태그·쪽 범위 점검 경고 ${c.warnings.length}건(통과와 무관)` : `태그·쪽 범위 점검 불통과 — 오류 ${c.errors.length}건${c.warnings.length ? ` · 경고 ${c.warnings.length}건` : ""}`));
    const ul = el("ul");
    c.errors.forEach((e) => ul.append(el("li", "bad-text", e)));
    c.warnings.forEach((w) => ul.append(el("li", null, w)));
    det.append(ul);
    det.append(el("p", "muted", CHECK_SCOPE));
    return det;
  }

  function renderLog() {
    const log = $("asLog");
    const turns = st.conv?.turns || [];
    if (!turns.length) {
      const box = el("div", "no-note as-empty");
      box.append(el("h2", null, st.conv ? "새 대화" : "조교에게 묻기"));
      box.append(el("p", null, "아래 칸에 이 논문에 대한 질문을 적으면 고른 조교가 원문 쪽 텍스트(그리고 있으면 해설·번역)를 근거로 답합니다."));
      box.append(el("p", "muted small", "답의 문장마다 [사실-p.N]·[해석]·[배경] 표시가 붙고, 사실 표시를 누르면 왼쪽 PDF가 그 쪽으로 갑니다. 질문 1번에 모델을 도구 없이 1번 부릅니다(비용이 듭니다). 대화는 이 컴퓨터의 paper-workspace data/에만 저장됩니다."));
      log.replaceChildren(box);
      return;
    }
    const frag = document.createDocumentFragment();
    turns.forEach((t) => {
      const item = el("section", `as-turn st-${t.status}`);
      item.dataset.n = String(t.n);
      const q = el("div", "as-q");
      q.append(el("span", "as-q-k", "질문"), el("div", "as-q-text", t.question));
      item.append(q, turnMeta(t));
      if (t.status === "answered" && typeof t.answer === "string") {
        item.append(renderAnswer(t.answer, nPagesOf(t)));
        const det = checkDetails(t);
        if (det) item.append(det);
      } else if (t.status === "pending") {
        item.append(el("div", "as-pending small", `답을 기다리는 중… (${elapsed(t.at)} 경과)`));
      } else {
        item.append(el("div", t.status === "cancelled" ? "as-note small muted" : "error-box small", t.message || t.failure?.code || t.status));
      }
      item.append(turnFoot(t));
      frag.append(item);
    });
    log.replaceChildren(frag);
    const sc = $("asScroll");
    sc.scrollTop = sc.scrollHeight;
  }

  $("asLog").addEventListener("click", (e) => {
    const chip = e.target.closest("button.ptag-fact[data-page]");
    if (!chip || chip.disabled) return;
    $("asLog").querySelectorAll(".ptag-fact.active").forEach((c) => c.classList.remove("active"));
    chip.classList.add("active");
    goToPage(Number(chip.dataset.page));
  });

  // ── 묻기·진행·취소 ──
  function setStatus(text, cls = "") {
    const s = $("asStatus");
    s.textContent = text || "";
    s.className = `as-status small ${cls}`.trim();
  }

  function setBusy(on) {
    st.busy = on;
    $("asSend").disabled = on;
    $("asCancel").hidden = !on;
    $("asCancel").disabled = false;
    $("asNew").disabled = on;
    $("asDel").disabled = on;
  }

  function schedule() {
    clearTimeout(st.timer);
    st.timer = setTimeout(poll, POLL_MS);
  }

  async function poll() {
    if (!st.convId) return;
    const id = st.convId;
    try {
      const conv = await getJSON(`/api/assistant/${ck}/conversations/${encodeURIComponent(id)}`);
      if (id !== st.convId) return;
      st.conv = conv;
    } catch { schedule(); return; }
    const pending = (st.conv.turns || []).find((t) => t.status === "pending");
    if (pending) {
      const last = $("asLog").querySelector(`.as-turn[data-n="${pending.n}"] .as-pending`);
      if (last) last.textContent = `답을 기다리는 중… (${elapsed(pending.at)} 경과)`;
      else renderLog();
      setStatus(`${pending.assistant?.name || "조교"}가 답하는 중 · ${elapsed(pending.at)}`, "run");
      schedule();
      return;
    }
    setBusy(false);
    setStatus("");
    renderLog();
    renderInfo();
    loadConvs(id);
  }

  function updateCount() {
    $("asCount").textContent = `${$("asQ").value.length}/${$("asQ").maxLength}`;
  }
  const fitQ = autoGrow($("asQ"));                             // 휴대폰: 한 줄로 시작해 넉 줄까지(넓은 화면은 그대로)
  $("asQ").addEventListener("input", () => { updateCount(); fitQ(); });
  $("asQ").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); $("asForm").requestSubmit(); }
  });

  $("asForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (st.busy) return;
    const question = $("asQ").value.trim();
    const a = chosen();
    if (!question) { setStatus("질문을 적어 주세요.", "bad"); return; }
    if (!a) { setStatus("쓸 수 있는 조교가 없습니다(설정 파일 확인).", "bad"); return; }
    setBusy(true);
    setStatus("보내는 중…", "run");
    try {
      if (!st.convId) {
        const c = await postJSON(`/api/assistant/${ck}/conversations`);
        st.convId = c.id;
      }
      await postJSON(`/api/assistant/${ck}/conversations/${encodeURIComponent(st.convId)}/ask`,
        { assistant: a.id, question, use_rq: $("asRq").checked });
      $("asQ").value = "";
      updateCount();
      fitQ();
      await loadConvs(st.convId);
      setBusy(true);
      schedule();
    } catch (err) {
      setBusy(false);
      setStatus(err.message, "bad");
      if (st.convId) loadConvs(st.convId);
    }
  });

  $("asCancel").addEventListener("click", async () => {
    if (!st.convId) return;
    $("asCancel").disabled = true;
    setStatus("취소하는 중… (paper_run과 하위 프로세스를 끝내는 중)", "warn");
    try { await postJSON(`/api/assistant/${ck}/conversations/${encodeURIComponent(st.convId)}/cancel`); } catch (e) { setStatus(e.message, "bad"); }
    schedule();
  });

  // ── 새 대화·삭제(삭제는 두 번 눌러 확인) ──
  $("asNew").addEventListener("click", async () => {
    try {
      const c = await postJSON(`/api/assistant/${ck}/conversations`);
      await loadConvs(c.id);
      $("asQ").focus();
    } catch (e) { setStatus(e.message, "bad"); }
  });

  $("asDel").addEventListener("click", async () => {
    const btn = $("asDel");
    if (!st.convId) return;
    if (!st.delArm) {
      st.delArm = setTimeout(() => { st.delArm = null; btn.textContent = "삭제"; btn.classList.remove("danger"); }, 4000);
      btn.textContent = "정말 삭제?";
      btn.classList.add("danger");
      return;
    }
    clearTimeout(st.delArm);
    st.delArm = null;
    btn.textContent = "삭제";
    btn.classList.remove("danger");
    try {
      await postJSON(`/api/assistant/${ck}/conversations/${encodeURIComponent(st.convId)}/delete`);
      st.convId = null;
      await loadConvs();
      setStatus("대화를 지웠습니다.");
    } catch (e) { setStatus(e.message, "bad"); }
  });

  // ── 시작 ──
  if (!detail.pdf_available) {
    $("asSend").disabled = true;
    $("asQ").disabled = true;
    setStatus("이 논문의 PDF가 없어 조교에게 물을 수 없습니다.", "bad");
  }
  loadAssistants().then(() => loadConvs());
}
