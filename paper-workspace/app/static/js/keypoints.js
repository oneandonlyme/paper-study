// 해설 탭 핵심 표시: 맨 위 "핵심 요약" 상자, 본문의 핵심 문장(<mark class="kp">, 서버 notes.py가 노트 문장 그대로 감싼다),
// "전체 보기 / 핵심만 보기"(이 브라우저의 localStorage pw.exView에만 기억), 핵심 표시가 없거나 쓸 수 없을 때의 "핵심 표시 만들기" 단추.
// 만들기 작업의 진행·취소는 해설 생성과 같은 작업 줄(#exStatus, genflow.js)에 보인다. 서버 JSON의 글은 esc로만 넣는다
// (요약 칸의 dd만 서버가 노트 문장으로 만든 HTML이다: markdown-it html=False, 본문과 같은 변환).
import { esc } from "./common.js";
import { SECTION_SEL } from "./reader.js";

const VIEW_KEY = "pw.exView";
const COST = "AI(AI 모델 설정의 해설 줄)를 도구 없이 1번 부르고, 답이 규칙에 맞지 않으면 1번 더 부릅니다. 비용이 듭니다(Claude는 1회 $0.5 상한). 노트는 고치지 않고 문장 번호만 고릅니다.";

export const hasKeys = (kp) => kp?.state === "ok" && (kp.marks || []).length > 0;

const FAIL = { invalid_output: "AI 답이 규칙에 맞지 않음", model_timeout: "시간 초과", interrupted: "취소됨",
  model_safety_stop: "안전 분류기 중단", budget_exceeded: "1회 비용 상한 초과", cli_missing: "AI 프로그램을 찾지 못함" };
const failName = (code) => FAIL[code] || `실패(${code || "알 수 없음"})`;

function cost(m) {
  if (!m || typeof m.cost_usd !== "number") return "비용 미확인";
  return m.cost_unknown ? `$${m.cost_usd} 이상(일부 미확인)` : `$${m.cost_usd}`;
}

// 상자(와 보기 단추) HTML. 공용 기록의 통과한 해설이 아니면(unavailable) 아무것도 두지 않는다
export function kpHtml(kp) {
  if (!kp || kp.state === "unavailable") return "";
  const head = '<h2 class="kp-title" id="kpTitle">핵심 요약</h2>';
  if (kp.state === "ok") {
    const rows = (kp.summary || []).map((s) => `<dt>${esc(s.label)}</dt><dd>${s.html}</dd>`).join("");
    const m = kp.made || {};
    const fail = kp.failure ? `<p class="kp-foot warn-text">최근 다시 만들기는 실패했습니다(${esc(failName(kp.failure.code))}). 위는 그 전에 만든 표시입니다.</p>` : "";
    const seg = hasKeys(kp) ? `<div class="seg kp-seg" role="group" aria-label="본문 보기">
      <button type="button" data-kp="all" aria-pressed="true">전체 보기</button><button type="button" data-kp="key" aria-pressed="false">핵심만 보기</button></div>` : "";
    return `<section class="kp-card" aria-labelledby="kpTitle">${head}
      ${rows ? `<dl>${rows}</dl>` : '<p class="kp-lead">요약 칸에 맞는 문장이 없어 본문 표시만 있습니다.</p>'}
      <p class="kp-foot">AI가 이 노트의 문장 가운데 고름(문장은 노트 그대로) · ${esc(m.model || m.engine || "")} · ${esc(cost(m))}</p>${fail}</section>${seg}`;
  }
  const f = kp.failure || {};
  const why = kp.state === "failed" ? `핵심 표시를 만들지 못했습니다(${esc(failName(f.code))} · ${esc(cost(f))}).`
    : kp.state === "broken" ? esc(kp.problem || "핵심 표시를 쓰지 못했습니다.") : "아직 핵심 표시가 없습니다.";
  return `<section class="kp-card kp-empty" data-state="${esc(kp.state)}" aria-labelledby="kpTitle">${head}
    <p class="kp-lead">${why} 「핵심 표시 만들기」를 누르면 AI가 이 노트의 문장 가운데 핵심 문장의 번호만 고릅니다.</p>
    <p class="kp-foot">${esc(COST)}</p>
    <p class="kp-act"><button type="button" class="btn primary" id="kpMake">핵심 표시 만들기</button> <span class="small muted" id="kpBusy" role="status"></span></p>
    <p class="form-msg bad" id="kpMsg" role="alert" hidden></p></section>`;
}

