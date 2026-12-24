// 목록 화면: 논문 표, 해설 생성(citekey·업로드), 작업 진행 상태. 좁은 화면에서는 표가 카드로 쌓이고 칸 이름은 td[data-label]로 보인다.
// 작업은 논문(citekey)별 카드로 묶고 논문 행과 서로 이동한다. 묶기는 화면에서만 하고 작업 기록은 그대로다.
import { getJSON, postJSON, postForm, esc, fmtTime, elapsed, jobBadge, runBadge, STAGE_LABEL } from "./common.js";

const $ = (id) => document.getElementById(id);
// byCk·webRuns는 목록·작업을 읽기 전에는 null(모름)이다. record: 작업 기록 파일의 보관·문제(옛 API에는 없다)
const NO_RECORD = { broken: [], problem: null, blocked: false };
// marks: 읽음 표시(null = 아직 못 읽음·옛 API), suggest: 내 기록이 있어 읽음 표시를 제안할 논문
const state = { papers: [], byCk: null, marks: null, suggest: new Set(), jobs: [], record: NO_RECORD, webRuns: null, scope: "work", q: "", upload: { sha256: null, ok: false, seq: 0, checkSeq: 0 } };
let suggestAbort = null;                                    // 앞선 제안 요청(새 파일을 고르면 끊는다, 서버도 앞선 실행을 끝낸다)
try { state.scope = localStorage.getItem("pw.scope") || "work"; } catch { /* 저장소를 못 쓰면 기본값 */ }

function msg(text, kind) {
  const el = $("genMsg");
  el.textContent = text || "";
  el.className = "form-msg" + (kind ? " " + kind : "");
  state.msg = text || "";
  $("genState").classList.toggle("bad-text", kind === "bad");
  genState();
}

// 휴대폰 폭: 해설 생성·작업 칸을 접어 논문 목록을 먼저 보인다(app.css). 접힌 동안 결과 글·보류·진행 수를 단추 옆에 보인다
function genState() {
  const n = state.jobs.filter(isActive).length;
  const bad = groupJobs(state.jobs).flatMap((g) => g.shown).filter(isBad).length;
  const rec = state.record.blocked ? "작업 기록 문제로 실행 안 함" : state.record.problem ? "작업 기록을 읽지 못함" : state.record.broken.length ? "지난 작업 기록 따로 보관" : "";
  $("genState").classList.toggle("two", Boolean(rec));
  const text = [rec, state.msg, state.jobsError && "작업 상태를 읽지 못함", state.hold && "작업 보류 중", n && `진행 ${n}건`, bad && `최근 실패·중단 ${bad}건`].filter(Boolean).join(" · ");
  if ($("genState").textContent !== text) $("genState").textContent = text;
}
function setGen(open) {
  document.querySelector(".list-main").classList.toggle("gen-open", open);
  $("genMore").setAttribute("aria-expanded", String(open));
}
$("genMore").addEventListener("click", () => setGen($("genMore").getAttribute("aria-expanded") !== "true"));

// ── 다시 그리기·이동 ──

const drawn = new WeakMap();

// 내용이 바뀐 때만 다시 그리고(누르는 중인 단추가 바뀌지 않게), 다시 그려도 펼침·키보드 초점·칸 스크롤 위치를 되돌린다.
// 찾을 때는 dataset 값을 비교한다(citekey로 선택자를 만들지 않는다)
function redraw(box, html) {
  if (drawn.get(box) === html) return;
  const open = new Set([...box.querySelectorAll("details[open]")].map((d) => d.dataset.prev));
  const at = box.contains(document.activeElement) ? document.activeElement : null;
  const key = at?.dataset.fk, ck = at?.closest("[data-ck]")?.dataset.ck, top = box.scrollTop;
  box.innerHTML = html;
  drawn.set(box, html);
  box.querySelectorAll("details").forEach((d) => { d.open = open.has(d.dataset.prev); });
  if (box === $("rows")) fitTable();
  box.scrollTop = top;
  if (!at || at === box) return;
  const same = [...box.querySelectorAll("[data-fk]")].find((e) => e.dataset.fk === key);
  same?.focus({ preventScroll: true });
  if (document.activeElement !== same) findCk(box, ck)?.focus({ preventScroll: true });   // 그 단추가 없어졌으면(취소 끝남 등) 카드·행으로
}

