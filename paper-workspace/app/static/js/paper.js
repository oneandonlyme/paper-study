// 논문 보기 화면: 왼쪽 PDF(PDF.js 부품), 오른쪽 해설 노트(서버가 만든 HTML + KaTeX 수식)와 번역 탭(translate.js),
// 조교 탭(assistant.js), 마인드맵 탭(mindmap.js), 연관 논문 탭(related.js), 튜터 탭(tutor.js).
// [사실-p.N] 칩을 누르면 PDF가 N쪽(PDF 물리 쪽)으로 간다. 좁은 화면(900px 이하)은 PDF·노트 중 하나만 보이고 바꾼다(view.js).
import { getJSON, postJSON, esc, fmtTime, elapsed, RUN_LABEL, STAGE_LABEL } from "./common.js";
import { el, badge, genFlow } from "./genflow.js";
import { initTranslate } from "./translate.js";
import { initAssistant } from "./assistant.js";
import { initMindmap } from "./mindmap.js";
import { initRelated } from "./related.js";
import { initTutor, initCover } from "./tutor.js";
import { initPaneSwitch, initFontSize, initLineHeight, pinchZoom } from "./view.js";
import { trackPos, anchorAt } from "./pos.js";
import { initReader, SECTION_SEL } from "./reader.js";
import { kpHtml, hasKeys, initKeyView, kpJob } from "./keypoints.js";