// 핵심만 보기에서 숨길 것: 핵심 문장이 없는 절(제목까지), 핵심 절 안의 핵심 없는 문단·목록 항목(중첩 포함)·인용 안 문단·표·수식·소제목.
// 핵심이 든 항목·인용 문단 안의 핵심 아닌 문장은 서버가 span.kp-x로 감싸 둔다(notes.py). 핵심이 안쪽 항목에만 있으면 부모 글은 맥락으로 남긴다
function markBlocks(note) {
  for (const sec of note.querySelectorAll(SECTION_SEL)) {
    const has = Boolean(sec.querySelector("mark.kp"));
    sec.classList.toggle("kp-d", !has);
    if (!has) continue;
    for (const b of sec.children) {
      if (b.tagName === "H2") continue;
      const k = Boolean(b.querySelector("mark.kp"));
      b.classList.toggle("kp-d", !k);
      if (k) for (const e of b.querySelectorAll("li, blockquote > p")) e.classList.toggle("kp-d", !e.querySelector("mark.kp"));
    }
  }
}

// 보기 단추는 상자 아래(넓은 화면은 읽는 동안 본문 위에 붙어 있다. app.css)와 휴대폰 "Aa" 읽기 설정(#aaKp) 두 곳이다
export function initKeyView({ note, scroller }) {
  const stored = () => { try { return localStorage.getItem(VIEW_KEY) === "key" ? "key" : "all"; } catch { return "all"; } };
  const shown = (e) => e.getClientRects().length > 0;
  let pin = null;                                            // {el, top}: 지난 전환 때 읽던 절과 그 뒤 scrollTop(그대로면 사용자가 스크롤하지 않았다)
  // 읽는 줄: 칸 맨 위. 보기 단추가 붙어 있으면(넓은 화면) 그 아래
  const line = (seg) => scroller.getBoundingClientRect().top
    + (seg && getComputedStyle(seg).position === "sticky" ? seg.getBoundingClientRect().height : 0);
  function reading(seg) {
    const y = line(seg);
    let hit = null;
    for (const s of note.querySelectorAll(SECTION_SEL)) {
      if (!shown(s)) continue;
      if (s.getBoundingClientRect().top > y + 1) break;
      hit = s;
    }
    return hit;
  }
  function apply(mode, keep) {
    const seg = note.querySelector(".kp-seg");
    if (!seg) mode = "all";                                  // 핵심 표시가 없으면 늘 전체
    // 바꾸기 전에 읽던 절. 남은 글이 짧아 그 절을 맨 위로 못 올린 채(문서 끝) 다시 바꾸면 위치로는 앞 절이 잡히므로 지난 절을 쓴다
    const same = pin && pin.el.isConnected && Math.abs(pin.top - scroller.scrollTop) < 1;
    const at = keep ? (same ? pin.el : reading(seg)) : null;
    pin = null;
    note.classList.toggle("kp-only", mode === "key");
    for (const b of document.querySelectorAll(".kp-seg button[data-kp], #aaKp button[data-kp]")) b.setAttribute("aria-pressed", String(b.dataset.kp === mode));
    if (!at) return;
    const secs = [...note.querySelectorAll(SECTION_SEL)], i = secs.indexOf(at);
    const to = shown(at) ? at : secs.slice(i + 1).find(shown) || secs.slice(0, i).reverse().find(shown);
    if (!to) return;
    // 절 머리를 읽는 줄에 딱 맞춘다(scrollIntoView는 scroll-margin만큼 띄워 앞 절이 읽던 절로 잡힌다)
    scroller.scrollTop += to.getBoundingClientRect().top - line(seg);
    pin = { el: at, top: scroller.scrollTop };
  }
  function choose(mode, keep = true) {
    try { localStorage.setItem(VIEW_KEY, mode); } catch { /* 저장소가 막히면 이 화면에서만 */ }
    apply(mode, keep);
  }
  const pick = (sel) => (e) => { const b = e.target.closest(sel); if (b) choose(b.dataset.kp); };
  note.addEventListener("click", pick(".kp-seg button[data-kp]"));
  document.getElementById("aaKp")?.addEventListener("click", pick("button[data-kp]"));
  return {
    refresh() { markBlocks(note); apply(stored(), false); },
    // 목차로 핵심만 보기에서 접힌 절에 가려 하면 전체 보기로 바꾼다(그 뒤 원래 이동이 그 절로 간다)
    reveal(el) { if (el && note.classList.contains("kp-only") && !shown(el)) choose("all", false); },
  };
}

// 해설 탭 작업 줄의 작업(없으면 null)에 맞춰 "핵심 표시 만들기" 단추를 막고 진행 글을 맞춘다
export function kpJob(job, busy) {
  const b = document.getElementById("kpMake");
  if (!b) return;
  const mine = job && job.op === "keypoints";
  b.disabled = Boolean(job) || busy;
  document.getElementById("kpBusy").textContent = mine ? `${job.status === "queued" ? "대기 중" : "고르는 중"} · 진행·취소는 위 작업 줄`
    : job ? "해설 작업이 끝나면 누를 수 있습니다" : "";
}