// 긴 citekey·배지로 표가 칸보다 넓어질 때만 열 너비를 정해 두고 글을 줄바꿈한다(app.css .tight). 넘치지 않는 표의 배치는 그대로다
const papersTable = document.querySelector("table.papers");
function fitTable() {
  const wrap = papersTable.parentElement;
  papersTable.classList.remove("tight");
  papersTable.classList.toggle("tight", wrap.scrollWidth > wrap.clientWidth);
}
new ResizeObserver(() => requestAnimationFrame(fitTable)).observe(papersTable.parentElement);   // 창 크기·스크롤 막대로 폭이 바뀔 때

function findCk(box, ck) {
  return [...box.querySelectorAll("[data-ck]")].find((e) => e.dataset.ck === ck);
}

function goTo(el) {
  if (!el) return;
  el.scrollIntoView({ block: "center" });
  el.focus({ preventScroll: true });
  el.classList.add("flash");
  setTimeout(() => el.classList.remove("flash"), 2000);
}

// 작업 카드 → 논문 행. 범위·검색 때문에 안 보이면 그것만 바꾼다(저장한 범위는 그대로)
function goToPaper(ck) {
  const p = state.byCk?.get(ck);
  if (!p) return;
  if (!matches(p)) state.q = $("q").value = "";
  if (!inScope(p)) state.scope = "all";
  renderPapers();
  goTo(findCk($("rows"), ck));
}

// 논문 행 → 작업 카드. 휴대폰에서 접혀 있으면 펼친다
function goToJobs(ck) {
  if (!$("topGrid").getClientRects().length) setGen(true);
  goTo(findCk($("jobs"), ck));
}

// ── 논문 표 ──

function checkCell(p) {
  const l = p.explain.latest;
  if (!l) return '<span class="muted">—</span>';
  if (l.check === "passed") return '<span class="badge ok">passed</span>';
  if (l.status === "running") {
    const stage = state.jobs.find((j) => j.status === "running" && j.run_id === l.run_id)?.stage || l.current;   // 작업 칸과 같은 단계
    return `<span class="badge run"><span class="dot"></span>${esc(STAGE_LABEL[stage] || stage || "실행 중")}</span>`;
  }
  const code = l.check || l.failure_code || l.status;
  return `<span class="badge bad" title="${esc(l.failure_detail || "")}">${esc(code)}</span>`;
}

function verifiedCell(p) {
  const v = p.verified;
  if (!v) return '<span class="muted">—</span>';
  const label = v.source === "run" ? "있음" : "있음(이전)";
  const title = v.source === "run" ? `paper_run read/verify: ${v.run_id}` : `실행 기록이 없는 검증 노트 ${v.checked || ""}`;
  return `<span class="badge ok" title="${esc(title)}">✓ ${label}</span>`;
}

// "4회 · 웹 1". 웹 실행은 작업 기록의 run-id와 같은 run만 센다. 옛 API(run_ids 없음)나 작업을 못 읽었거나 기록 일부를 잃었으면 횟수만
function runCount(x) {
  if (!x.count) return "";
  const web = state.webRuns && Array.isArray(x.run_ids) ? x.run_ids.filter((id) => state.webRuns.has(id)).length : null;
  const tip = web === null ? "" : ` title="작업 기록과 run-id가 같은 실행 ${web}회 · 그 밖 ${x.count - web}회"`;
  return ` <span class="muted small nowrap"${tip}>${x.count}회${web === null ? "" : ` · 웹&nbsp;${web || "없음"}`}</span>`;
}

function translateCell(p) {
  if (!p.translate) return '<span class="muted small" title="서버를 다시 켜면 번역 상태가 보입니다">확인 불가</span>';   // 옛 API
  return runBadge(p.translate.latest) + runCount(p.translate);
}

// 그 논문의 작업 카드로 가는 단추와 대기·실행 중 표시(작업이 있는 논문만)
function rowJobs(ck) {
  const jobs = state.jobs.filter((j) => String(j.citekey ?? "") === ck);
  if (!jobs.length) return "";
  const active = jobs.filter(isActive).map((j) => `<span class="badge ${j.status === "running" ? "run" : "muted"}">${j.status === "running" ? '<span class="dot"></span>' : ""}${esc(kindName(j))} ${j.status === "running" ? "실행 중" : "대기"}</span>`);
  return `<div class="p-jobs"><button class="btn small" type="button" data-to-jobs="${esc(ck)}" data-fk="j:${esc(ck)}" aria-label="작업 ${jobs.length}건: ${esc(ck)} 작업 카드로 이동">작업 ${jobs.length}건</button>${active.join("")}</div>`;
}

