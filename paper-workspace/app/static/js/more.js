// 휴대폰 막대의 ⋯ 더보기. 휴대폰 폭에서는 data-more 요소(위 막대의 글자 크기·run·내보내기·LAN 표시·로그아웃, 지금 탭의 막대)를
// 감춰 두고(app.css), ⋯나 [data-more-open] 단추를 누르면 #moreBox로 옮겨 본문 위에 겹쳐 보인다. 닫으면 자리 표시(주석 노드)가 있던 곳으로 되돌린다.
// DOM은 있는 요소를 옮기고 속성만 바꾼다(새 HTML을 만들지 않는다). 넓은 화면은 아무것도 하지 않는다.
const PHONE = matchMedia("(max-width: 760px), (max-width: 900px) and (max-height: 500px)");   // app.css 휴대폰 막대 경계와 같다

function init() {
  const bar = document.querySelector(".topbar"), btn = document.getElementById("moreBtn"), box = document.getElementById("moreBox");
  if (!bar || !btn || !box) return;
  let moved = [], opener = btn;
  const openers = document.querySelectorAll("[data-more-open]");

  function items() {
    const note = document.getElementById("split")?.dataset.view === "note";                   // PDF를 보는 중이면 탭의 막대는 넣지 않는다
    const panel = note ? document.querySelector(".tab-panel:not([hidden], .covered)") : null;   // 튜터가 덮은 해설의 목차도 넣지 않는다
    return [...(panel ? panel.querySelectorAll("[data-more]") : []), ...bar.querySelectorAll(":scope > [data-more]")];
  }

  function setExpanded(on) {
    box.hidden = !on;
    openers.forEach((b) => { if (b.hasAttribute("aria-expanded")) b.setAttribute("aria-expanded", String(on)); });
  }

  function open(by) {
    opener = by;
    moved = items().map((e) => {
      const mark = document.createComment("data-more");
      e.replaceWith(mark);
      box.append(e);
      return [e, mark];
    });
    setExpanded(true);
    box.scrollTop = 0;
    if (by !== btn) box.focus({ preventScroll: true });       // 상자는 ⋯ 바로 뒤에 있다. 다른 단추로 열면 초점을 옮긴다
  }

  function close(focus = false) {
    if (box.hidden) return;
    const inside = box.contains(document.activeElement);
    moved.forEach(([e, mark]) => mark.replaceWith(e));
    moved = [];
    setExpanded(false);
    if (focus || inside) opener.focus({ preventScroll: true });
  }

  openers.forEach((b) => b.addEventListener("click", (e) => {
    if (!PHONE.matches) return;
    if (!box.hidden) {
      if (b.hasAttribute("aria-expanded")) close(true);
      return;
    }
    if (b.dataset.more !== undefined) e.stopImmediatePropagation();   // 상자로 옮겨지는 단추(Canvas 내보내기)는 먼저 펼쳐 선택 칸을 보이고, 상자 안에서 눌러야 실행된다
    open(b);
  }, true));
  const outside = (e) => { if (!box.hidden && !e.target.closest?.("#moreBox, [data-more-open]")) close(); };
  document.addEventListener("pointerdown", outside);
  document.addEventListener("focusin", outside);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !box.hidden) close(true); });
  // 보기를 고르거나 목차로 가면 닫아 본문을 보인다(해설 목차·번역 보기 방식·연관 논문 보기)
  box.addEventListener("click", (e) => { if (e.target.closest("[data-mode], [data-view]")) close(true); });
  box.addEventListener("change", (e) => { if (e.target.id === "tocSelect") close(true); });
  PHONE.addEventListener("change", () => close());            // 화면을 돌려 넓어지면 제자리로
}

init();
