// 화면 색 수동 전환(자동 → 밝게 → 어둡게). 모든 화면의 <head>에서 일반 스크립트로 읽어 처음 그리기 전에 html[data-theme]을 정한다(깜빡임 없음).
// 자동은 data-theme를 비워 시스템 설정(prefers-color-scheme)을 따르고, 밝게·어둡게는 app.css의 같은 변수 묶음을 고른다. 고른 값은 이 브라우저(localStorage pw.theme)에만 둔다.
// 단추는 [data-theme-cycle]이 달린 요소 모두(위 막대·⋯ 상자 안·읽기 설정 시트). 이벤트 위임이라 ⋯가 요소를 옮겨도 동작한다. 저장소가 막혀도 이번 화면에는 적용된다.
(() => {
  const KEY = "pw.theme", ORDER = ["auto", "light", "dark"], LABEL = { auto: "자동", light: "밝게", dark: "어둡게" };
  const BAR = { light: "#ffffff", dark: "#1d2025" };                       // app.css --surface
  const root = document.documentElement;
  let cur = "auto";
  try { const v = localStorage.getItem(KEY); if (ORDER.includes(v)) cur = v; } catch { /* 저장소를 못 쓰면 자동 */ }

  function apply(v) {
    cur = v;
    if (v === "auto") root.removeAttribute("data-theme"); else root.setAttribute("data-theme", v);
    document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {   // 상태 막대 색 = 위 막대 색. 자동이면 각 meta의 제 값으로
      m.content = BAR[v === "auto" ? (m.getAttribute("media").includes("dark") ? "dark" : "light") : v];
    });
    document.querySelectorAll("[data-theme-cycle]").forEach((b) => {
      b.textContent = `화면 ${LABEL[v]}`;
      b.title = `화면 색: ${LABEL[v]} (누르면 ${LABEL[ORDER[(ORDER.indexOf(v) + 1) % 3]]})`;
    });
  }
  apply(cur);
  document.addEventListener("touchstart", () => {}, { passive: true });   // iOS Safari는 touch 처리기가 있어야 :active(눌림 표시)를 건다
  document.addEventListener("DOMContentLoaded", () => apply(cur));        // 단추가 생긴 뒤 글자를 채운다
  document.addEventListener("click", (e) => {
    if (!e.target.closest || !e.target.closest("[data-theme-cycle]")) return;
    const next = ORDER[(ORDER.indexOf(cur) + 1) % ORDER.length];
    apply(next);
    try { if (next === "auto") localStorage.removeItem(KEY); else localStorage.setItem(KEY, next); } catch { /* 이번 화면에만 적용 */ }
  });
})();