// 읽음 켜고 끄기. 제안은 보이기만 하고 저절로 켜지 않는다
function readCell(p) {
  if (!state.marks) return "";                               // 읽음 기록을 못 읽었다(알림은 표 위에)
  const ck = esc(p.citekey), m = state.marks[p.citekey], on = Boolean(m?.read);
  const tip = !on && state.suggest.has(p.citekey) ? '<span class="small p-suggest">내 기록이 있습니다. 읽음으로 표시할까요?</span>' : "";
  const label = on ? `✓ 읽음 ${esc(fmtTime(m.at).slice(0, 11))}` : "읽음으로 표시";
  return `<div class="p-read"><button class="btn small" type="button" aria-pressed="${on}" data-read="${ck}" data-fk="r:${ck}" aria-label="${label}: ${ck}">${label}</button>${tip}</div>`;
}

function rowHtml(p) {
  const href = `/paper/${encodeURIComponent(p.citekey)}`;
  const sub = [p.authors, p.year, p.venue].filter(Boolean).map(esc).join(" · ");
  const latest = p.explain.latest;
  const canGen = p.pdf && !p.explain.passed_run;            // 통과한 해설이 있으면 다시 만들기는 논문 화면에서
  const viewable = p.pdf || p.explain.passed_run || p.upload;
  return `<tr data-ck="${esc(p.citekey)}" tabindex="-1">
    <td>
      ${viewable ? `<a class="p-title" data-fk="t:${esc(p.citekey)}" href="${href}">${esc(p.title)}</a>` : `<span class="p-title">${esc(p.title)}</span>`}
      <div class="p-sub"><code>${esc(p.citekey)}</code>${sub ? " · " + sub : ""}${p.demo ? ' · <span class="badge warn">시험</span>' : ""}</div>
      ${readCell(p)}
      ${rowJobs(p.citekey)}
    </td>
    <td data-label="PDF">${p.pdf ? '<span class="badge">Papers</span>' : p.upload ? '<span class="badge">업로드</span>' : '<span class="muted">—</span>'}</td>
    <td data-label="해설">${runBadge(latest)}${runCount(p.explain)}</td>
    <td data-label="check">${checkCell(p)}</td>
    <td class="small nowrap" data-label="생성">${latest ? esc(fmtTime(latest.created)) : '<span class="muted">—</span>'}</td>
    <td data-label="번역">${translateCell(p)}</td>
    <td data-label="verified">${verifiedCell(p)}</td>
    <td><div class="cell-actions">
      ${viewable ? `<a class="btn small" data-fk="v:${esc(p.citekey)}" href="${href}">보기</a>` : ""}
      ${canGen ? `<button class="btn small ghost" type="button" data-gen="${esc(p.citekey)}" data-fk="g:${esc(p.citekey)}">생성</button>` : ""}
    </div></td>
  </tr>`;
}

function inScope(p) {
  if (state.scope === "work") return Boolean(p.pdf || p.upload || p.explain.count);
  if (state.scope === "read") return Boolean(state.marks?.[p.citekey]?.read);
  return state.scope !== "explained" || Boolean(p.explain.count);
}

function matches(p) {
  const q = state.q.trim().toLowerCase();
  return !q || [p.citekey, p.title, p.authors, p.venue].some((v) => v && String(v).toLowerCase().includes(q));
}

