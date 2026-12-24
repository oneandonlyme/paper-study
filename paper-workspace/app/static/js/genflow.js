// "생성" 단추 흐름(번역·해설 탭 공용): 결과가 없을 때의 본문 안내와 단추, 작업 상태 줄(진행·취소), 폴링, 요청.
// 작업 실행기(POST /api/jobs)를 그대로 쓴다. 서버 JSON의 글은 textContent로만 넣는다.
import { getJSON, postJSON } from "./common.js";

const $ = (id) => document.getElementById(id);
const POLL_MS = 2000;

export function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

export function badge(text, cls = "") {
  return el("span", `badge ${cls}`.trim(), text);
}

// st: { detail, job, timer, posting, hold }  (detail은 여기서 새로 읽는다)
// noun: 받침으로 끝나는 이름("번역"·"해설")  ·  p: 요소 ID 앞머리  ·  box: 상태 줄  ·  host: 빈 화면을 둘 곳
// onJob(작업 또는 null): 상태 줄을 그릴 때마다 부른다(이 작업 줄을 함께 쓰는 단추가 막힘·진행 글을 맞춘다)
// redo: 결과가 이미 있을 때 top 단추 — has(detail)면 "다시 생성"이고 ask(단추)가 true일 때만 요청한다. only면 top은 그때만 보인다
export function genFlow({
  st, citekey, noun, p, box, host, cost, noPdf, hasPdf, isMine, body, top = null, redo = null, resume = null, last,
  jobText, percent = null, cancelTitle, onPost = null, onEnd, onJob = null,
}) {
  // 번역·해설이 없을 때의 본문: 안내와 생성 단추. 상태에 따른 글·단추는 sync가 맞춘다
  function renderEmpty() {
    const wrap = el("div", "no-note tr-empty");
    const title = el("h2"), lead = el("p"), btn = el("button", "btn primary", `${noun} 생성`), err = el("p", "form-msg bad");
    title.id = `${p}EmptyTitle`;
    title.tabIndex = -1;
    lead.id = `${p}EmptyText`;
    btn.id = `${p}GenBody`;
    btn.type = "button";
    btn.addEventListener("click", generate);
    err.id = `${p}EmptyError`;
    err.hidden = true;
    err.setAttribute("role", "alert");
    wrap.append(title, lead, el("p", "muted small", cost));
    if (resume) {
      const hint = el("p", "small warn-text");
      hint.id = `${p}EmptyResume`;
      hint.append(...resume.nodes);
      wrap.append(hint);
    }
    wrap.append(btn, err);
    host.replaceChildren(wrap);
    sync();
    btn.disabled = true;                                      // 첫 작업 확인(poll) 전에는 못 누른다
  }

  // 위(⋯ 안) 단추와 본문 단추는 같은 조건으로 막는다
  function sync() {
    const j = st.job, pdf = hasPdf(st.detail);
    const off = Boolean(j) || st.posting || !pdf;
    const btn = $(`${p}GenBody`);
    if (top) {
      if (redo) {
        const again = redo.has(st.detail);
        top.textContent = `${noun} ${again ? "다시 " : ""}생성`;
        top.classList.toggle("ghost", again);
        if (redo.only) top.hidden = !(again && pdf);
      }
      top.disabled = off;
      top.closest(".note-toolbar").classList.toggle("no-tr", Boolean(btn));   // 휴대폰 ⋯에서는 뺀다(app.css)
    }
    if (!btn) return;                                         // 결과를 보고 있다
    btn.disabled = off;
    btn.hidden = Boolean(j);
    $(`${p}EmptyTitle`).textContent = !j ? `${noun}이 아직 없습니다` : j.status === "queued" ? `${noun}이 대기 중입니다` : `${noun}을 만드는 중입니다`;
    $(`${p}EmptyText`).textContent = j ? `끝나면 여기에 ${noun}이 나옵니다. 진행은 위 상태 줄에 보입니다. 다른 화면을 봐도 됩니다.`
      : pdf ? `"${noun} 생성"을 누르면 만듭니다. 생성 중에도 다른 화면을 봐도 됩니다.` : noPdf;
    if (resume) $(`${p}EmptyResume`).hidden = Boolean(j) || st.hold || !resume.show();
  }

  // 진행 칸은 보기(작업·상태)가 바뀔 때만 새로 만들고, 폴링 때는 글자·막대만 고친다(버튼 요소가 바뀌어 클릭이 빠지지 않게)
  function view(key, build) {
    if (box.dataset.view !== key) {
      box.replaceChildren();
      box.className = "tr-status";
      build();
      box.dataset.view = key;
    }
    box.hidden = false;
  }

  function renderStatus(jobsData) {
    const j = st.job;
    if (jobsData) st.hold = Boolean(jobsData.hold);
    sync();
    onJob?.(j);                                               // 같은 작업 줄을 쓰는 다른 단추(해설 탭 "핵심 표시 만들기")
    if (j) {
      view(`job:${j.id}:${j.status}:${j.cancel_requested ? 1 : 0}`, () => {
        box.classList.add("run");
        const line = el("div", "tr-status-line");
        line.append(badge(j.status === "running" ? "실행 중" : "대기", j.status === "running" ? "run" : "muted"),
          el("span", "tr-status-text"), el("code", "small tr-status-run"));
        if (!j.cancel_requested) {
          const b = el("button", "btn small ghost", "취소");
          b.type = "button";
          b.title = j.status === "running" ? cancelTitle : "대기 작업 취소";
          b.addEventListener("click", async () => {
            b.disabled = true;
            try { await postJSON(`/api/jobs/${encodeURIComponent(j.id)}/cancel`); } catch (e) { box.append(el("div", "form-msg bad", e.message)); }
            poll();
          });
          line.append(b);
        }
        box.append(line);
        if (percent) {
          const bar = el("div", "tr-bar");
          bar.append(el("span"));
          box.append(bar);
        }
      });
      box.querySelector(".tr-status-text").textContent = jobText(j);
      box.querySelector(".tr-status-run").textContent = j.run_id || "";
      if (percent) box.querySelector(".tr-bar span").style.width = `${percent(j)}%`;
      return;
    }
    if (jobsData && jobsData.hold) {
      view(`hold:${jobsData.hold.since}`, () => box.append(el("div", "error-box", `다음 작업 보류: ${jobsData.hold.reason}`)));
      return;
    }
    const drew = last(view, poll);
    if (st.lost && !$(`${p}GenBody`)) {                        // run 없이 끝난 실패: 결과를 보는 중이면 상태 줄에 사유(이어 하기는 남긴다)
      if (!drew) view("lost", () => {});
      box.querySelector(":scope > .form-msg")?.remove();
      box.append(el("div", "form-msg bad", `${noun} 생성 실패: ${st.lost}`));
      return;
    }
    if (drew) return;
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
      st.job = (data.jobs || []).find((j) => j.citekey === citekey && isMine(j)
        && (j.status === "queued" || j.status === "running")) || null;
      if (was && !st.job) {                                     // 방금 끝났다: 목록을 다시 읽어 새 결과를 연다
        if (!(await refreshDetail())) st.job = was;             // 결과를 못 읽었으면 단추를 막은 채 다시
        else {
          const done = (data.jobs || []).find((j) => j.id === was.id);
          st.lost = done?.status === "failed" && !done.run_id && done.op !== "keypoints" ? done.message : null;
          await onEnd(done);
        }
      } else if (st.job && st.job.status === "running") {
        await refreshDetail();
      }
    } catch { /* 서버가 잠깐 안 되면 다음에 */ }
    renderStatus(data);
    if (st.job) st.timer = setTimeout(poll, POLL_MS);
  }

  async function generate() {
    const focused = document.activeElement === $(`${p}GenBody`);   // 막는 순간 초점이 빠지므로 먼저 본다
    st.posting = true;
    st.lost = null;
    sync();
    if ($(`${p}EmptyError`)) $(`${p}EmptyError`).hidden = true;
    try {
      st.job = await postJSON("/api/jobs", body);             // 바로 뒤 조회가 실패해도 폴링은 이어진다
      onPost?.();
      await poll();
    } catch (e) {
      await poll();                                           // 다른 탭·기기에서 이미 시작했으면 그 작업을 보여 준다
      if (!st.job) {
        if (box.hidden) box.replaceChildren();                // 숨긴 옛 내용은 버리고, 보이는 "이어 하기"는 남긴다
        box.querySelector(":scope > .form-msg")?.remove();
        box.append(el("div", "form-msg bad", e.message));
        box.hidden = false;
        const err = $(`${p}EmptyError`);                      // 휴대폰 상태 줄은 한 줄로 잘리므로 본문에도
        if (err) { err.textContent = e.message; err.hidden = false; }
      }
    }
    st.posting = false;
    sync();
    onJob?.(st.job);                                          // 같은 줄을 쓰는 단추도 보내는 동안 막았던 것을 푼다
    if (focused) (st.job ? $(`${p}EmptyTitle`) : $(`${p}GenBody`))?.focus({ preventScroll: true });
  }

  top?.addEventListener("click", async () => {
    if (redo?.has(st.detail) && !(await redo.ask(top))) return;
    if (top.disabled) return;                                 // 확인하는 사이에 다른 작업이 잡혔으면 부르지 않는다
    await generate();
    if (!box.hidden && (document.activeElement === document.body || document.activeElement === top)) {   // 단추가 막혀 초점이 빠졌다
      box.tabIndex = -1;
      box.focus({ preventScroll: true });
    }
  });
  sync();
  // track(작업): 다른 단추가 이 줄로 보낸 작업(POST 응답)을 따라간다(바로 뒤 조회가 실패해도 폴링이 이어진다)
  return { renderEmpty, poll, busy: () => Boolean(st.job) || st.posting, track: (job) => { st.job = job; return poll(); } };
}
