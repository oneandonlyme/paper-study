// 번역 탭: 원문·번역 나란히 / 번역만, 문단을 누르면 왼쪽 PDF가 그 쪽으로 간다.
// 번역 생성은 기존 작업 실행기(한 번에 1건, 취소 가능)를 쓰고 덩어리 진행(n/N)을 보여 준다. 중단·실패한 run은 이어 한다.
// 서버 JSON의 글(원문·번역·용어)은 모두 textContent로만 넣는다(HTML로 해석하지 않는다, 링크도 만들지 않는다).
import { getJSON, postJSON, fmtTime, elapsed } from "./common.js";
import { PHONE_QUERY } from "./view.js";
import { trackPos } from "./pos.js";

const $ = (id) => document.getElementById(id);
const KIND_LABEL = {
  text: "본문", heading: "제목", caption: "캡션", figure: "그림·표", math: "수식",
  references: "참고문헌", furniture: "머리말·꼬리말",
};
const ORIGINAL_ONLY = new Set(["references", "furniture"]);
const RUN_LABEL = { passed: "통과", failed: "실패", interrupted: "중단", running: "실행 중", created: "생성됨" };
const POLL_MS = 2000;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

function badge(text, cls = "") {
  return el("span", `badge ${cls}`.trim(), text);
}

// 보기 방식: 사용자가 고른 값(pw.trMode "ko"|"pair")이 있으면 그것을, 없거나 엉뚱한 값이면 휴대폰은 "번역만", 넓은 화면은 "나란히"(지금까지와 같다)
export function trModeFor(saved, phone) {
  return saved === "ko" || saved === "pair" ? saved : (phone ? "ko" : "pair");
}