function renderPapers() {
  document.querySelectorAll("#scope button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.scope === state.scope)));
  if (!state.byCk && !state.papersError) return;             // 아직 못 읽음("불러오는 중…" 그대로)
  const rows = state.papers.filter((p) => inScope(p) && matches(p));
  const err = state.papersError ? `<tr><td colspan="8"><div class="error-box">목록을 불러오지 못했습니다: ${esc(state.papersError)}</div></td></tr>` : "";
  const none = state.byCk ? `<tr><td colspan="8" class="empty">${state.scope === "read" && !state.marks ? "읽음 표시를 읽지 못해 좁힐 수 없습니다." : state.scope === "read" && !state.q ? "읽음으로 표시한 논문이 없습니다. 다른 보기에서 \"읽음으로 표시\"를 누르세요." : "조건에 맞는 논문이 없습니다."}</td></tr>` : "";
  redraw($("rows"), err + (rows.length ? rows.map(rowHtml).join("") : none));
}

let marksSeq = 0;

async function loadMarks() {
  const seq = ++marksSeq;
  const note = $("readNote");
  try {
    const d = await getJSON("/api/reading");
    if (seq !== marksSeq) return;
    state.marks = d.problem ? null : d.marks || null;
    state.suggest = new Set(d.suggest || []);
    note.textContent = d.problem || "";
  } catch (e) {
    if (seq !== marksSeq) return;
    note.textContent = `읽음 표시를 읽지 못했습니다: ${e.message}`;   // 앞서 읽은 표시는 그대로 둔다
  }
  note.hidden = !note.textContent;
  renderPapers();
}

async function toggleRead(ck) {
  const seq = ++marksSeq;                                    // 앞서 보낸 조회의 늦은 응답이 방금 누른 것을 되돌리지 않게
  try {
    const r = await postJSON(`/api/reading/papers/${encodeURIComponent(ck)}`, { read: !state.marks?.[ck]?.read });
    if (state.marks) state.marks[ck] = { read: r.read, at: r.at };
    state.suggest.delete(ck);
    $("readNote").textContent = "";
  } catch (e) {
    $("readNote").textContent = `읽음 표시를 바꾸지 못했습니다(${ck}): ${e.message}`;
  }
  $("readNote").hidden = !$("readNote").textContent;
  if (seq === marksSeq) renderPapers();
}

let papersSeq = 0;

async function loadPapers() {
  const seq = ++papersSeq;
  try {
    const data = await getJSON("/api/papers");
    if (seq !== papersSeq) return;                           // 늦게 온 앞선 응답
    state.papers = data.papers;
    state.byCk = new Map(data.papers.map((p) => [p.citekey, p]));
    state.papersError = null;
    const c = data.counts;
    $("counts").textContent = `전체 ${c.total} · PDF ${c.pdf} · 해설 통과 ${c.explained} · verified ${c.verified}`;
    $("demoBadge").hidden = !data.demo;
    $("ckList").innerHTML = data.papers.filter((p) => p.pdf)
      .map((p) => `<option value="${esc(p.citekey)}">${esc(p.title)}</option>`).join("");
  } catch (e) {
    if (seq !== papersSeq) return;
    state.papersError = e.message || "알 수 없는 오류";      // 앞서 읽은 표는 남기고 다음 작업 조회 때 다시 읽는다
  }
  renderPapers();
  renderJobs();                                              // 카드의 제목·"논문 행으로"
}

// ── 작업 ──

const FAMILY = { explain: "해설", translate: "번역" };
const family = (j) => (j.op === "translate" || j.op === "resume" ? "translate" : "explain");   // 서버 job_op·op_family와 같은 규칙
const kindName = (j) => FAMILY[family(j)] + (j.op === "resume" ? "(이어 하기)" : j.op === "keypoints" ? "(핵심 표시)" : "");
const isActive = (j) => j.status === "queued" || j.status === "running";
const isBad = (j) => j.status === "failed" || j.status === "interrupted";
const hasResult = (j) => j.status === "passed" && Boolean(j.note_run_id);

// 작업(서버 순서 = 최근 순) → 논문별 묶음. shown = 종류별 최신 + 대기·실행 중(접지 않음), prev = 나머지(접음). 실행 중 → 대기 → 최근 작업 순
function groupJobs(jobs) {
  const by = new Map();
  for (const j of jobs) {
    const ck = String(j.citekey ?? "");
    by.set(ck, [...(by.get(ck) || []), j]);
  }
  return [...by].map(([ck, list]) => {
    const keep = Object.keys(FAMILY).flatMap((f) => list.filter((j) => family(j) === f).filter((j, i) => i === 0 || isActive(j)));
    const rank = list.some((j) => j.status === "running") ? 2 : list.some(isActive) ? 1 : 0;
    return { ck, jobs: list, shown: keep, prev: list.filter((j) => !keep.includes(j)), rank };
  }).sort((a, b) => b.rank - a.rank);
}

// older: 최신이 통과가 아닐 때 닿게 할 같은 종류의 앞선 통과 작업
function jobHtml(j, older) {
  let meta = "";
  if (j.status === "running") {
    const stage = j.stage ? `${STAGE_LABEL[j.stage] || j.stage}${j.attempt > 1 ? ` (${j.attempt}회차)` : ""}` : "시작 중";
    meta = `${esc(stage)} · <span data-since="${esc(j.started)}"></span> 경과 · ${esc(fmtTime(j.started))} 시작${j.run_id ? ` · <code>${esc(j.run_id)}</code>` : ""}`;
    if (j.cancel_requested) meta = `취소 중(하위 프로세스를 끝내는 중) · ${meta}`;
  } else if (j.status === "queued") {
    meta = `대기 중 · ${esc(fmtTime(j.created))} 접수`;
  } else {
    const why = j.message || j.failure?.detail || j.failure?.code || (isBad(j) ? "사유 기록 없음" : "");
    meta = [fmtTime(j.ended || j.started || j.created), why, j.started && elapsed(j.started, j.ended)].filter(Boolean).map(esc).join(" · ");
    if (j.export && j.export.path) meta += ` · <span title="${esc(j.export.path)}">노트: ${esc(String(j.export.path).split(/[\\/]/).pop())}</span>`;
    if (!j.run_id && !j.note_run_id) meta += " · 실행 기록 없음";
  }
  if ((j.model_warnings || []).length) meta += `<span class="warn-text" data-mw="${esc(j.id)}"></span>`;   // 글은 아래 renderJobs가 textContent로
  const name = `${kindName(j)} ${j.citekey}`;
  // 번역 결과는 번역 탭에서 연다(?run=은 해설 run만 받는다). 여러 판이면 번역 탭에서 고른다
  const result = (r) => `/paper/${encodeURIComponent(r.citekey)}?${family(r) === "translate" ? "tab=translate" : `run=${encodeURIComponent(r.note_run_id)}`}`;
  const done = hasResult(j) ? j : !isActive(j) && older;
  const label = done === j ? "결과 열기" : "이전 결과 열기";
  const open = done ? `<a class="btn small${done === j ? " primary" : ""}" data-fk="o:${esc(j.id)}" href="${esc(result(done))}" aria-label="${label}: ${esc(`${name} ${fmtTime(done.ended || done.created)}`)}"${family(done) === "translate" ? ' title="번역 탭을 엽니다(최근 통과본. 다른 판은 번역 탭에서 고릅니다)"' : ""}>${label}</a>` : "";
  const canCancel = j.status === "queued" || (j.status === "running" && !j.cancel_requested);
  const cancel = canCancel ? `<button class="btn small ghost" type="button" data-cancel="${esc(j.id)}" data-fk="c:${esc(j.id)}" aria-label="취소: ${esc(name)}" title="${j.status === "running" ? "실행 중인 paper_run과 하위 프로세스를 모두 끝낸다(run은 interrupted로 남음)" : "대기 작업 취소"}">취소</button>` : "";
  return `<div class="job" data-status="${esc(j.status)}">
    ${jobBadge(j.status)}
    <span class="who" title="${esc(j.target)}">${esc(kindName(j))}${j.kind === "upload" ? ' <span class="muted small">업로드</span>' : ""}</span>
    <span class="actions">${open}${cancel}</span>
    <span class="meta${isBad(j) ? " bad" : ""}">${meta}</span>
  </div>`;
}

function cardHtml(g) {
  const p = state.byCk?.get(g.ck);
  const ck = esc(g.ck);
  const title = p && p.title !== g.ck ? `<span class="jc-title">${esc(p.title)}</span>` : "";
  const go = p ? `<button class="btn small" type="button" data-to-paper="${ck}" data-fk="p:${ck}" aria-label="논문 행으로: ${ck}">논문 행으로</button>`
    : state.byCk ? '<span class="muted small">목록에 없음</span>' : "";
  const older = (j) => g.jobs.slice(g.jobs.indexOf(j) + 1).find((x) => family(x) === family(j) && hasResult(x));
  const n = (s) => g.prev.filter((j) => j.status === s).length;
  const sum = [`이전 실행 ${g.prev.length}건`, n("failed") && `실패 ${n("failed")}`, n("interrupted") && `중단 ${n("interrupted")}`].filter(Boolean).join(" · ");
  const prev = g.prev.length ? `<details class="jc-prev" data-prev="${ck}"><summary data-fk="s:${ck}">${sum}</summary>${g.prev.map((j) => jobHtml(j)).join("")}</details>` : "";
  return `<li class="job-card" data-ck="${ck}" tabindex="-1">
    <div class="jc-head"><div class="jc-name">${title}<code>${ck || "citekey 없음"}</code></div>${go}</div>
    ${g.shown.map((j) => jobHtml(j, older(j))).join("")}${prev}
  </li>`;
}

let pollTimer = null;
let lastSig = null;
let jobsSeq = 0;

function renderJobs() {
  if (state.runner === undefined && !state.jobsError) return;   // 아직 못 읽음
  const { broken, problem, blocked } = state.record;
  const kept = broken.slice(0, 3).map((b) => `${b.at ? `${esc(fmtTime(b.at))} ` : ""}<code>${esc(b.name)}</code>`).join(", ") + (broken.length > 3 ? ` 외 ${broken.length - 3}개` : "");
  redraw($("jobsNote"), broken.length ? `작업 기록에 읽을 수 없는 내용이 있어 원본을 따로 남겼습니다: ${kept}(web/jobs 폴더). 해설·번역 결과는 그대로입니다. 파일을 옮기면 이 알림이 없어집니다.` : "");
  let note = "";
  if (state.jobsError) note += `<li class="error-box">작업 상태를 읽지 못했습니다: ${esc(state.jobsError)}${state.jobs.length ? " (아래는 마지막으로 읽은 상태)" : ""}</li>`;
  else if (blocked) note += `<li class="error-box">작업 기록 파일 문제로 실행기를 시작하지 않았습니다(새 해설·번역을 받지 않음): ${esc(problem)}. 기록 파일은 덮어쓰지 않았고 해설·번역 결과는 그대로입니다. 고치면 자동으로 시작합니다. 아래는 기록 보기입니다.</li>`;
  else if (!state.runner) note += '<li class="empty">이 서버는 지금 실행기가 없습니다(다른 서버가 쓰는 중이거나 앞서 강제 종료된 서버의 paper_run이 아직 실행 중). 끝나면 자동으로 넘겨받습니다. 아래는 기록 보기입니다.</li>';
  if (problem && !blocked) note += `<li class="error-box">작업 기록을 모두 읽지 못했습니다: ${esc(problem)}. 기록 파일은 그대로 두었고 해설·번역 결과도 그대로입니다.</li>`;
  if (state.hold) note += `<li class="error-box">다음 작업 보류: ${esc(state.hold.reason)} (${esc(fmtTime(state.hold.since))}부터, 5초마다 다시 확인해 남은 프로세스가 없으면 풉니다)</li>`;
  redraw($("jobs"), note + (groupJobs(state.jobs).map(cardHtml).join("") || (state.runner && !state.jobsError ? `<li class="empty">${broken.length || problem ? "남아 있는 작업 기록이 없습니다." : "아직 작업이 없습니다."}</li>` : "")));
  $("jobs").querySelectorAll("[data-since]").forEach((e) => { e.textContent = elapsed(e.dataset.since); });   // 경과 시간은 글자만 고친다
  const byId = new Map(state.jobs.map((j) => [j.id, j]));
  $("jobs").querySelectorAll("[data-mw]").forEach((e) => { e.textContent = ` · 모델 설정: ${(byId.get(e.dataset.mw)?.model_warnings || []).join(" / ")}`; });
}

async function loadJobs() {
  const seq = ++jobsSeq;
  try {
    const data = await getJSON("/api/jobs");
    if (seq !== jobsSeq) return;                             // 늦게 온 앞선 응답(취소 직후 옛 상태로 되돌아가지 않게)
    const sig = JSON.stringify([data.runner, data.jobs.map((j) => [j.id, j.status, j.run_id])]);
    const record = { ...NO_RECORD, ...data.record };
    const lost = record.broken.length || record.problem;     // 보관 파일에 있는 작업을 모르므로 일치하는 것이 있어도 수를 정할 수 없다
    // 시작하지 않은 작업(대기 중 취소한 이어 하기 등)은 웹에서 실행한 것이 아니다. 실행기 없는 서버의 빈 목록은 기록을 못 읽은 것일 수 있어 모름
    state.webRuns = !lost && (data.runner || data.jobs.length) ? new Set(data.jobs.filter((j) => j.started).flatMap((j) => [j.run_id, j.note_run_id]).filter(Boolean)) : null;
    Object.assign(state, { jobs: data.jobs, hold: data.hold, runner: data.runner, record, jobsError: null });
    if (state.papersError || (lastSig !== null && sig !== lastSig)) loadPapers();   // 작업이 시작·끝나면 표도 새로 읽는다
    lastSig = sig;
    schedule(!data.runner || data.jobs.some(isActive) ? 2000 : 10000);
  } catch (e) {
    if (seq !== jobsSeq) return;
    state.jobsError = e.message || "알 수 없는 오류";
    schedule(10000);
  }
  genState();
  renderJobs();
  renderPapers();                                            // 행의 작업 단추·상태·웹 횟수
}

function schedule(ms) {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(loadJobs, ms);
}

async function submitCitekey(ck) {
  msg("");
  try {
    const job = await postJSON("/api/jobs", { citekey: ck });
    msg(`${job.citekey}: 작업을 넣었습니다(${job.status_label}).`, "ok");
    loadJobs();
  } catch (e) {
    msg(e.message, "bad");
  }
}

// ── 이벤트 ──

$("ckForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const ck = $("ckInput").value.trim();
  if (ck) submitCitekey(ck);
});