const $ = (id) => document.getElementById(id);
const { pdfjsLib, pdfjsViewer } = globalThis;
const VENDOR = "/static/vendor/pdfjs/";
const citekey = decodeURIComponent(location.pathname.replace(/^\/paper\//, ""));
const params = new URLSearchParams(location.search);

let viewer = null;
let pdfReady = false;
let pendingPage = null;
let pendingFollow = false;                                   // 기다리는 쪽이 번역을 따라가려던 것이다(끄면 취소한다)
let hashJump = false;                                        // 주소의 #page=N으로 열었다(좁은 화면은 PDF 그 쪽을 먼저 보인다)
const hashPage = Number((location.hash.match(/page=(\d+)/) || [])[1]);
if (hashPage > 0) { pendingPage = hashPage; hashJump = true; }
const pane = initPaneSwitch({ split: $("split"), switcher: $("viewSwitch"), back: $("backToNote"), notePane: document.querySelector(".note-pane") });
initFontSize($("fontSize"), document.documentElement, [$("aaFs")]);   // 위 막대(⋯ 안)와 읽기 설정 시트가 같은 값을 보인다
initLineHeight([$("aaLh")]);
const reader = initReader();
const notePos = trackPos({ citekey, kind: "note", scroller: $("noteScroll"), sel: SECTION_SEL, idOf: (el) => el.id });
const keyView = initKeyView({ note: $("note"), scroller: $("noteScroll") });
let shownRun = null;                                         // 지금 보이는 해설 run(핵심 표시 만들기 대상)
let exFlow = null;                                           // 해설 탭 작업 줄(해설 생성·핵심 표시 만들기 공용)
pinchZoom($("pdfScroll"), () => (pdfReady ? viewer : null));

// ── PDF ──

function setupViewer() {
  pdfjsLib.GlobalWorkerOptions.workerSrc = VENDOR + "build/pdf.worker.min.mjs";
  const eventBus = new pdfjsViewer.EventBus();
  const linkService = new pdfjsViewer.PDFLinkService({
    eventBus, externalLinkTarget: pdfjsViewer.LinkTarget.BLANK, externalLinkRel: "noopener noreferrer nofollow",
  });
  viewer = new pdfjsViewer.PDFViewer({ container: $("pdfScroll"), viewer: $("viewer"), eventBus, linkService });
  linkService.setViewer(viewer);
  eventBus.on("pagesinit", () => {
    viewer.currentScaleValue = "page-width";
    pdfReady = true;
    $("pageCount").textContent = `/ ${viewer.pagesCount}`;
    if (pendingPage) {
      if (hashJump) pane.jump({ focus: false });
      goToPage(pendingPage, true);                           // 기다리던 이동: 그사이 노트로 돌아갔으면 다시 바꾸지 않는다
      pendingPage = null;
    }
    pendingFollow = false;
  });
  eventBus.on("pagechanging", (e) => { $("pageNum").value = e.pageNumber; });
  eventBus.on("scalechanging", (e) => { $("zoomLabel").textContent = `${Math.round(e.scale * 100)}%`; });
  // 창·나누기 막대로 PDF 칸 너비가 바뀌면 "폭 맞춤" 상태일 때만 다시 맞춘다(직접 확대·축소한 배율은 그대로 둔다)
  let fitTimer = null;
  new ResizeObserver(() => {
    if (!pdfReady || viewer.currentScaleValue !== "page-width") return;
    clearTimeout(fitTimer);
    fitTimer = setTimeout(() => { viewer.currentScaleValue = "page-width"; }, 120);
  }).observe($("pdfScroll"));
  return linkService;
}

async function loadPdf(url) {
  const linkService = setupViewer();
  try {
    const task = pdfjsLib.getDocument({
      url,
      cMapUrl: VENDOR + "cmaps/", cMapPacked: true,
      standardFontDataUrl: VENDOR + "standard_fonts/",
      wasmUrl: VENDOR + "wasm/", iccUrl: VENDOR + "iccs/",
      enableXfa: false,
    });
    const doc = await task.promise;
    viewer.setDocument(doc);
    linkService.setDocument(doc, null);
    $("pdfMsg").hidden = true;
  } catch (e) {
    $("pdfMsg").textContent = `PDF를 열지 못했습니다: ${e.message}`;
  }
}

function goToPage(n, waited = false) {
  if (!waited) { pane.jump(); hashJump = false; }            // 좁은 화면에서 노트를 보던 중이면 PDF로 바꾼다
  if (!pdfReady) { pendingPage = n; pendingFollow = false; return; }
  if (!(n >= 1 && n <= viewer.pagesCount)) return;
  viewer.currentPageNumber = n;
  history.replaceState(null, "", `${location.pathname}${location.search}#page=${n}`);
  const div = viewer.getPageView(n - 1)?.div;
  if (div) {
    div.classList.add("flash");
    setTimeout(() => div.classList.remove("flash"), 900);
  }
}

// 번역을 읽다가 쪽이 바뀌었을 때 PDF를 그 쪽으로 따라가게 한다(translate.js). 누른 이동(goToPage)과 달리 쪽 번호 칸·깜박임·주소는 건드리지 않고,
// 이미 그 쪽이면 움직이지 않으며, 주소의 #page=N으로 열려고 기다리는 중이면 그것을 덮어쓰지 않는다. 열리는 중이면 마지막 쪽으로 열릴 때 한 번 간다.
// n이 0이면 기다리던 따라가기만 취소한다(번역 "PDF 함께 넘기기"를 끌 때).
function followPage(n) {
  if (!pdfReady) {
    if (!n) { if (pendingFollow) { pendingPage = null; pendingFollow = false; } }
    else if (!hashJump) { pendingPage = n; pendingFollow = true; }
    return;
  }
  if (!(n >= 1 && n <= viewer.pagesCount) || viewer.currentPageNumber === n) return;
  const left = $("pdfScroll").scrollLeft;                    // PDF.js는 쪽을 옮길 때 가로 위치를 쪽 왼쪽 끝으로 되돌린다: 확대해서 옆으로 밀어 둔 자리는 지킨다
  viewer.currentPageNumber = n;
  $("pdfScroll").scrollLeft = left;
}

$("prev").addEventListener("click", () => pdfReady && goToPage(viewer.currentPageNumber - 1));
$("next").addEventListener("click", () => pdfReady && goToPage(viewer.currentPageNumber + 1));
$("pageNum").addEventListener("change", (e) => goToPage(Number(e.target.value)));
$("zoomIn").addEventListener("click", () => pdfReady && viewer.increaseScale());
$("zoomOut").addEventListener("click", () => pdfReady && viewer.decreaseScale());
$("fitWidth").addEventListener("click", () => { if (pdfReady) viewer.currentScaleValue = "page-width"; });

// ── 해설 ──

function renderMath(root) {
  const katex = globalThis.katex;
  root.querySelectorAll(".math").forEach((el) => {
    const tex = el.textContent.trim();
    if (!katex) { el.classList.add("err"); return; }
    try {
      katex.render(tex, el, { displayMode: el.classList.contains("block"), throwOnError: false, strict: "ignore", trust: false });
    } catch (e) {
      el.classList.add("err");
      el.title = e.message;
    }
  });
}

function metaBadges(data) {
  const fm = data.frontmatter || {};
  const s = data.stats || {};
  const out = [];
  out.push(fm.check === "passed" ? '<span class="badge ok">check passed</span>' : `<span class="badge bad">check ${esc(fm.check ?? "없음")}</span>`);
  if (fm.model) out.push(`<span class="badge">${esc(fm.model)}</span>`);
  if (fm.created) out.push(`<span class="badge">생성 ${esc(fmtTime(data.run?.created || fm.created))}</span>`);
  if (fm.pages) out.push(`<span class="badge">PDF ${esc(fm.pages)}쪽</span>`);
  out.push(`<span class="badge">사실 ${s.fact ?? 0} · 해석 ${s.interp ?? 0} · 배경 ${s.bg ?? 0}</span>`);
  if (fm.status) out.push(`<span class="badge muted">${esc(fm.status)}</span>`);
  if (data.run?.source && data.run.source !== "pipeline") out.push('<span class="badge warn">시험 노트</span>');
  return out.join("");
}

function renderNote(data) {
  const fm = data.frontmatter || {};
  const passed = fm.check === "passed";
  const sections = data.sections.map((sec) => {
    if (sec.memo) {
      return `<section id="${sec.id}"><h2>${esc(sec.heading)}</h2>
        <div class="memo-box"><strong>사용자 칸</strong> — AI는 채우지 않습니다. 이번 단계에서는 화면에서 편집하지 않으며 원본 노트 파일도 고치지 않습니다.${sec.empty ? "" : "<br>(파일에 내용이 있어 아래에 그대로 보입니다)" + sec.html}</div></section>`;
    }
    return `<section id="${sec.id}"><h2>${esc(sec.heading.replace(/^\d+\.\s*/, ""))}</h2>${sec.html}</section>`;   // 절 번호는 목차에만
  }).join("");
  $("note").innerHTML = `
    <div class="note-head">
      <h1>${esc(data.title || citekey)}</h1>
      <button type="button" class="note-info-btn${passed ? "" : " bad"}" aria-expanded="false" aria-controls="noteInfoBody">점검 정보 · ${esc(passed ? "check passed" : `check ${fm.check ?? "없음"}`)}${data.warnings.length ? ` · 경고 ${data.warnings.length}` : ""} <span aria-hidden="true">▾</span></button>
      <div class="note-info-body" id="noteInfoBody">
      <div class="meta-row">${metaBadges(data)}</div>
      <div class="legend">
        <span><button type="button" class="ptag ptag-fact" tabindex="-1">p.N</button> 원문 N쪽 근거(누르면 PDF 이동)</span>
        <span><span class="ptag ptag-interp">AI 해석</span> AI의 풀이·평가</span>
        <span><span class="ptag ptag-bg">배경</span> 논문 밖 일반 지식</span>
        ${hasKeys(data.keypoints) ? '<span><mark class="kp">핵심 문장</mark> AI가 고른 핵심(노트 문장 그대로)</span>' : ""}
      </div>
      ${data.warnings.length ? `<ul class="warn-list">${data.warnings.map((w) => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}
      </div>
    </div>
    ${kpHtml(data.keypoints)}
    ${data.preface_html || ""}
    ${sections}`;
  $("toc").innerHTML = data.sections.map((s) =>
    `<a href="#${s.id}" class="${s.memo ? "memo" : ""}">${esc(s.memo ? s.heading : s.heading.replace(/^(\d+)\.\s*/, "$1 "))}</a>`).join("");
  fillTocSelect(data.sections);
  renderMath($("note"));
  keyView.refresh();                                         // 기억한 보기(전체·핵심만)
  kpJob(exFlow?.job() ?? null, false);
  reader.refresh();
  notePos.ready();                                           // 수식까지 그린 뒤 읽던 자리로(숨은 칸이면 보일 때)
}

// 해설 노트를 불러와 그린다. 공용 기록의 점검 통과본이면 내보내기를 켜고 마인드맵에 쓸 run ID를 돌려준다
// again: 보던 해설을 다시 그린다(핵심 표시 작업이 끝남). 실패하면 보던 노트를 두고 상자에 알린다
async function showRun(runId, again = false) {
  try {
    const data = await getJSON(`/api/notes/${encodeURIComponent(runId)}`);
    if (data.run?.citekey !== citekey) throw new Error(`run의 citekey(${data.run?.citekey})가 이 논문과 다릅니다`);
    shownRun = runId;
    renderNote(data);
    const shared = data.run?.source === "pipeline" && data.run?.status === "passed";
    if (shared) setupExport(runId);
    return { pdfUrl: data.pdf_url, mindmapRun: shared ? runId : null };
  } catch (e) {
    const card = again && document.querySelector("#note .kp-card");
    if (card) {
      card.querySelector(":scope > .kp-reload")?.remove();
      card.insertAdjacentHTML("beforeend", `<p class="form-msg bad kp-reload" role="alert">핵심 표시를 다시 읽지 못했습니다: ${esc(e.message)} (새로고침하면 다시 읽습니다)</p>`);
      return { pdfUrl: null, mindmapRun: null };
    }
    $("note").innerHTML = `<div class="no-note"><div class="error-box">해설을 불러오지 못했습니다: ${esc(e.message)}</div></div>`;
    return { pdfUrl: null, mindmapRun: null };
  }
}

// 해설 생성·다시 생성: 번역 탭과 같은 단추·상태 줄(genflow.js). 해설이 없으면 본문 단추, 통과한 해설이 있으면 해설 도구줄(휴대폰은 ⋯)의
// "해설 다시 생성". 끝나면 onNote(run ID, detail)로 그 자리에서 연다. shown: 이미 해설(또는 그 오류)을 보이는 중.
// 같은 작업 줄에 "핵심 표시 만들기" 작업(op keypoints)도 보인다. 끝나면 onKeypoints()로 보던 해설을 다시 그린다
function initExplainGen(detail, { shown, ask, onNote, onKeypoints }) {
  const st = { detail, job: null, timer: null, posting: false, hold: false };
  // 작업이 없을 때 상태 줄: 통과하지 못한 최근 실행
  const lastRunLine = (view) => {
    const r = (st.detail.runs || [])[0];
    if (!r || r.status === "passed" || (shown && !st.ran)) return false;   // 해설을 보며 연 화면은 여기서 돌린 작업의 결과만
    view(`run:${r.run_id}:${r.status}`, () => {
      const box = $("exStatus");
      box.classList.add("warn");
      const line = el("div", "tr-status-line");
      line.append(badge(RUN_LABEL[r.status] || r.status, r.status === "failed" ? "bad" : "warn"),
        el("span", null, `최근 실행 · ${r.check || r.failure_code || r.status}`), el("code", "small", r.run_id));
      box.append(line);
      if (r.failure_detail) box.append(el("div", "small muted", String(r.failure_detail).slice(0, 300)));
    });
    return true;
  };
  const jobText = (j) => {
    if (j.op === "keypoints") return `핵심 표시 ${j.status === "queued" ? `대기 중 · ${fmtTime(j.created)} 접수` : `고르는 중 · ${elapsed(j.started)} 경과`}${j.cancel_requested ? " · 취소 중" : ""}`;
    if (j.status === "queued") return `대기 중 · ${fmtTime(j.created)} 접수`;
    const stage = j.stage ? `${STAGE_LABEL[j.stage] || j.stage}${j.attempt > 1 ? ` (${j.attempt}회차)` : ""}` : "시작 중";
    return `${stage} · ${elapsed(j.started)} 경과${j.cancel_requested ? " · 취소 중" : ""}`;
  };
  const flow = genFlow({
    st, citekey, noun: "해설", p: "ex", box: $("exStatus"), host: $("note"), top: $("exRegen"),
    redo: {
      only: true,
      has: (d) => Boolean(d.default_run),
      ask: (by) => ask("해설 다시 생성", "이미 통과한 해설이 있습니다. 다시 만들면 AI를 다시 불러 비용이 다시 듭니다. 만드는 동안과 실패·취소한 뒤에도 지금 해설은 그대로 남습니다.", by),
    },
    cost: "AI(기본 Claude, AI 모델 설정에서 바꿈)를 도구 없이 1번 부르고, 점검에 걸리면 오류를 붙여 1번 더 부릅니다. 통과한 해설은 노트 폴더/에 사본이 생깁니다. 긴 논문은 시간·비용이 더 듭니다.",
    noPdf: "papers에 PDF가 없어 citekey로는 만들 수 없습니다. 목록 화면에서 PDF를 올려 만드세요.",
    hasPdf: (d) => d.pdf,
    isMine: (j) => ["explain", "keypoints"].includes(j.op || "explain"),
    body: { citekey },
    last: lastRunLine,
    jobText,
    cancelTitle: "실행 중인 paper_run과 하위 프로세스를 모두 끝낸다(run은 interrupted로 남는다)",
    onJob: (j) => kpJob(j, st.posting),
    onEnd: async (done) => {                                   // 통과한 새 run을 연다. 실패·취소면 보던 것을 그대로 둔다
      if (done?.op === "keypoints") { await onKeypoints(done); return; }   // 핵심 표시: 성공·실패 모두 파일 기준으로 다시 그린다
      st.ran = true;
      const next = done?.status === "passed" && done.note_run_id ? done.note_run_id : !shown && st.detail.default_run;
      if (next) { shown = true; await onNote(next, st.detail); return; }
      // run을 만들지 못하고 끝난 실패(입력·설정 오류)는 상태 줄에 남지 않으므로 작업의 사유를 본문에 보인다
      const err = $("exEmptyError");
      if (err && done?.status === "failed" && done.message && !(st.detail.runs || []).some((r) => r.run_id === done.run_id)) {
        err.textContent = done.message;
        err.hidden = false;
      }
    },
  });
  if (!shown) {
    $("toc").innerHTML = "";
    flow.renderEmpty();
  }
  flow.poll();
  return { poll: flow.poll, busy: flow.busy, track: flow.track, job: () => st.job };
}

// 점검을 통과한 해설이 여러 판이면 고를 수 있게
function fillRunSelect(runs, current) {
  const passed = (runs || []).filter((r) => r.status === "passed" && r.note);
  if (passed.length < 2) return;
  const sel = $("runSelect");
  sel.innerHTML = passed.map((r) => `<option value="${esc(r.run_id)}">${esc(fmtTime(r.created))} · ${esc(r.run_id)}</option>`).join("");
  sel.value = current || "";
  sel.hidden = false;
  sel.onchange = () => { location.search = `?run=${encodeURIComponent(sel.value)}`; };
}

// 좁은 화면의 목차: 절 링크 줄 대신 선택 상자(글자는 textContent로만 넣는다)
function fillTocSelect(sections) {
  const option = (value, text) => { const o = document.createElement("option"); o.value = value; o.textContent = text; return o; };
  $("tocSelect").replaceChildren(option("", "목차 — 절로 가기"),
    ...sections.map((s) => option(s.id, s.memo ? s.heading : s.heading.replace(/^(\d+)\.\s*/, "$1 "))));
  $("tocSelect").hidden = !sections.length;
}

$("tocSelect").addEventListener("change", (e) => {
  const id = e.target.value;
  e.target.value = "";                                       // 같은 절을 다시 골라도 움직이게
  const to = id && $("note").querySelector(`#${CSS.escape(id)}`);
  keyView.reveal(to);                                        // 핵심만 보기에서 접힌 절이면 전체 보기로
  to?.scrollIntoView({ block: "start" });
});

$("toc").addEventListener("click", (e) => {                 // 절 링크(기본 이동) 전에: 접힌 절이면 전체 보기로
  const a = e.target.closest('a[href^="#"]');
  if (a) keyView.reveal(document.getElementById(decodeURIComponent(a.hash.slice(1))));
});

// 휴대폰: 머리말(점검 정보·범례)은 접혀 있고 누르면 펼친다(넓은 화면은 단추가 없고 항상 펼쳐져 있다. app.css)
$("note").addEventListener("click", (e) => {
  const b = e.target.closest(".note-info-btn");
  if (!b) return;
  const open = b.parentElement.classList.toggle("open");
  b.setAttribute("aria-expanded", String(open));
});

$("note").addEventListener("click", (e) => {
  const chip = e.target.closest("button.ptag-fact[data-page]");
  if (!chip || chip.closest(".legend")) return;
  document.querySelectorAll(".ptag-fact.active").forEach((c) => c.classList.remove("active"));
  chip.classList.add("active");
  goToPage(Number(chip.dataset.page));
});

// 핵심 표시 만들기(paper_run keypoints): 진행·취소는 해설 탭 작업 줄에 보이고, 끝나면 이 해설을 다시 그린다
$("note").addEventListener("click", async (e) => {
  const b = e.target.closest("#kpMake");
  if (!b || !shownRun || !exFlow || exFlow.busy()) return;
  b.disabled = true;
  $("kpMsg").hidden = true;
  try {
    await exFlow.track(await postJSON("/api/jobs", { op: "keypoints", run_id: shownRun }));
  } catch (err) {
    $("kpMsg").textContent = err.message;
    $("kpMsg").hidden = false;
    b.disabled = false;
    exFlow.poll();
  }
});

// ── 나누기 막대 ──

(function setupDivider() {
  const split = $("split"), divider = $("divider");
  try { const v = localStorage.getItem("pw.left"); if (v) split.style.setProperty("--left", v); } catch { /* 무시 */ }
  divider.addEventListener("pointerdown", (e) => { divider.setPointerCapture(e.pointerId); divider.classList.add("drag"); });
  divider.addEventListener("pointermove", (e) => {
    if (!divider.hasPointerCapture(e.pointerId)) return;
    const r = split.getBoundingClientRect();
    const pct = Math.min(75, Math.max(25, ((e.clientX - r.left) / r.width) * 100));
    split.style.setProperty("--left", `${pct.toFixed(1)}%`);
  });
  divider.addEventListener("pointerup", (e) => {
    divider.releasePointerCapture(e.pointerId);
    divider.classList.remove("drag");
    try { localStorage.setItem("pw.left", split.style.getPropertyValue("--left")); } catch { /* 무시 */ }
  });
})();

// ── 노트 폴더 내보내기(paper_run export: 통과 노트만, 덮어쓰지 않음) ──

function setupExport(runId) {
  const btn = $("exportBtn");
  btn.hidden = false;
  btn.disabled = false;
  $("exportMsg").textContent = "";
  btn.onclick = async () => {                                 // 다시 만든 해설을 열면 새 run으로 바꿔 끼운다(쌓지 않는다)
    btn.disabled = true;
    $("exportMsg").textContent = "내보내는 중…";
    try {
      const r = await postJSON(`/api/runs/${encodeURIComponent(runId)}/export`);
      const name = String(r.path || "").split(/[\\/]/).pop();
      $("exportMsg").textContent = r.action === "exported" ? `노트 폴더/${name}에 내보냄` : `이미 있음: 노트 폴더/${name}`;
      $("exportMsg").title = `${r.path || ""} — ${r.reason || ""}`;
    } catch (e) {
      $("exportMsg").textContent = e.message;
      btn.disabled = false;
    }
  };
}

// ── 읽음 표시: 누른 것만 저장한다. 내 기록이 있으면 제안만 하고 저절로 켜지 않는다 ──

async function setupRead(ck) {
  const btn = $("readBtn"), hint = $("readHint");
  const say = (text) => { hint.textContent = text; hint.hidden = !text; };
  const draw = (m) => {
    btn.setAttribute("aria-pressed", String(Boolean(m?.read)));
    btn.textContent = m?.read ? `✓ 읽음 ${fmtTime(m.at).slice(0, 11)}` : "읽음으로 표시";
  };
  try {
    const d = await getJSON("/api/reading");
    if (d.problem) { say(d.problem); return; }
    draw(d.marks[ck]);
    btn.hidden = false;
    say(d.suggest.includes(ck) ? "내 기록이 있습니다. 읽음으로 표시할까요?" : "");
  } catch (e) {
    say(`읽음 표시를 읽지 못했습니다: ${e.message}`);
    return;
  }
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      draw(await postJSON(`/api/reading/papers/${encodeURIComponent(ck)}`, { read: btn.getAttribute("aria-pressed") !== "true" }));
      say("");
    } catch (e) {
      say(`읽음 표시를 바꾸지 못했습니다: ${e.message}`);
    }
    btn.disabled = false;
  });
}

