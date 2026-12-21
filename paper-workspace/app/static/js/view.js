// 좁은 화면·읽기 편의. DOM은 이미 있는 요소의 속성만 바꾼다(새 HTML을 만들지 않는다).
//  - initPaneSwitch: 900px 이하에서 PDF와 노트 중 하나만 보이고 'PDF | 노트'로 바꾼다. 칩·번역 문단·마인드맵 사실 잎이 PDF 쪽으로
//    보낼 때(jump) PDF로 바꾸고, "← 노트로"를 누르면 노트로 돌아와 누른 요소로 초점·위치를 되돌린다. 넓은 화면은 아무것도 하지 않는다.
//  - initFontSize·initLineHeight: 본문 글자 크기(작게·보통·크게)·줄 간격(좁게·보통·넓게)을 html[data-fs]·[data-lh]에 두고 이 브라우저(localStorage)에 기억한다. 저장소가 막혀도 동작한다.
//  - pinchZoom: PDF 칸 안의 두 손가락 확대·축소(페이지 전체 확대 대신 PDF 배율만 바꾼다).

export const NARROW_QUERY = "(max-width: 900px)";          // app.css 좁은 화면 경계와 같다
export const PHONE_QUERY = "(max-width: 760px), (max-width: 900px) and (max-height: 500px)";   // app.css 휴대폰 막대 경계(js/more.js)와 같다
const FS_KEY = "pw.fontSize";
const FS_VALUES = ["s", "m", "l"];
const LH_KEY = "pw.lineHeight";
const LH_VALUES = ["t", "n", "w"];

export function initPaneSwitch({ split, switcher, back, notePane, mq = matchMedia(NARROW_QUERY) }) {
  let lastTarget = null;                                    // 노트 칸에서 마지막으로 누른 요소(Safari는 누른 단추에 초점을 주지 않는다)
  let returnTo = null;                                      // { el, id }: 마인드맵처럼 다시 그려 요소가 바뀌면 data-id로 다시 찾는다
  const remember = (e) => { lastTarget = e.target; };
  notePane.addEventListener("pointerdown", remember, true); // 마인드맵은 click이 아니라 pointerup에서 쪽을 옮긴다
  notePane.addEventListener("click", remember, true);
  notePane.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") remember(e); }, true);

  function show(view) {
    split.dataset.view = view;
    switcher.querySelectorAll("button[data-view]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === view)));
    if (view === "note") back.hidden = true;
  }

  switcher.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-view]");
    if (b) show(b.dataset.view);
  });
  back.addEventListener("click", () => {
    show("note");
    let t = returnTo?.el;
    if (t && !t.isConnected && returnTo.id) t = notePane.querySelector(`[data-id="${CSS.escape(returnTo.id)}"]`);
    returnTo = null;
    if (t && t.isConnected) {
      t.scrollIntoView({ block: "nearest" });
      t.focus({ preventScroll: true });
    }
  });

  return {
    show,
    // PDF 쪽으로 가기 직전에 부른다. 좁은 화면에서 노트를 보던 중이면 PDF로 바꾸고 돌아올 곳을 기억한다.
    // focus: false는 사용자가 누르지 않은 이동(주소의 #page=N으로 열 때)이라 초점을 옮기지 않는다.
    jump({ focus = true } = {}) {
      if (!mq.matches || split.dataset.view === "pdf") return;
      const t = lastTarget instanceof Element && lastTarget.isConnected && notePane.contains(lastTarget) ? lastTarget : null;
      const el = t ? t.closest("button, a, [tabindex]") || t : null;
      returnTo = el ? { el, id: el.getAttribute("data-id") } : null;
      lastTarget = null;
      show("pdf");
      back.hidden = false;
      if (focus) back.focus({ preventScroll: true });       // 숨은 칸에 초점이 남지 않게
    },
  };
}