// ── 업로드 citekey 제안·검사 ──

const SRC_LABEL = {
  metadata: "PDF 메타데이터", "page1:after-title": "1쪽 제목 아래", "page1:largest-font": "1쪽 가장 큰 글자",
  "page1:arxiv": "1쪽 arXiv 번호", "page1:journal-header": "1쪽 학술지 머리말", "page1:published": "1쪽 발표일",
  "page1:copyright": "1쪽 저작권 표시", "page1:month-year": "1쪽 월·연도", "page1:venue": "1쪽 학회·학술지 줄",
  "page1:venue-short": "1쪽 학회 약칭", "page1:most-common": "1쪽에 가장 많은 연도(약함)",
  "metadata:creationDate": "PDF 생성일(약함)", none: "못 찾음",
};

function checkHtml(c) {
  if (!c) return "";
  const head = c.ok ? '<span class="ok">✓ 쓸 수 있는 citekey</span>' : '<span class="bad">✗ 쓸 수 없음</span>';
  const items = [...(c.errors || []).map((e) => `<li class="bad">${esc(e)}</li>`), ...(c.warnings || []).map((w) => `<li class="warn">${esc(w)}</li>`)];
  return head + (items.length ? `<ul>${items.join("")}</ul>` : "");
}

function setUploadCheck(c) {
  state.upload.ok = !!(c && c.ok);
  $("ckCheck").innerHTML = checkHtml(c);
  $("upSubmit").disabled = !state.upload.ok;
}

