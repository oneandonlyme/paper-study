// 연관 논문 탭: OpenAlex 참고문헌·피인용·관련 논문, 탑티어 탐색, KCI 국내 논문, 연구 관련도 정렬,
// 관심 논문 추가. 바깥 조회는 서버가 정한 엔드포인트로만 한다(이 화면은 /api/related/*만 부른다).
// 바깥 응답 글(제목·저자·학술지 등)은 모두 textContent로만 넣는다(HTML로 해석하지 않음). 바깥 링크는 http(s)만, 새 창·rel="noopener noreferrer".
// PDF는 자동으로 내려받지 않는다(공개 원문 링크를 사용자가 누를 때만 브라우저가 연다).
import { getJSON, postJSON } from "./common.js";

const VIEW_LABEL = { references: "참고문헌", cited_by: "피인용", related: "관련 논문", explore: "탑티어 탐색", kci: "KCI 국내 논문" };

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = String(text);
  return e;
}

// http(s) 주소만 링크로 만든다. 그 밖(javascript:, data: 등)은 null → 링크를 만들지 않는다.
export function safeLink(url, text, cls = "") {
  if (typeof url !== "string" || !/^https?:\/\/[^\s/]+/i.test(url) || /[\s\u0000-\u001f]/.test(url)) return null;
  const a = el("a", cls, text);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

export function sortItems(items, mode) {
  const xs = [...items];
  if (mode === "recent") xs.sort((a, b) => (b.year ?? -1) - (a.year ?? -1));
  else if (mode === "cited") xs.sort((a, b) => (b.cited_by ?? -1) - (a.cited_by ?? -1));
  else if (mode === "rq") xs.sort((a, b) => (b.rq_score ?? 0) - (a.rq_score ?? 0) || (b.cited_by ?? -1) - (a.cited_by ?? -1));
  return xs;
}

function authorText(x) {
  const names = (x.authors || []).slice(0, 3).join(", ");
  const more = (x.authors_total || 0) - Math.min(3, (x.authors || []).length);
  return names ? names + (more > 0 ? ` 외 ${more}명` : "") : "";
}

// 항목 하나 → <li>. onRegister(x, button, msg)가 있으면 내 라이브러리에 없는 OpenAlex 항목에 "관심 논문에 추가" 버튼을 둔다.
export function renderItem(x, onRegister) {
  const li = el("li", "rp-item");
  li.append(el("div", "rp-title", x.title));
  const badges = el("div", "rp-badges");
  if (x.tier) {
    const b = el("span", `badge tier ${x.tier.badge === "Q1 저널" ? "tier-j" : "tier-c"}`, `${x.tier.badge} · ${x.tier.name}`);
    b.title = x.tier.by === "name" ? "학회·저널 이름으로 대조" : "OpenAlex source ID로 대조";
    badges.append(b);
  }
  if (x.library) {
    const a = el("a", "badge lib", `내 목록: ${x.library.citekey}`);
    a.href = `/paper/${encodeURIComponent(x.library.citekey)}`;               // 같은 서버의 논문 보기(바깥 주소 아님)
    badges.append(a);
    badges.append(el("span", `badge ${x.library.pdf ? "ok" : "muted"}`, x.library.pdf ? "PDF 있음" : "PDF 없음"));
    if (x.library.explained) badges.append(el("span", "badge ok", "해설 있음"));
  }
  if (x.rq_score > 0) {
    const b = el("span", "badge rq", `관련 ${x.rq_score}`);
    b.title = `관련도 낱말: ${(x.rq_terms || []).join(", ")}`;
    badges.append(b);
  }
  if (x.tier || x.library || x.rq_score > 0) li.append(badges);
  const meta = [authorText(x), x.year, x.venue].filter((v) => v !== null && v !== undefined && v !== "").join(" · ");
  if (meta) li.append(el("div", "rp-meta small muted", meta));
  const links = el("div", "rp-links small");
  const doi = safeLink(x.doi_url, `DOI ${x.doi}`);
  if (doi) links.append(doi);
  const oa = safeLink(x.oa_url, "공개 원문");
  if (oa) { oa.title = "새 창에서 연다(자동으로 내려받지 않음)"; links.append(oa); }
  if (x.cited_by !== null && x.cited_by !== undefined) links.append(el("span", "muted", `피인용 ${x.cited_by}`));
  li.append(links);
  if (onRegister && !x.library && typeof x.id === "string" && /^W\d+$/.test(x.id)) {
    const row = el("div", "rp-reg");
    const btn = el("button", "btn small ghost", "관심 논문에 추가");
    btn.type = "button";
    btn.title = "paper-pipeline 등록부에 넣고(기존 항목은 바꾸지 않음) 공개 PDF가 있으면 robots.txt를 지켜 받는다";
    const msg = el("span", "small muted rp-reg-msg");
    msg.setAttribute("role", "status");
    btn.addEventListener("click", () => onRegister(x, btn, msg));
    row.append(btn, msg);
    li.append(row);
  }
  return li;
}

export function initRelated({ citekey }) {
  const $ = (id) => document.getElementById(id);
  const panel = $("panelRelated"), list = $("rpList"), status = $("rpStatus");
  const st = { view: "references", lookup: null, explore: null, kci: null, config: null, loaded: false, busy: false, confirm: null };
  try { st.view = VIEW_LABEL[localStorage.getItem("pw.rpView")] ? localStorage.getItem("pw.rpView") : "references"; } catch { /* 기본값 */ }
  const setStatus = (parts, cls = "") => {
    status.replaceChildren(...[].concat(parts).filter(Boolean).map((p) => (typeof p === "string" ? el("span", "", p) : p)));
    status.className = `rp-status small ${cls}`.trim();
  };
  const money = (v) => (typeof v === "number" ? `$${v.toFixed(4)}` : "?");

  function budgetText(b) {
    if (!b) return "";
    return `남은 일일 예산 ${money(b.remaining_usd)} · 오늘 요청 ${b.requests_today}/${b.daily_requests}건${b.api_key ? " · 키 사용" : ""}`;
  }

  async function register(x, btn, msg) {
    if (st.confirm !== x.id) {                                         // 두 번 눌러 확인(등록부 쓰기)
      st.confirm = x.id;
      btn.textContent = "정말 추가?";
      setTimeout(() => { if (st.confirm === x.id) { st.confirm = null; btn.textContent = "관심 논문에 추가"; } }, 4000);
      return;
    }
    st.confirm = null;
    btn.disabled = true;
    btn.textContent = "추가하는 중…";
    msg.textContent = "등록부 병합·공개 PDF 확인 중(최대 몇 분)";
    try {
      const r = await postJSON("/api/related/register", { work_id: x.id });
      const pdf = r.pdf || {};
      const pdfText = pdf.status === "downloaded" ? "PDF 확보" : pdf.status === "skipped" ? `PDF 건너뜀(${pdf.reason || ""})`
        : `PDF 미확보(${pdf.reason || "공개 PDF 없음"})`;
      msg.textContent = `등록부에 추가: ${r.citekey} · ${pdfText}`;
      btn.textContent = "추가함";
      x.library = { citekey: r.citekey, pdf: pdf.status === "downloaded", explained: false, in_registry: true };
    } catch (e) {
      msg.textContent = e.message;
      btn.textContent = "관심 논문에 추가";
      btn.disabled = false;
    }
  }

  function currentItems() {
    if (st.view === "explore") return st.explore?.items || [];
    if (st.view === "kci") return st.kci?.items || [];
    return st.lookup?.lists?.[st.view]?.items || [];
  }

  function render() {
    document.querySelectorAll("#rpView button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === st.view)));
    $("rpExplore").hidden = st.view !== "explore";
    $("rpKci").hidden = st.view !== "kci";
    let items = currentItems();
    const all = items.length;
    if ($("rpTierOnly").checked) items = items.filter((x) => x.tier);
    items = sortItems(items, $("rpSort").value);
    list.replaceChildren(...items.map((x) => renderItem(x, st.view === "kci" ? null : register)));
    if (!items.length) {
      const why = st.view === "kci" ? (st.kci ? "결과 없음" : "검색어를 넣고 KCI 검색을 누르세요.")
        : st.view === "explore" ? (st.explore ? "결과 없음" : "학회·저널, 기간, 키워드를 고르고 탐색을 누르세요.")
          : (st.lookup?.lists?.[st.view]?.error || (st.lookup ? "목록이 비어 있음" : ""));
      list.append(el("li", "rp-empty muted", all && $("rpTierOnly").checked ? `탑티어 항목 없음(전체 ${all}개)` : why));
    }
    showStatus(all, items.length);
  }

  function showStatus(all, shown) {
    if (st.view === "kci") {
      if (!st.config?.kci) return setStatus(st.config?.kci_message || "KCI 키 미설정", "warn");
      return setStatus(st.kci ? [`KCI ${all}건${st.kci.cached ? "(캐시)" : ""}`].concat((st.kci.messages || []).map((m) => ` · ${m}`)) : "KCI 국내 논문 검색(제목·키워드·DOI 중 하나만 보냄)");
    }
    if (st.view === "explore") {
      const ex = st.explore;
      if (!ex) return setStatus(`탑티어 탐색: 고른 학회·저널(OpenAlex source ID)·최근 N년·키워드로 검색 · ${budgetText(st.config?.budget)}`, st.config?.budget?.stopped ? "warn" : "");
      const q = ex.query;
      return setStatus(`${q.from_year}~${q.to_year} · ${q.tiers.length}곳 · 전체 ${ex.total ?? "?"}건 중 ${all}건 · 이번 요청 ${ex.sent}건(${ex.sent ? "차감 " + money(ex.cost_usd) : "캐시"}) · ${budgetText(ex.budget)}`);
    }
    const d = st.lookup;
    if (!d) return;
    if (!d.found) return setStatus("OpenAlex에서 이 논문을 찾지 못했습니다.", "warn");
    const L = d.lists?.[st.view] || {};
    const how = { doi: "DOI", arxiv: "arXiv ID", title: "제목 검색" }[d.matched_by] || d.matched_by;
    const work = safeLink(`https://openalex.org/${d.work?.id || ""}`, d.work?.id || "");
    setStatus([`${VIEW_LABEL[st.view]} ${shown}/${all}개${L.total != null && L.total !== all ? `(OpenAlex 기록 ${L.total}개)` : ""} · ${how}로 찾음 `, work,
      ` · 이번 조회 바깥 요청 ${d.sent}건${d.sent ? ` · 차감 ${money(d.cost_usd)}` : "(모두 캐시)"} · ${budgetText(d.budget)}`,
      L.error ? el("span", "bad", ` · ${L.error}`) : null], L.error ? "warn" : "");
  }

  async function loadLookup() {
    st.loaded = true;
    setStatus("OpenAlex에서 찾는 중…(같은 조회는 캐시를 쓴다)", "muted");
    try {
      st.config = await getJSON("/api/related/config");
      buildExploreForm();
    } catch (e) {
      setStatus(`설정을 읽지 못했습니다: ${e.message}`, "bad");
    }
    try {
      st.lookup = await postJSON(`/api/related/paper/${encodeURIComponent(citekey)}`);
      render();
    } catch (e) {
      st.lookup = null;
      list.replaceChildren(el("li", "rp-empty", ""));
      setStatus(/fetch|network/i.test(e.message) ? `조회 실패·오프라인: ${e.message}` : e.message, "bad");
    }
  }

  function buildExploreForm() {
    const fs = $("rpTiers");
    const tiers = st.config?.tiers || [];
    fs.replaceChildren(el("legend", "small muted", "학회·저널"), ...tiers.map((t) => {
      const lab = el("label", "switch small");
      const cb = el("input");
      cb.type = "checkbox";
      cb.value = t.id;
      cb.checked = true;
      lab.append(cb, document.createTextNode(` ${t.name}`));
      lab.title = `${t.badge} · OpenAlex ${t.sources.join(", ")}`;
      return lab;
    }));
    $("rpYears").value = String(st.config?.explore?.years ?? 3);
    if (!$("rpKeywords").value) $("rpKeywords").value = st.config?.explore?.keywords || "";
    if (st.config?.problems?.length || st.config?.error) {
      fs.append(el("span", "small bad", ` 설정 문제: ${[st.config.error, ...(st.config.problems || [])].filter(Boolean).join(" / ")}`));
    }
  }

  $("rpView").addEventListener("click", (e) => {
    const b = e.target.closest("button[data-view]");
    if (!b) return;
    st.view = b.dataset.view;
    try { localStorage.setItem("pw.rpView", st.view); } catch { /* 무시 */ }
    render();
  });
  $("rpTierOnly").addEventListener("change", render);
  $("rpSort").addEventListener("change", render);
  $("rpExplore").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (st.busy) return;
    const tiers = [...document.querySelectorAll("#rpTiers input:checked")].map((x) => x.value);
    if (!tiers.length) return setStatus("학회·저널을 하나 이상 고르세요.", "warn");
    st.busy = true;
    $("rpExGo").disabled = true;
    setStatus("OpenAlex에서 탐색 중…", "muted");
    try {
      st.explore = await postJSON("/api/related/explore", {
        tiers, years: Number($("rpYears").value), keywords: $("rpKeywords").value, sort: $("rpExSort").value,
      });
      render();
    } catch (err) {
      setStatus(/fetch|network/i.test(err.message) ? `조회 실패·오프라인: ${err.message}` : err.message, "bad");
    } finally {
      st.busy = false;
      $("rpExGo").disabled = false;
    }
  });
  $("rpKci").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (st.busy) return;
    st.busy = true;
    $("rpKciGo").disabled = true;
    try {
      st.kci = await postJSON("/api/related/kci", { field: $("rpKciField").value, query: $("rpKciQuery").value });
      if (st.kci.enabled === false && st.config) st.config.kci = false;
      render();
    } catch (err) {
      setStatus(/fetch|network/i.test(err.message) ? `조회 실패·오프라인: ${err.message}` : err.message, "bad");
    } finally {
      st.busy = false;
      $("rpKciGo").disabled = false;
    }
  });

  const onShow = () => { if (!panel.hidden && !st.loaded) loadLookup(); };
  new MutationObserver(onShow).observe(panel, { attributes: true, attributeFilter: ["hidden"] });
  onShow();
}