// 단계 고르기 공통: html[data-<attr>]에 값을 두고 이 브라우저(localStorage)에 기억한다. groups의 모든 묶음(위 막대·⋯ 상자·읽기 설정 시트)이
// 같은 값을 보이고 누르면 함께 바뀐다. 저장소가 막혀도, 저장된 값이 엉뚱해도(알 수 없는 값) 기본값으로 동작한다.
function initChoice(groups, { key, attr, values, def, root }) {
  const apply = (v) => {
    root.dataset[attr] = v;
    groups.forEach((g) => g.querySelectorAll(`button[data-${attr}]`).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset[attr] === v))));
  };
  let v = def;
  try {
    const saved = localStorage.getItem(key);
    if (values.includes(saved)) v = saved;
  } catch { /* 저장소를 못 쓰면 기본값 */ }
  apply(v);
  groups.forEach((g) => g.addEventListener("click", (e) => {
    const b = e.target.closest(`button[data-${attr}]`);
    if (!b || !values.includes(b.dataset[attr])) return;
    apply(b.dataset[attr]);
    try { localStorage.setItem(key, b.dataset[attr]); } catch { /* 이번 화면에만 적용 */ }
  }));
}

// also: 같은 값을 보이는 다른 단추 묶음(휴대폰의 읽기 설정 시트)
export function initFontSize(group, root = document.documentElement, also = []) {
  initChoice([group, ...also], { key: FS_KEY, attr: "fs", values: FS_VALUES, def: "m", root });
}

// 본문 줄 간격(좁게 t·보통 n·넓게 w). app.css는 html[data-lh]로 --read-lh를 바꾼다. 기본(보통)은 지금과 같은 1.75
export function initLineHeight(groups, root = document.documentElement) {
  initChoice(groups, { key: LH_KEY, attr: "lh", values: LH_VALUES, def: "n", root });
}

// 휴대폰(폭 760px 이하)의 입력창: 한 줄(css min-height)로 시작해 입력에 따라 늘고 넉 줄(css max-height)을 넘으면 안에서 스크롤한다.
// 돌려주는 fit()은 입력·값을 비운 뒤에 부른다. 넓은 화면에서는 인라인 높이를 비워 rows·css 높이 그대로 둔다
export function autoGrow(q, mq = matchMedia("(max-width: 760px)")) {
  const fit = () => {
    q.style.height = "";
    if (!mq.matches || !q.value) return;                      // 비었으면 css의 한 줄 높이(자리 표시 글이 여러 줄로 접혀도 늘리지 않는다)
    q.style.height = "0px";                                   // 비워 둔 높이에서 내용 높이를 잰다(min-height가 한 줄을 지킨다)
    q.style.height = `${q.scrollHeight + 2}px`;
  };
  mq.addEventListener("change", fit);
  return fit;
}

// viewer: PDF.js PDFViewer(currentScale을 읽고 쓰는 객체)를 돌려주는 함수. 아직 PDF가 준비되지 않았으면 null을 돌려준다
export function pinchZoom(el, viewer, { min = 0.25, max = 5 } = {}) {
  let start = null;
  let frame = 0;
  let next = null;
  const dist = (t) => Math.hypot(t[0].clientX - t[1].clientX, t[0].clientY - t[1].clientY);
  el.addEventListener("touchstart", (e) => {
    if (e.touches.length === 2 && viewer()) start = { d: dist(e.touches) || 1, scale: viewer().currentScale };
  }, { passive: true });
  el.addEventListener("touchmove", (e) => {
    if (!start || e.touches.length !== 2) return;
    if (e.cancelable) e.preventDefault();                   // 브라우저의 페이지 전체 확대를 막는다(이미 스크롤 중이면 막을 수 없다)
    next = Math.min(max, Math.max(min, start.scale * dist(e.touches) / start.d));
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; viewer().currentScale = next; });
  }, { passive: false });
  const end = (e) => { if (e.touches.length < 2) start = null; };
  el.addEventListener("touchend", end);
  el.addEventListener("touchcancel", end);
  el.addEventListener("gesturestart", (e) => e.preventDefault());   // iOS Safari의 페이지 확대 제스처
}