function resetUpload() {
  state.upload = { sha256: null, ok: false, seq: state.upload.seq + 1, checkSeq: state.upload.checkSeq + 1 };
  $("ckSuggest").hidden = true;
  $("ckWhy").innerHTML = "";
  $("ckCheck").innerHTML = "";
  $("upSubmit").disabled = false;
}

async function suggestCitekey(f) {
  const seq = ++state.upload.seq;
  $("ckSuggest").hidden = false;
  $("ckWhy").textContent = "citekey 제안 중… (PDF 메타데이터·1쪽 텍스트만 읽음, 외부 조회 없음)";
  $("ckCheck").innerHTML = "";
  $("upSubmit").disabled = true;
  const form = new FormData();
  form.append("file", f);
  if (suggestAbort) suggestAbort.abort();
  suggestAbort = new AbortController();
  try {
    const r = await postForm("/api/citekey/suggest", form, { signal: suggestAbort.signal });
    if (seq !== state.upload.seq) return;                     // 그새 다른 파일을 골랐다
    state.upload.sha256 = r.sha256;
    const p = r.parts || {};
    const a = p.author || {}, y = p.year || {}, t = p.title || {};
    const why = [
      `첫 저자 <b>${esc(a.value || "—")}</b>(${esc(SRC_LABEL[a.source] || a.source)})`,
      `연도 <b>${esc(y.value || "nd")}</b>(${esc(SRC_LABEL[y.source] || y.source)})`,
      `핵심어 <b>${esc(p.keyword || "—")}</b>(제목: ${esc((t.value || "—").slice(0, 80))})`,
    ].join(" · ");
    const extra = [];
    if (r.base && r.suggested && r.base !== r.suggested) extra.push(`기본 제안 <code>${esc(r.base)}</code>이(가) 겹쳐 <code>${esc(r.suggested)}</code>로 바꿈`);
    if (r.same_as_papers) extra.push(`이 PDF는 ${esc(r.same_as_papers)}와 같은 파일입니다(등록된 citekey로 생성해도 됩니다)`);
    for (const w of p.warnings || []) extra.push(esc(w));
    $("ckWhy").innerHTML = `제안 <code>${esc(r.suggested || "")}</code> ← ${why}${extra.length ? "<br>" + extra.join("<br>") : ""}<br><span class="muted">규칙: ${esc(p.rule || "")}. 고쳐서 확정할 수 있습니다.</span>`;
    $("upCitekey").value = r.suggested || "";
    setUploadCheck(r.check);
  } catch (e) {
    if (seq !== state.upload.seq || e.name === "AbortError") return;
    $("ckWhy").innerHTML = `<span class="bad">${esc(e.message)}</span> citekey를 직접 적어 주세요.`;
    state.upload.sha256 = null;
    checkTyped();
  }
}