export function initTranslate({ citekey, detail, goToPage }) {
  const st = {
    detail, runId: null, mode: "pair", job: null, timer: null, loading: false, posting: false, hold: false,
    openSrc: new Set(),                                       // 번역만 볼 때 원문을 펼친 문단(이 화면을 닫을 때까지)
  };
  let saved = null;
  try { saved = localStorage.getItem("pw.trMode"); } catch { /* 저장소를 못 쓰면 기본값 */ }
  st.mode = trModeFor(saved, matchMedia(PHONE_QUERY).matches);
  const trPos = trackPos({ citekey, kind: "tr", scroller: $("trScroll"), sel: "#trDoc .tr-row[data-id]", idOf: (el) => el.dataset.id });

  // ── 탭(해설·번역·조교: 탭 목록을 화면에서 읽는다, ?tab=translate|assistant) ──
  const tabs = [...document.querySelectorAll('.pane-tabs [role="tab"]')];
  function selectTab(tab, focus = false) {
    tabs.forEach((t) => {
      const on = t === tab;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
      $(t.getAttribute("aria-controls")).hidden = !on;
    });
    if (focus) tab.focus();
    const url = new URL(location.href);
    if (tab.dataset.tab) url.searchParams.set("tab", tab.dataset.tab); else url.searchParams.delete("tab");
    history.replaceState(null, "", url.pathname + url.search + url.hash);
  }
  tabs.forEach((t, i) => {
    t.addEventListener("click", () => selectTab(t));
    t.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      selectTab(tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length], true);
    });
  });
  const wanted = new URLSearchParams(location.search).get("tab");
  const start = tabs.find((t) => wanted && t.dataset.tab === wanted);
  if (start) selectTab(start);

  // ── 보기 방식 ──
  function applyMode() {
    $("trDoc").classList.toggle("mode-ko", st.mode === "ko");
    document.querySelectorAll("#trMode button, #aaMode button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.mode === st.mode)));
  }
  // 위 막대(⋯ 안)의 묶음과 휴대폰 읽기 설정 시트의 묶음이 같은 값을 보이고 같이 바뀐다
  [$("trMode"), $("aaMode")].forEach((group) => group.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-mode]");
    if (!b || (b.dataset.mode !== "ko" && b.dataset.mode !== "pair")) return;
    st.mode = b.dataset.mode;
    try { localStorage.setItem("pw.trMode", st.mode); } catch { /* 무시 */ }
    applyMode();
  }));
  applyMode();

  // ── 문단 → PDF 쪽 ──
  function activate(row) {
    document.querySelectorAll("#trDoc .tr-row.active").forEach((r) => r.classList.remove("active"));
    row.classList.add("active");
    goToPage(Number(row.dataset.page));
  }
  function toggleSrc(row, btn) {
    const on = row.classList.toggle("show-src");
    st.openSrc[on ? "add" : "delete"](row.dataset.id);
    btn.setAttribute("aria-expanded", String(on));
    btn.textContent = on ? "원문 접기" : "원문";
    btn.setAttribute("aria-label", `${row.dataset.id} ${btn.textContent}`);
  }
  $("trDoc").addEventListener("click", (e) => {
    const orig = e.target.closest("button.tr-orig");
    if (orig) { toggleSrc(orig.closest(".tr-row"), orig); return; }          // 원문 펼치기는 PDF 쪽으로 가지 않는다
    const row = e.target.closest(".tr-row[data-page]");
    if (row && !window.getSelection()?.toString()) activate(row);   // 글을 고르는 중이면 쪽을 옮기지 않는다
    const pg = e.target.closest("button.tr-page[data-page]");
    if (pg) goToPage(Number(pg.dataset.page));
  });
  $("trDoc").addEventListener("keydown", (e) => {
    if (e.target.closest("button.tr-orig")) return;                         // 단추의 Enter·Space는 단추가 처리한다
    const row = e.target.closest(".tr-row[data-page]");
    if (row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); activate(row); }
  });

  // ── 번역 보기 ──
  function passedRuns() {
    return (st.detail.translations || []).filter((r) => r.status === "passed" && r.translation);
  }

  function renderRunSelect() {
    const sel = $("trRun");
    const runs = passedRuns();
    sel.replaceChildren(...runs.map((r) => {
      const o = el("option", null, `${fmtTime(r.created)} · ${r.run_id}${r.source !== "pipeline" ? ` (${r.source})` : ""}`);
      o.value = r.run_id;
      return o;
    }));
    sel.hidden = runs.length < 2;
    if (st.runId) sel.value = st.runId;
  }
  $("trRun").addEventListener("change", (e) => loadRun(e.target.value));

  // 번역이 없을 때의 본문: 안내와 "번역 생성" 단추. 상태에 따른 글·단추는 syncGen이 맞춘다
  function renderEmpty() {
    const box = el("div", "no-note tr-empty");
    const title = el("h2"), lead = el("p"), btn = el("button", "btn primary", "번역 생성"), resume = el("p", "small warn-text"), err = el("p", "form-msg bad");
    title.id = "trEmptyTitle";
    title.tabIndex = -1;
    lead.id = "trEmptyText";
    btn.id = "trGenBody";
    btn.type = "button";
    btn.addEventListener("click", generate);
    resume.id = "trEmptyResume";
    resume.append(el("span", null, "새로 생성하면 처음부터 다시 비용이 듭니다. 끝난 덩어리를 살리려면 상태 줄의 \"이어 하기\"를 누릅니다."),
      el("span", "phone-only", "\"이어 하기\" 단추는 오른쪽 위 ⋯ 안에 있습니다."));
    err.id = "trEmptyError";
    err.hidden = true;
    err.setAttribute("role", "alert");
    box.append(title, lead,
      el("p", "muted small", "덩어리(몇 쪽)마다 AI(기본 Claude, AI 모델 설정에서 바꿈)를 도구 없이 1번 부르고, 점검(숫자·인용·수식·누락·쪽)에 걸리면 오류를 붙여 1번 더 부릅니다. 통과한 결과만 저장합니다. 비용은 끝난 뒤 표시됩니다."),
      resume, btn, err);
    $("trDoc").replaceChildren(box);
    syncGen();
    btn.disabled = true;                                      // 첫 작업 확인(poll) 전에는 못 누른다
  }

  // 위(⋯ 안) 단추와 본문 단추는 같은 조건으로 막는다
  function syncGen() {
    const j = st.job, pdf = st.detail.pdf_available;
    const off = Boolean(j) || st.posting || !pdf;
    $("trGen").disabled = off;
    const btn = $("trGenBody");
    $("trGen").closest(".tr-toolbar").classList.toggle("no-tr", Boolean(btn));   // 휴대폰 ⋯에서는 뺀다(app.css)
    if (!btn) return;                                         // 번역을 보고 있다
    btn.disabled = off;
    btn.hidden = Boolean(j);
    $("trEmptyTitle").textContent = !j ? "번역이 아직 없습니다" : j.status === "queued" ? "번역이 대기 중입니다" : "번역을 만드는 중입니다";
    $("trEmptyText").textContent = j ? "끝나면 여기에 번역이 나옵니다. 진행은 위 상태 줄에 보입니다. 다른 화면을 봐도 됩니다."
      : pdf ? "\"번역 생성\"을 누르면 만듭니다. 생성 중에도 다른 화면을 봐도 됩니다." : "이 논문의 PDF가 없어 번역할 수 없습니다.";
    const last = latestRun();
    $("trEmptyResume").hidden = Boolean(j) || st.hold || !(last && (last.status === "interrupted" || last.status === "failed") && last.source === st.detail.translate_source);
  }

  function renderHead(d) {
    const head = el("div", "note-head");
    head.append(el("h1", null, `${d.title} — 번역`));
    const meta = el("div", "meta-row");
    meta.append(d.check === "passed" ? badge("translate_check passed", "ok") : badge(`check ${d.check ?? "없음"}`, "bad"));
    if (d.model) meta.append(badge(d.model));
    if (d.created) meta.append(badge(`생성 ${fmtTime(d.run?.created || d.created)}`));
    meta.append(badge(`PDF ${d.pages}쪽`));
    if (d.chunks != null) meta.append(badge(`덩어리 ${d.chunks}개`));
    const t = d.totals || {};
    if (t.calls != null) meta.append(badge(`호출 ${t.calls}회 · 재시도 ${t.retries ?? 0}회${d.glossary_step?.attempts ? ` (용어집 ${d.glossary_step.attempts}회 포함)` : ""}`));
    if (t.cost_usd != null) meta.append(badge(`$${t.cost_usd}${t.cost_unknown ? ` + 미확인 ${t.cost_unknown}회` : ""}`));
    const s = d.stats || {};
    if (s.glossary_terms != null) {
      const rate = s.glossary_occurrences ? `${s.glossary_consistent}/${s.glossary_occurrences}` : "-";
      meta.append(badge(`용어 ${s.glossary_terms}개 · 처음 표기·같은 번역어 ${rate}`, s.glossary_occurrences && s.glossary_consistent < s.glossary_occurrences ? "warn" : ""));
    }
    if (d.run?.source && d.run.source !== "pipeline") meta.append(badge(`시험 기록(${d.run.source})`, "warn"));
    head.append(meta);
    const legend = el("p", "legend");
    legend.append(el("span", null, "문단을 누르면 왼쪽 PDF가 그 쪽으로 갑니다. 그림·표 안 글자와 깨진 수식은 [원문 p.N 참조], 참고문헌·머리말·꼬리말은 번역하지 않고 원문만 둡니다. 점검은 글자 대조뿐이라 뜻·조건은 원문과 대조해 확인합니다."));
    head.append(legend);
    const order = d.reading_order || {};
    if ((order.reordered_pages || []).length) {
      head.append(el("p", "small muted", `읽기 순서를 다시 맞춘 쪽: ${order.reordered_pages.map((n) => `p.${n}`).join(", ")} (2단 쪽 ${(order.two_column_pages || []).length}개)`));
    }
    if ((d.glossary || []).length) {
      const det = el("details", "tr-gloss");
      det.append(el("summary", null, `용어집 ${d.glossary.length}개`));
      const table = el("table");
      const hr = el("tr");
      ["영문(별칭)", "한국어", "처음", "나온 문단", "처음 표기·같은 번역어", "세지 않음(URL·인용·겹침)"].forEach((h) => hr.append(el("th", null, h)));
      table.append(hr);
      d.glossary.forEach((g) => {
        const tr = el("tr");
        const ex = g.excluded || {};
        tr.append(el("td", null, g.aliases?.length ? `${g.en} (${g.aliases.join(", ")})` : g.en), el("td", null, g.ko),
          el("td", "mono", g.first || ""), el("td", null, g.occurrences ?? ""), el("td", g.misses?.length ? "warn-text" : null,
            g.misses?.length ? `${g.consistent}/${g.occurrences} (다름: ${g.misses.join(", ")})` : (g.consistent ?? "")),
          el("td", "small muted", `${ex.url ?? 0}·${ex.quote ?? 0}·${ex.masked ?? 0}`));
        table.append(tr);
      });
      det.append(table);
      head.append(det);
    }
    if ((d.warnings || []).length) {
      const det = el("details", "tr-warn");
      det.append(el("summary", null, `점검 경고 ${d.warnings.length}건(통과와 무관, 휴리스틱)`));
      const ul = el("ul");
      d.warnings.forEach((w) => ul.append(el("li", null, w)));
      det.append(ul);
      head.append(det);
    }
    return head;
  }

  function renderDoc(d) {
    const frag = document.createDocumentFragment();
    frag.append(renderHead(d));
    let page = null;
    d.paragraphs.forEach((p) => {
      if (p.page !== page) {
        page = p.page;
        const ph = el("div", "tr-pagehead");
        const b = el("button", "tr-page", `p.${page}`);
        b.type = "button";
        b.dataset.page = String(page);
        b.title = `PDF ${page}쪽으로`;
        ph.append(b);
        frag.append(ph);
      }
      const row = el("div", `tr-row kind-${p.kind}`);
      row.dataset.page = String(p.page);
      row.dataset.id = p.id;
      row.tabIndex = 0;
      row.title = `${p.id} · p.${p.pages.join("~")} — 누르면 PDF ${p.page}쪽`;
      const meta = el("div", "tr-meta");
      meta.append(el("span", "tr-id", p.id));
      if (p.kind !== "text") meta.append(el("span", "tr-kind", KIND_LABEL[p.kind] || p.kind));
      if (p.pages.length > 1) meta.append(el("span", "tr-kind", `p.${p.pages[0]}~${p.pages[p.pages.length - 1]}`));
      const orig = el("button", "tr-orig", st.openSrc.has(p.id) ? "원문 접기" : "원문");        // 휴대폰·번역만 볼 때만 보인다(app.css)
      orig.type = "button";
      orig.setAttribute("aria-expanded", String(st.openSrc.has(p.id)));
      orig.setAttribute("aria-label", `${p.id} ${orig.textContent}`);
      meta.append(orig);
      if (st.openSrc.has(p.id)) row.classList.add("show-src");
      const src = el("div", "tr-src", p.src);
      src.lang = "en";
      let ko;
      if (ORIGINAL_ONLY.has(p.kind)) ko = el("div", "tr-ko muted", `${KIND_LABEL[p.kind]} — 번역하지 않음(원문 그대로)`);
      else ko = el("div", "tr-ko", p.ko ?? "");
      ko.lang = "ko";
      row.append(meta, src, ko);
      frag.append(row);
    });
    $("trDoc").replaceChildren(frag);
    applyMode();
    trPos.ready();                                            // 그린 뒤 읽던 문단으로(번역 탭이 숨어 있으면 처음 보일 때)
  }

  async function loadRun(runId) {
    st.runId = runId;
    renderRunSelect();
    $("trDoc").replaceChildren(el("p", "muted", "번역을 불러오는 중…"));
    try {
      const d = await getJSON(`/api/translations/${encodeURIComponent(runId)}`);
      if (d.run?.citekey !== citekey || d.citekey !== citekey) throw new Error(`run의 citekey(${d.citekey})가 이 논문과 다릅니다`);
      renderDoc(d);
    } catch (e) {
      const box = el("div", "no-note");
      box.append(el("div", "error-box", `번역을 불러오지 못했습니다: ${e.message}`));
      $("trDoc").replaceChildren(box);
    }
  }

  // ── 생성·진행·취소·이어 하기 ──
  function myJob(jobs) {
    return jobs.find((j) => j.citekey === citekey && (j.op === "translate" || j.op === "resume")
      && (j.status === "queued" || j.status === "running")) || null;
  }

  function latestRun() {
    return (st.detail.translations || [])[0] || null;
  }

  // 진행 칸은 보기(작업·상태)가 바뀔 때만 새로 만들고, 폴링 때는 글자·막대만 고친다(버튼 요소가 바뀌어 클릭이 빠지지 않게)
  function statusView(box, key, build) {
    if (box.dataset.view !== key) {
      box.replaceChildren();
      box.className = "tr-status";
      build();
      box.dataset.view = key;
    }
    box.hidden = false;
  }

  function jobText(j) {
    if (j.status === "queued") return `대기 중 · ${fmtTime(j.created)} 접수${j.op === "resume" ? " · 이어 하기" : ""}`;
    const c = j.chunks || {};
    const stage = j.stage && j.stage.startsWith("chunk-")
      ? `덩어리 ${Number(j.stage.slice(6))}/${c.chunks_total ?? "?"} 번역·점검${j.attempt > 1 ? ` (${j.attempt}회차)` : ""}`
      : j.stage === "glossary" ? `용어집 사전 단계${j.attempt > 1 ? ` (${j.attempt}회차)` : ""}`
      : j.stage === "segment" ? "문단 재구성" : j.stage === "extract" ? "전처리" : j.stage === "finalize" ? "저장" : "시작 중";
    return `${j.op === "resume" ? "이어 하기 · " : ""}${stage} · 끝난 덩어리 ${c.chunks_done ?? 0}/${c.chunks_total ?? "?"} · 호출 ${c.calls ?? 0}회`
      + `${c.in_flight ? `(응답 기다리는 중 ${c.in_flight})` : ""}${c.cost_usd ? ` · 확인된 비용 $${c.cost_usd}` : ""}`
      + `${c.cost_unknown ? ` · 비용 미확인 ${c.cost_unknown}회` : ""} · ${elapsed(j.started)} 경과${j.cancel_requested ? " · 취소 중" : ""}`;
  }

  function renderStatus(jobsData) {
    const box = $("trStatus");
    const j = st.job;
    if (jobsData) st.hold = Boolean(jobsData.hold);
    syncGen();
    if (j) {
      statusView(box, `job:${j.id}:${j.status}:${j.cancel_requested ? 1 : 0}`, () => {
        box.classList.add("run");
        const line = el("div", "tr-status-line");
        line.append(badge(j.status === "running" ? "실행 중" : "대기", j.status === "running" ? "run" : "muted"),
          el("span", "tr-status-text"), el("code", "small tr-status-run"));
        if (!j.cancel_requested) {
          const b = el("button", "btn small ghost", "취소");
          b.type = "button";
          b.title = j.status === "running" ? "실행 중인 paper_run과 하위 프로세스를 모두 끝낸다(run은 interrupted로 남고 이어 할 수 있다)" : "대기 작업 취소";
          b.addEventListener("click", async () => {
            b.disabled = true;
            try { await postJSON(`/api/jobs/${encodeURIComponent(j.id)}/cancel`); } catch (e) { box.append(el("div", "form-msg bad", e.message)); }
            poll();
          });
          line.append(b);
        }
        const bar = el("div", "tr-bar");
        bar.append(el("span"));
        box.append(line, bar);
      });
      const c = j.chunks || {};
      box.querySelector(".tr-status-text").textContent = jobText(j);
      box.querySelector(".tr-status-run").textContent = j.run_id || "";
      box.querySelector(".tr-bar span").style.width = `${c.chunks_total ? Math.round((100 * (c.chunks_done || 0)) / c.chunks_total) : 0}%`;
      return;
    }
    if (jobsData && jobsData.hold) {
      statusView(box, `hold:${jobsData.hold.since}`, () => box.append(el("div", "error-box", `다음 작업 보류: ${jobsData.hold.reason}`)));
      return;
    }
    const last = latestRun();
    if (last && (last.status === "interrupted" || last.status === "failed")) {
      statusView(box, `run:${last.run_id}:${last.status}`, () => {
        box.classList.add("warn");
        const line = el("div", "tr-status-line");
        const p = last.progress || {};
        line.append(badge(RUN_LABEL[last.status] || last.status, last.status === "failed" ? "bad" : "warn"),
          el("span", null, `최근 번역 run: 끝난 덩어리 ${p.chunks_done ?? 0}/${p.chunks_total ?? "?"} · 호출 ${p.calls ?? 0}회 · ${last.failure_code || ""}`),
          el("code", "small", last.run_id));
        if (last.source === st.detail.translate_source) {
          const b = el("button", "btn small", "이어 하기");
          b.type = "button";
          b.title = "끝난 덩어리는 다시 부르지 않고 남은 덩어리만 번역한다(paper_run resume)";
          b.addEventListener("click", async () => {
            b.disabled = true;
            try { await postJSON(`/api/runs/${encodeURIComponent(last.run_id)}/resume`); poll(); } catch (e) { box.append(el("div", "form-msg bad", e.message)); b.disabled = false; }
          });
          line.append(b);
        }
        box.append(line);
        if (last.failure_detail) box.append(el("div", "small muted", String(last.failure_detail).slice(0, 300)));
      });
      return;
    }
    box.hidden = true;
    box.dataset.view = "";
  }

  async function refreshDetail() {
    try {
      st.detail = await getJSON(`/api/papers/${encodeURIComponent(citekey)}`);
      return true;
    } catch { return false; }                                 // 다음 확인 때 다시
  }

  async function poll() {
    clearTimeout(st.timer);
    let data = null;
    try {
      data = await getJSON("/api/jobs");
      const was = st.job;
      st.job = myJob(data.jobs || []);
      if (was && !st.job) {                                     // 방금 끝났다: 목록을 다시 읽어 새 run을 연다
        if (!(await refreshDetail())) st.job = was;               // 결과를 못 읽었으면 단추를 막은 채 다시
        const done = (data.jobs || []).find((j) => j.id === was.id);
        const fresh = !st.job && done && done.status === "passed" && done.note_run_id;
        if (fresh && passedRuns().some((r) => r.run_id === done.note_run_id)) await loadRun(done.note_run_id);
        else if (!st.job && !st.runId && st.detail.default_translation) await loadRun(st.detail.default_translation);
      } else if (st.job && st.job.status === "running") {
        await refreshDetail();
      }
    } catch { /* 서버가 잠깐 안 되면 다음에 */ }
    renderStatus(data);
    if (st.job) st.timer = setTimeout(poll, POLL_MS);
  }

  async function generate() {
    const focused = document.activeElement === $("trGenBody");     // 막는 순간 초점이 빠지므로 먼저 본다
    st.posting = true;
    syncGen();
    if ($("trEmptyError")) $("trEmptyError").hidden = true;
    try {
      st.job = await postJSON("/api/jobs", { citekey, op: "translate" });   // 바로 뒤 조회가 실패해도 폴링은 이어진다
      selectTab($("tabTranslate"));
      await poll();
    } catch (e) {
      await poll();                                           // 다른 탭·기기에서 이미 시작했으면 그 작업을 보여 준다
      if (!st.job) {
        const box = $("trStatus");
        if (box.hidden) box.replaceChildren();                // 숨긴 옛 내용은 버리고, 보이는 "이어 하기"는 남긴다
        box.querySelector(":scope > .form-msg")?.remove();
        box.append(el("div", "form-msg bad", e.message));
        box.hidden = false;
        const err = $("trEmptyError");                        // 휴대폰 상태 줄은 한 줄로 잘리므로 본문에도
        if (err) { err.textContent = e.message; err.hidden = false; }
      }
    }
    st.posting = false;
    syncGen();
    if (focused) (st.job ? $("trEmptyTitle") : $("trGenBody"))?.focus({ preventScroll: true });
  }
  $("trGen").addEventListener("click", generate);

  // ── 시작 ──
  const first = st.detail.default_translation;
  if (first) loadRun(first);
  else renderEmpty();
  $("trGen").hidden = !st.detail.pdf_available;
  poll();
}