// ── 시작 ──

async function main() {
  let detail;
  try {
    detail = await getJSON(`/api/papers/${encodeURIComponent(citekey)}`);
  } catch (e) {
    $("title").textContent = citekey;
    $("note").innerHTML = `<div class="no-note"><div class="error-box">${esc(e.message)}</div><a href="/">목록으로</a></div>`;
    $("pdfMsg").textContent = "PDF 없음";
    return;
  }
  document.title = `${detail.title} · 논문 작업공간`;
  setupRead(detail.citekey);                                   // 기다리지 않는다(느리거나 실패해도 보기를 막지 않음)
  $("title").innerHTML = `${esc(detail.title)}<span class="ck">${esc(detail.citekey)}</span>`;
  initTranslate({ citekey, detail, goToPage, followPage, ask: reader.ask });   // 번역 탭은 해설과 따로 동작한다
  initAssistant({ citekey, detail, goToPage });                // 조교 탭도 따로 동작한다
  initRelated({ citekey });                                    // 연관 논문 탭: 탭을 처음 볼 때 조회한다
  const cover = initCover({ citekey, panel: $("panelExplain"), cover: $("explainCover"), open: $("explainOpen"), toTutor: $("explainToTutor"), tutorTab: $("tabTutor") });
  // 튜터 탭: 진행 중이면 해설보다 먼저 덮개를 씌운다(해설이 잠깐 보이지 않게). 조회가 느리거나 실패해도 기존 화면을 막지 않는다
  await Promise.race([initTutor({ citekey, detail, goToPage, onActive: cover }).catch((e) => console.error("튜터 탭:", e)), new Promise((r) => setTimeout(r, 1500))]);

  // ?run=은 이 논문의 해설 run일 때만 쓴다(다른 논문의 run을 이 화면에 섞지 않는다)
  const requested = params.get("run");
  const ownRun = (id) => (detail.runs || []).some((r) => r.run_id === id);
  if (requested && !ownRun(requested)) {
    $("note").innerHTML = `<div class="no-note"><div class="error-box">이 논문(${esc(citekey)})의 해설 run이 아닙니다: ${esc(requested)}</div><a href="${location.pathname}">이 논문의 기본 해설 보기</a></div>`;
    $("toc").innerHTML = "";
    initMindmap({ runId: null, canExport: false, goToPage, citekey });
    if (detail.pdf_available) loadPdf(`/api/pdf?citekey=${encodeURIComponent(citekey)}`);
    else $("pdfMsg").textContent = "이 논문의 PDF가 없습니다.";
    return;
  }
  const runId = requested || detail.default_run;
  fillRunSelect(detail.runs, runId);

  let pdfUrl = detail.pdf ? `/api/pdf?citekey=${encodeURIComponent(citekey)}` : null;
  let mindmapRun = null;                                     // 마인드맵은 공용 기록의 점검 통과 해설만(paper_run mindmap)
  let mindmap = null;
  if (runId) {
    const shown = await showRun(runId);
    if (shown.pdfUrl) pdfUrl = shown.pdfUrl;                 // 해설이 가리키는 PDF(frontmatter pdf)를 우선한다
    mindmapRun = shown.mindmapRun;
  }
  exFlow = initExplainGen(detail, {
    shown: Boolean(runId), ask: reader.ask,
    onKeypoints: async (done) => {                           // 보던 절을 지키며 다시 그리고, 파일 없이 끝난 실패는 사유를 보인다
      if (!shownRun) return;
      const sc = $("noteScroll"), a = anchorAt(sc, SECTION_SEL);
      await showRun(shownRun, true);
      const el = a && document.getElementById(a.el.id);
      if (el?.getClientRects().length) {
        const r = el.getBoundingClientRect();
        sc.scrollTop += r.top - sc.getBoundingClientRect().top + a.ratio * r.height;
      }
      const msg = $("kpMsg");
      if (msg && done?.status !== "passed" && done?.message && ["none", "broken"].includes(msg.closest(".kp-card")?.dataset.state)) {
        msg.textContent = done.message;
        msg.hidden = false;
      }
    },
    onNote: async (id, now) => {                             // 화면에서 만든 해설이 끝났다: 새로고침 없이 연다
      const url = new URL(location.href);
      url.searchParams.delete("run");                          // 옛 판을 골라 보던 주소면 새 판으로 남긴다
      history.replaceState(null, "", url);
      fillRunSelect(now.runs, id);
      const shown = await showRun(id);
      if (!pdfUrl && shown.pdfUrl) loadPdf(pdfUrl = shown.pdfUrl);   // 열 때 PDF가 없었으면(업로드 해설 대기) 지금 연다
      if (shown.mindmapRun) mindmap.setRun(shown.mindmapRun);
    },
  });
  mindmap = initMindmap({ runId: mindmapRun, canExport: Boolean(mindmapRun), goToPage, citekey });
  if (!pdfUrl && detail.pdf_available) pdfUrl = `/api/pdf?citekey=${encodeURIComponent(citekey)}`;
  if (pdfUrl) loadPdf(pdfUrl);
  else $("pdfMsg").textContent = "이 논문의 PDF가 없습니다.";
}

main();