let checkTimer = null;
function checkTyped() {
  clearTimeout(checkTimer);
  checkTimer = setTimeout(async () => {
    const ck = $("upCitekey").value.trim();
    if (!$("fileInput").files[0]) return;
    if (!ck) { setUploadCheck({ ok: false, errors: ["citekey를 적어 주세요"], warnings: [] }); return; }
    const q = new URLSearchParams({ citekey: ck });
    if (state.upload.sha256) q.set("sha256", state.upload.sha256);
    const mine = ++state.upload.checkSeq;
    // 응답이 지금 입력(정규화)과 같고 가장 최근 요청일 때만 반영한다(늦게 온 옛 응답이 새 입력 상태를 덮지 않게)
    const current = () => mine === state.upload.checkSeq && $("upCitekey").value.trim().normalize("NFC") === ck.normalize("NFC");
    try {
      const r = await getJSON(`/api/citekey/check?${q}`);
      if (!current() || r.citekey !== ck.normalize("NFC")) return;
      setUploadCheck(r);
    } catch (e) {
      if (current()) setUploadCheck({ ok: false, errors: [e.message], warnings: [] });
    }
  }, 250);
}

$("fileInput").addEventListener("change", () => {
  const f = $("fileInput").files[0];
  $("fileName").textContent = f ? f.name : "PDF 파일 고르기";
  $("fileLabel").classList.toggle("has-file", !!f);
  resetUpload();
  if (f) suggestCitekey(f);
});

