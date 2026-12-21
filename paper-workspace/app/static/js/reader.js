// 휴대폰 읽기 도구(해설·번역). 새 HTML을 만들지 않고 paper.html에 있는 요소의 속성·글자만 바꾼다(절 목록 단추는 textContent로만 만든다).
//  - 본문 위에 뜬 "Aa" 단추 → 작은 시트(읽기 설정): 글자 크기·줄 간격(view.js)·번역 보기 방식(translate.js)·화면 색(theme.js). ⋯ 안의 단추와 같은 값을 쓴다.
//  - 해설 위의 얇은 "현재 절 ▾" 줄 → 시트에 절 목록(⋯ 안의 #tocSelect 선택 상자를 그대로 쓴다: 고르면 그 상자의 change 처리기가 그 절로 간다).
// 넓은 화면에서는 이 단추·줄이 CSS로 숨어 있어 아무 일도 일어나지 않는다(app.css 휴대폰 막대와 같은 경계).
import { anchorAt } from "./pos.js";

const $ = (id) => document.getElementById(id);
export const SECTION_SEL = "#note > section[id]";

export function initReader() {
  const sheet = $("sheet"), box = sheet.querySelector(".sheet"), tocSelect = $("tocSelect"), bar = $("secBar"), name = $("secName"), list = $("sheetToc");
  let opener = null;
  const inertOf = (id, on) => { const e = id === "split" ? $("split") : document.querySelector(".topbar"); if (e) e.inert = on; };

  function show(which, by) {
    opener = by;
    $("sheetAa").hidden = which !== "aa";
    list.hidden = which !== "toc";
    $("sheetTitle").textContent = which === "aa" ? "읽기 설정" : "절로 가기";
    if (which === "aa") $("aaModeRow").hidden = $("tabTranslate").getAttribute("aria-selected") !== "true";   // 번역 보기 방식은 번역 탭에서만
    else fillToc();
    sheet.hidden = false;
    list.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" });   // 보이게 된 뒤에 맞춘다
    by.setAttribute("aria-expanded", "true");
    for (const id of ["split", "topbar"]) inertOf(id, true);                       // 뒤 화면으로 Tab이 새지 않게
    box.focus({ preventScroll: true });
  }

  function hide() {
    if (sheet.hidden) return;
    sheet.hidden = true;
    for (const id of ["split", "topbar"]) inertOf(id, false);
    opener?.setAttribute("aria-expanded", "false");
    opener?.focus({ preventScroll: true });
  }

  function fillToc() {
    const cur = anchorAt($("noteScroll"), SECTION_SEL)?.el.id;
    list.replaceChildren(...[...tocSelect.options].filter((o) => o.value).map((o) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "sheet-item";
      b.textContent = o.textContent;
      b.dataset.id = o.value;
      if (o.value === cur) b.setAttribute("aria-current", "true");
      return b;
    }));
  }

  list.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-id]");
    if (!b) return;
    tocSelect.value = b.dataset.id;
    tocSelect.dispatchEvent(new Event("change", { bubbles: true }));     // paper.js의 처리기가 그 절로 가고 선택을 비운다
    hide();
  });
  sheet.addEventListener("click", (e) => { if (e.target.closest("[data-sheet-close]")) hide(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !sheet.hidden) { e.preventDefault(); hide(); } });
  $("aaBtn").addEventListener("click", () => show("aa", $("aaBtn")));
  bar.addEventListener("click", () => show("toc", bar));

  // 지금 절: 맨 위 선이 걸친 절의 이름(없으면 "맨 위")
  let raf = 0;
  function update() {
    raf = 0;
    if (!$("noteScroll").clientHeight) return;                 // 숨은 탭은 위치를 잴 수 없다(보이면 아래 관찰자가 다시 부른다)
    const id = anchorAt($("noteScroll"), SECTION_SEL)?.el.id;
    const opt = id ? [...tocSelect.options].find((o) => o.value === id) : null;
    name.textContent = opt ? opt.textContent : "맨 위";
  }
  $("noteScroll").addEventListener("scroll", () => { raf ||= requestAnimationFrame(update); }, { passive: true });
  new ResizeObserver(() => { raf ||= requestAnimationFrame(update); }).observe($("noteScroll"));

  return {
    // 해설을 새로 그린 뒤(절 목록이 바뀐 뒤) 부른다. 절이 없으면(해설 없음·오류) 줄을 숨긴다
    refresh() {
      bar.hidden = tocSelect.options.length < 2;
      update();
    },
  };
}
