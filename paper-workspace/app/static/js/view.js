// 좁은 화면·읽기 편의. DOM은 이미 있는 요소의 속성만 바꾼다(새 HTML을 만들지 않는다).
//  - initPaneSwitch: 900px 이하에서 PDF와 노트 중 하나만 보이고 'PDF | 노트'로 바꾼다. 칩·번역 문단·마인드맵 사실 잎이 PDF 쪽으로
//    보낼 때(jump) PDF로 바꾸고, "← 노트로"를 누르면 노트로 돌아와 누른 요소로 초점·위치를 되돌린다. 넓은 화면은 아무것도 하지 않는다.
//  - initFontSize: 본문 글자 크기(작게·보통·크게)를 html[data-fs]에 두고 이 브라우저(localStorage)에 기억한다. 저장소가 막혀도 동작한다.
//  - pinchZoom: PDF 칸 안의 두 손가락 확대·축소(페이지 전체 확대 대신 PDF 배율만 바꾼다).

export const NARROW_QUERY = "(max-width: 900px)";          // app.css 좁은 화면 경계와 같다
const FS_KEY = "pw.fontSize";
const FS_VALUES = ["s", "m", "l"];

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

export function initFontSize(group, root = document.documentElement) {
  const apply = (v) => {
    root.dataset.fs = v;
    group.querySelectorAll("button[data-fs]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.fs === v)));
  };
  let v = "m";
  try {
    const saved = localStorage.getItem(FS_KEY);
    if (FS_VALUES.includes(saved)) v = saved;
  } catch { /* 저장소를 못 쓰면 보통 */ }
  apply(v);
  group.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-fs]");
    if (!b || !FS_VALUES.includes(b.dataset.fs)) return;
    apply(b.dataset.fs);
    try { localStorage.setItem(FS_KEY, b.dataset.fs); } catch { /* 이번 화면에만 적용 */ }
  });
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