$("upCitekey").addEventListener("input", () => { $("ckSuggest").hidden = false; checkTyped(); });

$("upForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = $("fileInput").files[0];
  if (!f) return msg("PDF 파일을 고르세요.", "bad");
  const ck = $("upCitekey").value.trim();
  if (!ck) return msg("citekey를 적어 주세요(파일을 고르면 제안합니다).", "bad");
  if (!state.upload.ok) return msg("citekey 검사를 통과하지 못했습니다. 위 안내를 보고 고쳐 주세요.", "bad");
  const form = new FormData();
  form.append("file", f);
  form.append("citekey", ck);
  msg("올리는 중…");
  try {
    const job = await postForm("/api/jobs/upload", form);
    msg(`${job.citekey}: 올렸고 작업을 넣었습니다(${job.upload}).`, "ok");
    $("upForm").reset();
    $("fileName").textContent = "PDF 파일 고르기";
    $("fileLabel").classList.remove("has-file");
    resetUpload();
    loadJobs();
  } catch (err) {
    msg(err.message, "bad");
  }
});

$("rows").addEventListener("click", (e) => {
  const b = e.target.closest("[data-gen], [data-to-jobs], [data-read]");
  if (!b) return;
  if (b.dataset.read) toggleRead(b.dataset.read);
  else if (b.dataset.gen) submitCitekey(b.dataset.gen);
  else goToJobs(b.dataset.toJobs);
});

$("jobs").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-cancel], [data-to-paper]");
  if (!b) return;
  if (!b.dataset.cancel) { goToPaper(b.dataset.toPaper); return; }
  try {
    await postJSON(`/api/jobs/${encodeURIComponent(b.dataset.cancel)}/cancel`);
  } catch (err) {
    msg(err.message, "bad");
  }
  loadJobs();
});

$("q").addEventListener("input", (e) => { state.q = e.target.value; renderPapers(); });
$("scope").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-scope]");
  if (!b) return;
  state.scope = b.dataset.scope;
  try { localStorage.setItem("pw.scope", state.scope); } catch { /* 무시 */ }
  renderPapers();
});

loadPapers();
loadMarks();
loadJobs();
