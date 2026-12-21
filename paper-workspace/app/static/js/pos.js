// 읽던 위치 기억(해설·번역). 휴대폰 브라우저는 백그라운드 탭을 비우므로, 논문마다 "어느 절/문단의 몇 %"를 이 브라우저(localStorage
// pw.pos.<citekey>)에만 적어 두고 다시 열 때 그 자리로 돌아온다. 서버에는 아무것도 보내지 않는다. 글자 크기가 바뀌어도 맞도록 픽셀이 아니라
// 그 절·문단 높이의 비율로 적는다. 저장소가 막혔거나 저장된 값이 깨졌거나 그 절·문단이 이제 없으면 조용히 맨 위에서 시작한다.
const PREFIX = "pw.pos.";

function load(citekey) {
  try {
    const o = JSON.parse(localStorage.getItem(PREFIX + citekey));
    return o && typeof o === "object" && !Array.isArray(o) ? o : {};
  } catch { return {}; }
}

// 스크롤 칸의 맨 위 선이 걸친 요소(sel, 문서 순서)와 그 안의 비율(0~1). 맨 위가 첫 요소보다 앞이면 null
export function anchorAt(scroller, sel) {
  const top = scroller.getBoundingClientRect().top;
  let hit = null;
  for (const el of scroller.querySelectorAll(sel)) {
    if (!el.getClientRects().length) continue;                           // display:none(번역만 볼 때 머리말·꼬리말 문단)은 위치가 없다
    const r = el.getBoundingClientRect();
    if (r.top > top + 1) break;
    hit = { el, r };
  }
  if (!hit) return null;
  const h = hit.r.height || 1;
  return { el: hit.el, ratio: Math.round(Math.min(1, Math.max(0, (top - hit.r.top) / h)) * 1000) / 1000 };
}

// kind: "note"|"tr". idOf(el): 요소의 고정 이름(절 id·문단 id). 돌려주는 ready()는 내용을 다 그린 뒤 부른다(칸이 숨어 있으면 보일 때 복원).
export function trackPos({ citekey, kind, scroller, sel, idOf }) {
  let ready = false, restored = false, timer = 0;
  const visible = () => scroller.clientHeight > 0;                       // 숨은 탭은 배치가 없어 위치를 잴 수 없다

  function save() {
    if (!ready || !restored || !visible()) return;
    const a = anchorAt(scroller, sel);                                   // 첫 요소 앞(맨 위)이면 기억을 지운다
    try {
      const all = load(citekey);
      if (a) all[kind] = { id: idOf(a.el), r: a.ratio }; else delete all[kind];
      localStorage.setItem(PREFIX + citekey, JSON.stringify(all));
    } catch { /* 저장소를 못 쓰면 기억하지 않는다 */ }
  }

  function restore() {
    if (!ready || restored || !visible()) return;
    restored = true;
    const p = load(citekey)[kind];
    if (!p || typeof p.id !== "string" || !Number.isFinite(p.r)) return;
    const el = [...scroller.querySelectorAll(sel)].find((e) => idOf(e) === p.id);
    if (!el || !el.getClientRects().length) return;                      // 없어졌거나 지금 안 보이는 문단
    const r = el.getBoundingClientRect();
    scroller.scrollTop += r.top - scroller.getBoundingClientRect().top + Math.min(1, Math.max(0, p.r)) * r.height;
  }

  scroller.addEventListener("scroll", () => { clearTimeout(timer); timer = setTimeout(save, 250); }, { passive: true });
  const flush = () => { clearTimeout(timer); save(); };
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flush(); });
  addEventListener("pagehide", flush);
  new ResizeObserver(restore).observe(scroller);                         // 숨어 있던 칸이 보이면 그때 복원한다
  return { ready() { ready = true; restore(); } };
}
