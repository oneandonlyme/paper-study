// 읽은 논문 비교 → 빈틈 → 아이디어 화면. 비교표는 검증 노트와 내 글에 적힌 값만 보이고 모델을 부르지 않는다.
// 노트·내 글·모델 출력·사유는 모두 textContent와 DOM 요소로만 넣는다(HTML 문자열을 넣지 않음). 링크는 이 서버의 논문 보기(paperLink)뿐이다.
// 모델로 나가는 것은 "AI로 보낼 내용 확인"에서 사용자가 누른 뒤뿐이고, 보낼 글 묶음을 [논문 번호, 종류, 글 해시]로 명시한다(서버가 다시 확인).
import { getJSON, postJSON, fmtTime, elapsed, engineName, toolNote, costNote } from "./common.js";
import { initFontSize } from "./view.js";
import { el, badge, paperLink, plainChip, renderIdeas, usd, mainModel, STATUS, CRITERIA, POLL_MS } from "./ideas.js";

const $ = (id) => document.getElementById(id);
// paper-pipeline reading_check.TAG_RE와 같은 식
export const RTAG_RE = /\[(?:사실-P(\d{1,2})-([RCL]\d{1,3})-p\.(\d{1,4})|해석-P(\d{1,2})-([RCL]\d{1,3})|내글-P(\d{1,2})-(M\d{1,3})|빈틈-(G\d{1,2})|해석|제안)\]/g;
const SOURCE = { blank: "빈칸", template: "양식 그대로(미작성)", none: "없음", unreadable: "읽을 수 없음", same: "위 글과 같음", off: "이 서버는 노트 폴더를 읽지 않음" };
const KIND_LABEL = { gaps: "빈틈 후보", reading: "아이디어" };
const COND_RE = /\(조건:\s*([^)]*)\)/;                    // paper-pipeline reading_check.COND_RE와 같은 식
const CHECK_NAME = "번호·쪽·숫자·형식 점검", NOT_READ = "뜻은 확인하지 않음(직접 확인)";
const CHECK_SCOPE = "이 점검은 번호·쪽·태그 형식·구조·[사실] 문장의 숫자·내 글 인용의 글자·고른 논문 밖의 논문·저자·DOI만 봅니다. 문장의 뜻이 노트와 같은지, 빈틈이 정말 비어 있는지(다른 논문이 이미 했는지), 아이디어가 타당한지는 보증하지 않습니다.";

// ── 비교표 ──

// 쪽 → PDF 링크(PDF가 없으면 글자만)
function pageLink(p, page) {
  if (!page) return null;
  const a = p.pdf ? paperLink(p.citekey, page, `p.${page}`) : el("span", null, `p.${page}`);
  a.className = "ptag ptag-fact" + (p.pdf ? "" : " rd-nopdf");
  a.title = p.pdf ? `${p.citekey} PDF ${page}쪽 보기(새 탭)` : "이 논문의 PDF가 없습니다";
  return a;
}

function refButton(ref, text, cls, jump) {
  const b = el("button", `ptag ${cls}`, text);
  b.type = "button";
  b.title = "비교표의 그 자리로";
  b.addEventListener("click", () => jump(ref));
  return b;
}

// 값 하나: 글 + 쪽 + 근거 행 번호
function valueItem(p, v, jump, id = null, lead = null) {
  const li = el("li", "rd-item");
  if (id) { li.dataset.ref = `${p.label}-${id}`; li.tabIndex = -1; }
  if (lead) li.append(lead, " ");
  li.append(el("span", "rd-text", v.text));
  const chips = [pageLink(p, v.page), ...(v.refs || []).map((r) => refButton(`${p.label}-${r.id}`, r.id, "ptag-ref", jump))].filter(Boolean);
  for (const c of chips) li.append(" ", c);
  return li;
}

const none = (text) => el("p", "rd-none", text);

// 검증 노트가 없거나 쓸 수 없으면 그 이유. 쓸 수 있으면 null
function noNote(p) {
  if (p.note.status === "ok") return null;
  return none(p.note.status === "none" ? "검증 노트 없음" : `검증 노트를 쓰지 않음: ${p.note.reason || "읽을 수 없음"}`);
}

function fieldCell(names, labels) {
  return (p, jump) => {
    const miss = noNote(p);
    if (miss) return [miss];
    return names.flatMap((n, i) => {
      const vals = p.note.fields[n] || [];
      const out = labels ? [el("div", "rd-sub", labels[i])] : [];
      if (!vals.length) return [...out, none("노트에 없음")];
      const ul = el("ul", "rd-list");
      for (const v of vals) ul.append(valueItem(p, v, jump, v.id));
      return [...out, ul];
    });
  };
}

function limitCell(p, jump) {
  const miss = noNote(p);
  if (miss) return [miss];
  if (!p.note.limits.length) return [none("노트에 없음")];
  const ul = el("ul", "rd-list");
  for (const x of p.note.limits) ul.append(valueItem(p, x, jump, x.id, badge(`${x.id} ${x.who || "구분 없음"}`, x.who === "AI" ? "warn" : "ok")));
  return [ul];
}

function rowCell(p, jump) {
  const miss = noNote(p);
  if (miss) return [miss];
  if (!p.note.rows.length) return [none("노트에 없음")];
  const d = el("details", "rd-rows"), ul = el("ul", "rd-list");
  d.append(el("summary", null, `근거 행 ${p.note.rows.length}개 보기`));
  for (const r of p.note.rows) ul.append(valueItem(p, { text: r.claim, page: r.page }, jump, r.id, badge(r.fact ? r.id : `${r.id} 해석`, r.fact ? "" : "warn")));
  d.append(ul);
  return [d];
}

function mineCell(p) {
  const out = [];
  if (p.texts.length) {
    const ul = el("ul", "rd-list");
    for (const t of p.texts) {
      const li = el("li", "rd-item");
      li.dataset.ref = `${p.label}-${t.id}`;
      li.tabIndex = -1;
      li.append(badge(t.id, "run"), " ", el("span", "muted small", t.label), el("div", "rd-text rd-mine", t.text));
      ul.append(li);
    }
    out.push(ul);
  } else out.push(none("내 글이 아직 없습니다."));
  const rest = p.sources.filter((s) => s.status !== "ok");
  if (rest.length) out.push(el("p", "small muted rd-states", rest.map((s) => `${s.label}${s.file ? `(${s.file})` : ""}: ${SOURCE[s.status] || s.status}${s.reason ? ` — ${s.reason}` : ""}`).join(" · ")));
  return out;
}

export const DIMS = [
  ["problem", "문제", fieldCell(["problem"])], ["threat", "위협 모델", fieldCell(["threat_model"])], ["method", "방법", fieldCell(["method"])],
  ["data", "데이터·벤치마크", fieldCell(["data", "benchmark"], ["데이터", "벤치마크"])], ["eval", "평가·지표", fieldCell(["evaluation", "metrics"], ["평가", "지표"])],
  ["results", "핵심 결과", fieldCell(["key_results"])], ["attack", "공격·방어", fieldCell(["attack", "defense"], ["공격", "방어"])],
  ["limits", "한계(저자/AI)", limitCell], ["rows", "근거 행(주장-근거표)", rowCell], ["mine", "내 글", mineCell],
];

function noteBadge(n) {
  if (n.status !== "ok") return badge(n.status === "none" ? "검증 노트 없음" : "검증 노트 쓰지 않음", "bad");
  return n.hash === "ok" ? badge("검증 노트(해시 확인)", "ok") : badge("실행 기록이 없는 검증 노트(해시 기록 없음)", "warn");
}

// 항목마다 한 묶음, 묶음 안에 논문마다 칸 하나(넓으면 나란히, 좁으면 카드로 쌓임)
export function renderCompare(data, jump) {
  const box = el("div", "rd-dims");
  for (const [key, label, cell] of DIMS) {
    const sec = el("section", "rd-dim"), grid = el("div", "rd-grid");
    sec.dataset.dim = key;
    sec.append(el("h3", null, label), grid);
    for (const p of data.papers) {
      const art = el("article", "rd-cell"), head = el("h4", "rd-who");
      head.append(el("b", null, p.label), " ", p.pdf ? paperLink(p.citekey, null, p.citekey) : el("span", null, p.citekey));
      art.append(head);
      if (key === DIMS[0][0]) {
        art.append(el("div", "rd-title", p.title), el("div", "small muted", [p.year, p.venue].filter(Boolean).join(" · ")), noteBadge(p.note));
        if (p.note.pipeline && p.note.pipeline !== "verified") art.append(" ", badge(`노트 상태 ${p.note.pipeline}`, "warn"));
      }
      art.append(...cell(p, jump));
      grid.append(art);
    }
    box.append(sec);
  }
  return box;
}

// 번호 태그 → 칩. papers: [{label, citekey, pdf}] (없는 논문·쪽이면 링크 없이)
export function refChip(m, papers, jump) {
  const [tag, fk, fid, page, ik, iid, mk, mid, gap] = m;
  const jumpChip = (ref, text, cls) => refButton(ref, text, cls, jump);
  if (fk) {
    const s = el("span", "rd-chip"), p = papers[Number(fk) - 1];
    s.append(jumpChip(`P${fk}-${fid}`, `P${fk}·${fid}`, "ptag-fact"));
    const link = p && pageLink({ ...p, pdf: p.pdf !== false }, Number(page));
    if (link) s.append(link);
    return s;
  }
  if (ik) return jumpChip(`P${ik}-${iid}`, `해석 P${ik}·${iid}`, "ptag-interp");
  if (mk) return jumpChip(`P${mk}-${mid}`, `사용자의 글 P${mk}·${mid}`, "ptag-mine");
  if (gap) return jumpChip(gap, `빈틈 ${gap}`, "ptag-gap");
  return plainChip(tag);
}

// [내글] 태그 앞의 그 문장(「」 밖의 마지막 문장 끝 뒤)을 '사용자의 글'로 감싼다 → [앞 글 길이, 요소]
export function wrapMine(m, seg) {
  if (!m[6] || !seg.trim()) return null;
  const at = seg.replace(/「[^」]*」/g, (q) => "x".repeat(q.length)).match(/^(?:.*[.!?](?=\s))?\s*/)[0].length;
  return [at, el("span", "rd-user")];
}

// 점검 결과와 '뜻은 확인하지 않음'을 따로 보인다(pass가 없으면 결과 없음)
const checkBadges = (pass) => [badge(`${CHECK_NAME} ${pass == null ? "결과 없음" : pass ? "통과" : "불통과"}`, pass == null ? "warn" : pass ? "ok" : "bad"), badge(NOT_READ, "warn")];

// 노트의 행 하나(기록 당시 글): 글 + 쪽 + 핵심 결과 + 그 행이 적어 둔 조건 행
function evidenceRow(ref, rec, lead) {
  const li = el("li", "rd-item"), items = rec.check?.stats?.cited_items || {}, v = items[ref], [, k, id] = ref.match(/^P(\d+)-(\w+)$/);
  if (!v) { li.append(badge(`${lead || `P${k}·${id}`} 노트에서 찾지 못함`, "bad"), lead ? "" : " 노트에 없는 번호입니다(점검 오류)."); return li; }
  li.append(badge(lead ? lead + (v.fact ? "" : " 해석(사실 아님)") : `P${k}·${id} ${v.fact ? "노트의 사실" : "노트의 해석(사실 아님)"}`, v.fact ? "ok" : "warn"), " ", el("span", "rd-text", v.text));
  for (const page of v.pages) li.append(" ", pageLink({ citekey: rec.papers[k - 1]?.citekey, pdf: Boolean(rec.papers[k - 1]) }, page));
  if (v.result) li.append(el("div", "rd-sub", `핵심 결과와 조건: ${v.result}`));
  const conds = lead ? [] : (v.text.match(COND_RE)?.[1] || "").match(/\b[RC]\d{1,3}\b/g) || [];
  if (conds.length) {
    const ul = el("ul", "rd-list");
    for (const c of conds) ul.append(evidenceRow(`P${k}-${c}`, rec, `조건 ${c}`));
    li.append(ul);
  }
  return li;
}

// 문장이 가리킨 근거를 그 줄 아래에서 펴 본다. load: 근거가 다른 기록(빈틈 기록)에 있으면 펼 때 읽는다
function evidence(found, rec, load) {
  const refs = [...new Set(found.map(([, fk, fid, , ik, iid, mk, mid]) => (fk || ik || mk) && `P${fk || ik || mk}-${fid || iid || mid}`).filter(Boolean))];
  if (!refs.length) return null;
  const d = el("details", "rd-ev"), ul = el("ul", "rd-list");
  d.append(el("summary", null, `근거 보기 ${refs.length}개`), ul);
  const fill = (src) => ul.replaceChildren(...refs.map((ref) => {
    if (!/-M/.test(ref)) return evidenceRow(ref, src);
    const li = el("li", "rd-item"), t = (src.texts || []).find((x) => `${x.of}-${x.id}` === ref);
    li.append(badge(`${ref.replace("-", "·")} 사용자의 글`, "run"), t ? el("div", "rd-text rd-mine", t.text) : " 보낸 내 글에 없는 번호입니다(점검 오류).");
    return li;
  }));
  if (!load) fill(rec);
  else d.addEventListener("toggle", async () => {
    if (!d.open || ul.children.length) return;
    try { fill(await load()); } catch (e) { ul.replaceChildren(el("li", "bad-text", `빈틈 기록을 읽지 못했습니다: ${e.message}`)); }
  });
  return d;
}

// 기록에 남은 근거 번호 → 칩(쪽은 기록의 것)
function sourceChips(refs, rec, jump) {
  const box = el("div", "rd-from small");
  box.append(el("b", null, "나온 곳 "));
  if (!refs.length) box.append(el("span", "muted", "번호로 가리킨 근거가 없습니다."));
  const items = rec.check?.stats?.cited_items || {};
  for (const r of refs) {
    const [, k, id] = r.match(/^P(\d+)-(\w+)$/) || [];
    const p = k && rec.papers[Number(k) - 1];
    const mine = id?.startsWith("M");
    const s = el("span", "rd-chip");
    s.append(refButton(r, !k ? `빈틈 ${r}` : mine ? `사용자의 글 P${k}·${id}` : `${items[r]?.fact === false ? "해석 " : ""}P${k}·${id}`, !k ? "ptag-gap" : mine ? "ptag-mine" : items[r]?.fact === false ? "ptag-interp" : "ptag-fact", jump));
    const page = items[r]?.pages?.[0];
    if (p && page) s.append(pageLink({ citekey: p.citekey, pdf: true }, page));
    box.append(s, " ");
  }
  return box;
}

function init() {
  initFontSize($("fontSize"));
  const st = { reads: [], chosen: [], max: 20, cmp: null, cmpSeq: 0, records: [], current: null, rec: null, openId: null, openSeq: 0, refSeq: 0, gaps: new Set(), send: null, delArm: null, timer: null, runner: true, engine: "claude" };
  const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

  // ── 고르기 ──
  function renderChosen() {
    const box = $("chosen");
    box.replaceChildren();
    if (!st.chosen.length) box.append(el("span", "empty", "아직 고른 논문이 없습니다."));
    st.chosen.forEach((ck, i) => {
      const chip = el("span", "id-chip"), x = el("button", "btn ghost small", "빼기");
      x.type = "button";
      x.setAttribute("aria-label", `P${i + 1} ${ck} 빼기`);
      x.addEventListener("click", () => pick(ck));
      chip.append(el("b", null, `P${i + 1}`), el("span", "id-chip-t", st.reads.find((r) => r.citekey === ck)?.title || ck), x);
      box.append(chip);
    });
    $("goCompare").disabled = !st.chosen.length;
  }

  const visible = () => {
    const q = $("q").value.trim().toLowerCase();
    return st.reads.filter((r) => !q || `${r.citekey} ${r.title} ${r.authors || ""}`.toLowerCase().includes(q));
  };

  function pick(ck, on = !st.chosen.includes(ck)) {
    const i = st.chosen.indexOf(ck);
    if (!on && i >= 0) st.chosen.splice(i, 1);
    else if (on && i < 0) {
      if (st.chosen.length >= st.max) { $("msg").textContent = `논문은 ${st.max}편까지 고를 수 있습니다.`; return; }
      st.chosen.push(ck);
    }
    $("msg").textContent = "";
    renderChosen();
    renderReads();
  }

  function renderReads() {
    const ul = $("reads"), rows = visible(), at = document.activeElement?.closest?.("#reads label")?.dataset.ck;
    ul.replaceChildren();
    if (!rows.length) ul.append(el("li", "empty", st.reads.length ? "검색 결과가 없습니다." : "읽음으로 표시한 논문이 없습니다. 목록에서 먼저 표시하세요."));
    for (const r of rows) {
      const li = el("li"), lab = el("label", "id-cand"), cb = el("input"), body = el("span", "id-cand-b"), tags = el("span", "id-cand-tags");
      lab.dataset.ck = r.citekey;
      cb.type = "checkbox";
      cb.checked = st.chosen.includes(r.citekey);
      cb.disabled = !cb.checked && st.chosen.length >= st.max;
      cb.addEventListener("change", () => pick(r.citekey, cb.checked));
      tags.append(r.verified ? badge("검증 노트", "ok") : badge("검증 노트 없음"));
      body.append(el("span", "id-cand-t", r.title), el("span", "id-cand-m small muted", [r.citekey, r.year, r.venue, `읽음 ${fmtTime(r.at).slice(0, 11)}`].filter(Boolean).join(" · ")), tags);
      lab.append(cb, body);
      li.append(lab);
      ul.append(li);
    }
    if (at) [...ul.querySelectorAll("label")].find((l) => l.dataset.ck === at)?.querySelector("input").focus({ preventScroll: true });
  }

  // ── 비교표 ──
  async function loadCompare(cks, { quiet = false } = {}) {
    const seq = ++st.cmpSeq;
    if (!quiet) $("msg").textContent = "비교표를 읽는 중…";
    const data = await getJSON(`/api/reading/compare?${new URLSearchParams(cks.map((ck) => ["ck", ck]))}`);
    if (seq !== st.cmpSeq) return false;                       // 그새 다른 비교표를 열었다
    st.cmp = { cks, data };
    st.max = data.max_papers;
    $("msg").textContent = "";
    $("cmp").hidden = $("next").hidden = false;
    $("cmpBadges").replaceChildren(badge(`${cks.length}편`), ...(["off", "ok"].includes(data.vault.state) ? [] : [badge(data.vault.reason || "노트 폴더를 읽지 못함", "warn")]));
    $("table").replaceChildren(renderCompare(data, jump));
    showDim();
    drawButtons();
    return true;
  }

  function showDim() {
    const want = $("dim").value;
    $("table").querySelectorAll(".rd-dim").forEach((s) => { s.hidden = Boolean(want) && s.dataset.dim !== want; });
  }

  const findRef = (ref) => [...document.querySelectorAll("[data-ref]")].find((e) => e.dataset.ref === ref);

  function flash(e) {
    const dim = e.closest(".rd-dim");
    if (dim?.hidden) { $("dim").value = ""; showDim(); }
    for (let d = e.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
    e.scrollIntoView({ block: "center" });
    e.focus({ preventScroll: true });
    e.classList.add("flash");
    setTimeout(() => e.classList.remove("flash"), 2000);
  }

  // 번호 → 비교표의 그 자리. 기록을 만든 뒤 노트나 글이 바뀌었으면 번호가 어긋날 수 있어 기록 당시 글을 보인다
  async function jump(ref) {
    const rec = st.rec, note = $("refNote"), [, k] = ref.match(/^P(\d+)-/) || [];
    note.hidden = true;
    const inRecord = rec && k && rec.papers[Number(k) - 1];
    if (inRecord && !same(st.cmp?.cks || [], rec.papers.map((p) => p.citekey))) {
      try {
        await loadCompare(rec.papers.map((p) => p.citekey), { quiet: true });
        $("msg").textContent = "비교표를 연 기록의 논문으로 바꿨습니다.";
      } catch { /* 아래에서 기록 당시 글을 보인다 */ }
      if (st.rec !== rec) return;                                // 그새 다른 기록을 열었다
    }
    const old = rec?.check?.stats?.cited_items?.[ref]?.text ?? (rec?.texts || []).find((t) => `${t.of}-${t.id}` === ref)?.text;
    const now = inRecord && same(st.cmp?.cks || [], rec.papers.map((p) => p.citekey)) ? st.cmp.data.papers[Number(k) - 1] : null;
    const changed = inRecord && now && (/-M/.test(ref) ? now.texts.find((t) => `${now.label}-${t.id}` === ref)?.text !== old
      : (now.note.status === "ok" ? now.note.sha256 : null) !== (inRecord.note?.sha256 ?? null));
    const target = changed ? null : findRef(ref);
    if (target) { flash(target); return; }
    note.textContent = old ? `${ref} — ${changed ? "이 기록을 만든 뒤 내용이 바뀌었습니다" : "지금 비교표에 없습니다"}. 기록 당시 글: ${old}` : `${ref}을(를) 비교표에서 찾지 못했습니다.`;
    note.hidden = false;
    note.scrollIntoView({ block: "nearest" });
  }

  // ── 빈틈·아이디어 단추 ──
  const gapRec = () => (st.rec?.kind === "gaps" && st.rec.status === "generated" ? st.rec : null);

  function drawButtons() {
    const own = Boolean($("ownGap").value.trim()), n = gapRec() ? st.gaps.size : 0;
    const busy = Boolean(st.current) || !st.runner;
    $("makeGaps").disabled = busy || !st.cmp;
    $("makeIdeas").disabled = busy || !st.cmp || !(n || own);
    $("pickedGaps").textContent = [n ? `고른 빈틈 ${n}개` : "아래 빈틈 후보를 고르거나", own ? "내가 쓴 빈틈 1개" : n ? "" : "위에 직접 쓰세요"].filter(Boolean).join(n ? " · " : " ");
    $("cancel").hidden = !st.current;
  }

  // ── 보낼 내용 확인: 여기서 누르기 전에는 아무것도 나가지 않는다 ──
  async function openSend(op) {
    const rec = op === "ideas" && st.gaps.size ? gapRec() : null;
    const cks = rec ? rec.papers.map((p) => p.citekey) : st.cmp.cks;
    const gaps = rec ? [...st.gaps].sort((a, b) => a - b) : [], own = op === "ideas" ? $("ownGap").value.trim() : "";
    closeSend();
    $("runMsg").textContent = "보낼 내용을 모으는 중…";
    let fresh = false;
    try {
      fresh = await loadCompare(cks, { quiet: true });           // 지금 글로 다시 읽는다
    } catch (e) {
      $("runMsg").textContent = `보낼 내용을 모으지 못했습니다: ${e.message}`;
      return;
    }
    $("runMsg").textContent = "";
    if (!fresh) return;
    // 여기서 고정한 것만 보이고 그대로 보낸다(뒤에서 비교표·빈틈·입력이 바뀌어도 섞이지 않게)
    st.send = { op, rec, cks, gaps, own, papers: st.cmp.data.papers, useRq: $("useRq").checked, count: Number($("count").value), out: new Set(), again: false, busy: false };
    $("send").hidden = false;
    $("sendMsg").textContent = "";
    renderSend();
    $("sendTitle").scrollIntoView({ block: "start" });
    $("sendTitle").focus({ preventScroll: true });
  }

  const groupKey = (k, kind) => `${k}:${kind}`;

  function picked() {
    const out = [];
    st.send.papers.forEach((p, i) => p.groups.forEach((g) => { if (!st.send.out.has(groupKey(i + 1, g.kind))) out.push([i + 1, g]); }));
    return out;
  }

  function checkbox(text, on, change, cls = "small id-rq") {
    const lab = el("label", cls), cb = el("input");
    cb.type = "checkbox";
    cb.checked = on;
    cb.addEventListener("change", () => change(cb.checked));
    lab.append(cb, " ", text);
    return lab;
  }

  function renderSend() {
    const { op, rec, papers, own, out } = st.send, body = $("sendBody");
    const at = document.activeElement?.closest?.("#sendBody [data-key]")?.dataset.key;
    const set = (keys, on) => { keys.forEach((k) => (on ? out.delete(k) : out.add(k))); st.send.again = false; renderSend(); };
    const all = papers.flatMap((p, i) => p.groups.map((g) => ({ k: i + 1, p, g, key: groupKey(i + 1, g.kind) })));
    const sent = picked(), chars = sent.reduce((n, [, g]) => n + g.chars, 0);
    const notes = papers.filter((p) => p.note.status === "ok");
    body.replaceChildren();
    const ul = el("ul", "rd-sendlist");
    ul.append(el("li", null, `${op === "gaps" ? "빈틈 후보 3~7개" : `아이디어 ${st.send.count}개`}를 만들려고 AI(${engineName(st.engine)})를 1회 부릅니다(${toolNote(st.engine)}, 다시 부르지 않음).`));
    ul.append(el("li", null, `검증 노트 ${notes.length}편의 칸·근거 행(주장)·한계 ${notes.reduce((n, p) => n + (p.note.prompt_chars || 0), 0).toLocaleString()}자: ${notes.map((p) => `${p.label} ${p.citekey}`).join(", ") || "없음"}`));
    const skip = papers.filter((p) => p.note.status !== "ok");
    if (skip.length) ul.append(el("li", null, `검증 노트 없이 넣는 논문: ${skip.map((p) => `${p.label} ${p.citekey}`).join(", ")}(내 글만 쓸 수 있음)`));
    ul.append(el("li", null, st.send.useRq ? "내 연구 맥락(연구주제 요약)" : "내 연구 맥락은 보내지 않음"));
    if (op === "ideas") {
      const gaps = st.send.gaps.map((n) => [n, rec.check.stats.gaps[n - 1]]);
      const li = el("li", null, "빈틈:"), gl = el("ul");
      for (const [n, g] of gaps) {
        const d = el("details", "rd-peek"), one = el("li", null, `후보 ${n}. ${g.title}${g.refs.some((r) => /-M/.test(r)) ? " — 내 글에서 나온 문장이 들어 있습니다" : ""}`);
        d.append(el("summary", null, "보낼 빈틈 글 보기"), el("div", "rd-text", g.text));
        one.append(d);
        gl.append(one);
      }
      if (gaps.length && rec.texts.length) gl.append(el("li", null, "이 후보들은 내 글을 넣어 만든 것이라, 아래에서 뺀 글의 내용이 문장에 풀려 있을 수 있습니다. 위 글을 확인하세요."));
      if (own) gl.append(el("li", null, `내가 쓴 빈틈: ${own}`));
      li.append(gl);
      ul.append(li);
    }
    ul.append(el("li", null, "보내지 않는 것: 원문 PDF와 원문 인용 글, 해설·번역, 조교 대화, 아래에서 뺀 글"));
    body.append(ul, el("h3", null, `내 글 ${sent.length}묶음 · ${chars.toLocaleString()}자${all.length ? "" : "(보낼 내 글이 없습니다)"}`));
    if (all.length) {
      const tools = el("div", "id-opts rd-sendkinds");
      const add = (text, on, keys, key) => { const c = checkbox(text, on, (v) => set(keys, v)); c.dataset.key = key; tools.append(c); };
      add("모두", sent.length === all.length, all.map((x) => x.key), "all");
      for (const kind of new Set(all.map((x) => x.g.kind))) {
        const mine = all.filter((x) => x.g.kind === kind);
        add(mine[0].g.label, mine.every((x) => !out.has(x.key)), mine.map((x) => x.key), `kind:${kind}`);
      }
      body.append(el("p", "small muted", "종류별·논문별로 뺄 수 있습니다. 뺀 글은 보내지 않습니다."), tools);
      papers.forEach((p, i) => {
        const mine = all.filter((x) => x.k === i + 1);
        if (!mine.length) return;
        const f = el("fieldset", "rd-sendpaper"), lg = el("legend"), whole = checkbox(`${p.label} ${p.citekey}`, mine.every((x) => !out.has(x.key)), (v) => set(mine.map((x) => x.key), v), "id-rq");
        whole.dataset.key = `paper:${i + 1}`;
        lg.append(whole);
        f.append(lg);
        for (const x of mine) {
          const c = checkbox(`${x.g.label} · ${x.g.ids.length}개 · ${x.g.chars.toLocaleString()}자`, !out.has(x.key), (v) => set([x.key], v));
          c.dataset.key = x.key;
          const d = el("details", "rd-peek");
          d.append(el("summary", null, "보낼 글 보기"), ...p.texts.filter((t) => x.g.ids.includes(t.id)).map((t) => el("div", "rd-text rd-mine", t.text)));
          f.append(c, d);
        }
        body.append(f);
      });
    }
    if (st.send.saved) {
      const s = st.send.saved, box = el("div", "error-box rd-saved"), line = el("p", null, `같은 입력으로 만든 결과가 있습니다(${fmtTime(s.created)}). 부르지 않았습니다.`);
      const open = el("button", "btn small", "저장된 결과 열기"), again = el("button", "btn small danger", "그래도 새로 만들기(호출 1회)");
      open.type = again.type = "button";
      open.addEventListener("click", () => { closeSend(); openRecord(s.id); });
      again.addEventListener("click", () => { st.send.again = true; doSend(); });
      for (const b of checkBadges(s.check_pass)) line.append(" ", b);
      box.append(line, open, " ", again);
      body.append(box);
    }
    $("sendGo").textContent = chars ? `내 글 ${chars.toLocaleString()}자를 넣어 보내고 만들기` : "내 글 없이 보내고 만들기";
    if (at) [...body.querySelectorAll("[data-key]")].find((e) => e.dataset.key === at)?.querySelector("input")?.focus({ preventScroll: true });
  }

  function closeSend(why) {
    if (st.send && why) $("runMsg").textContent = why;
    st.send = null;
    $("send").hidden = true;
  }

  // 보낼 것을 바꾸면 확인 칸을 닫는다(보이는 것과 보내는 것이 어긋나지 않게 다시 확인)
  const staleSend = () => closeSend("고른 것이 바뀌어 확인 칸을 닫았습니다. 다시 눌러 확인하세요.");

  async function doSend() {
    const s = st.send;
    if (!s || s.busy) return;                                    // 두 번 눌러 두 번 부르지 않게
    s.busy = $("send").inert = true;
    $("sendMsg").textContent = "요청 중…";
    const body = { citekeys: s.cks, notes: s.papers.map((p) => (p.note.status === "ok" ? p.note.sha256 : null)), send: picked().map(([k, g]) => [k, g.kind, g.sha]), use_rq: s.useRq, again: s.again };
    if (s.op === "ideas") Object.assign(body, { record: s.rec?.id ?? null, gaps: s.gaps, own: s.own || null, count: s.count });
    let r = null, err = null;
    try { r = await postJSON(`/api/reading/${s.op}`, body); } catch (e) { err = e; }
    s.busy = $("send").inert = false;
    const open = st.send === s;                                  // 응답을 기다리는 동안 닫았는가
    if (open) $("sendMsg").textContent = err ? `시작하지 못했습니다: ${err.message}` : "";
    else if (err) $("runMsg").textContent = `시작하지 못했습니다: ${err.message}`;
    if (r?.saved) {
      if (!open) { $("runMsg").textContent = "같은 입력으로 만든 결과가 있어 부르지 않았습니다."; return; }
      s.saved = r.saved;
      renderSend();
      $("sendBody").querySelector(".rd-saved .btn").focus();
    } else if (r) {
      if (open) closeSend();
      await openRecord(r.id);
      await refresh();
    }
  }

  // ── 기록 ──
  function renderSaved() {
    const ol = $("saved");
    ol.replaceChildren();
    if (!st.records.length) ol.append(el("li", "empty", "아직 기록이 없습니다."));
    for (const r of st.records) {
      const li = el("li", r.id === st.openId ? "active" : ""), head = el("div", "id-saved-h"), acts = el("div", "id-saved-a");
      const [label, cls] = STATUS[r.status] || [r.status, ""];
      head.append(badge(KIND_LABEL[r.kind] || r.kind), badge(label, cls));
      if (r.status === "generated") head.append(...checkBadges(r.check_pass));
      head.append(el("span", "small muted", fmtTime(r.created)));
      const open = el("button", "btn small", "열기"), del = el("button", "btn small danger", st.delArm === r.id ? "정말 삭제?" : "삭제");
      open.type = del.type = "button";
      open.setAttribute("aria-label", `열기: ${KIND_LABEL[r.kind] || ""} ${fmtTime(r.created)}`);
      open.addEventListener("click", () => openRecord(r.id));
      del.disabled = r.status === "pending";
      del.addEventListener("click", () => delRecord(r.id));
      acts.append(open, del);
      li.append(head, el("div", "id-saved-t", (r.ideas || []).join(" · ") || (r.papers || []).map((p) => `${p.label} ${p.citekey}`).join(" · ")),
        el("div", "small muted", [(r.papers || []).map((p) => p.citekey).join(", "), mainModel(r), r.cost_usd != null ? usd(r.cost_usd) : "비용 미확인"].filter(Boolean).join(" · ")), acts);
      ol.append(li);
    }
  }

  async function refresh() {
    const seq = ++st.refSeq;
    let d;
    try {
      d = await getJSON("/api/ideas");
    } catch (e) {
      if (seq !== st.refSeq) return;
      $("runMsg").textContent = `기록을 읽지 못했습니다: ${e.message}`;
      clearTimeout(st.timer);
      if (st.current) st.timer = setTimeout(refresh, POLL_MS);   // 만드는 중이면 한 번 실패해도 다시 묻는다
      return;
    }
    if (seq !== st.refSeq) return;                               // 늦게 온 앞선 응답
    const was = st.current;
    st.records = (d.records || []).filter((r) => r.kind);
    st.current = d.current || null;
    st.runner = d.runner;
    if (d.limits) st.engine = d.limits.engine;
    if (d.limits) $("limitsNote").textContent = `한 번에 1건, ${engineName(d.limits.engine)}(${d.limits.model}) 1회·${toolNote(d.limits.engine)}(다시 부르지 않음), 시간 상한 ${d.limits.timeout_seconds}초. 하루 ${d.limits.daily_calls}회·확인된 비용 ${usd(d.limits.daily_cost_usd)}을 연구 아이디어와 합쳐서 셉니다(임계값, 절대 청구 상한 아님). 지운 기록도 셉니다.${costNote(d.limits.engine)}`;
    if (d.usage) $("usage").textContent = `· 오늘 ${d.usage.calls}회 · 확인된 비용 ${usd(d.usage.cost_usd)}` + (d.usage.cost_unknown ? ` · 비용 미확인 ${d.usage.cost_unknown}회` : "");
    const say = !d.runner ? "이 서버는 지금 아이디어 실행기가 없습니다(기록 보기만)." : d.hold ? `다음 생성 보류: ${d.hold.reason}` : st.current ? `만드는 중 · ${elapsed(st.current.started)}${st.current.cancel ? " · 취소 요청함" : ""}` : was ? "" : null;
    if (say !== null) $("runMsg").textContent = say;
    renderSaved();
    drawButtons();
    if (st.rec?.status === "pending" && st.current?.id !== st.rec.id) await openRecord(st.rec.id);
    clearTimeout(st.timer);
    if (st.current) st.timer = setTimeout(refresh, POLL_MS);
  }

  function renderRecord(rec) {
    if (st.rec?.id !== rec.id || rec.status !== "generated") st.gaps = new Set();    // 같은 기록을 다시 열면 고른 빈틈을 지킨다
    st.rec = rec;
    $("result").hidden = false;
    $("refNote").hidden = true;
    const [label, cls] = STATUS[rec.status] || [rec.status, ""], chk = rec.check, papers = rec.papers || [];
    $("resTitle").textContent = rec.kind === "gaps" ? "빈틈 후보" : "아이디어";
    const bs = $("resBadges");
    bs.replaceChildren(badge(label, cls));
    if (rec.status === "generated") bs.append(...checkBadges(chk?.pass));
    const meta = $("resMeta"), line = el("div", "id-meta-line"), pl = el("ul", "id-papers");
    line.append(el("span", null, fmtTime(rec.created)), el("span", null, `모델 ${mainModel(rec) || "?"}`), el("span", null, rec.cost_usd != null ? `비용 ${usd(rec.cost_usd)}` : "비용 미확인"),
      el("span", null, rec.wall_seconds != null ? `${rec.wall_seconds}초` : rec.status === "pending" ? `경과 ${elapsed(rec.created)}` : ""),
      el("span", null, `연구 맥락 ${rec.use_rq ? "넣음" : "안 넣음"}`), el("span", null, `보낸 내 글 ${(rec.texts || []).length}개 · ${(rec.texts || []).reduce((n, t) => n + t.text.length, 0).toLocaleString()}자`),
      ...(rec.context?.prompt_chars ? [el("span", null, `프롬프트 ${rec.context.prompt_chars.toLocaleString()}자`)] : []));
    for (const p of papers) {
      const li = el("li");
      li.append(el("b", null, p.label), " ", paperLink(p.citekey, null, p.citekey), ` — ${p.title} `, el("span", "muted", p.note ? (p.note.hash === "ok" ? "(검증 노트, 해시 확인)" : "(실행 기록이 없는 검증 노트, 해시 기록 없음)") : `(${p.note_reason || "검증 노트 없음"})`));
      pl.append(li);
    }
    meta.replaceChildren(line, pl, el("div", "id-msg", rec.message || ""));
    const warn = [...(rec.warnings || []), ...(rec.context?.warnings || [])], box = $("resCheck");
    box.replaceChildren();
    if (chk && (chk.errors.length || chk.warnings.length) || warn.length) {
      const d = el("details", chk && !chk.pass ? "id-check-bad" : ""), ul = el("ul", "small");
      d.open = Boolean(chk && !chk.pass);
      d.append(el("summary", null, `점검 오류 ${chk ? chk.errors.length : 0} · 경고 ${(chk ? chk.warnings.length : 0) + warn.length}`));
      for (const e of chk ? chk.errors : []) ul.append(el("li", "bad-text", e));
      for (const w of [...(chk ? chk.warnings : []), ...warn]) ul.append(el("li", "muted", w));
      d.append(ul, el("p", "small muted", CHECK_SCOPE));
      box.append(d);
    }
    const doc = $("resDoc"), tags = { re: RTAG_RE, chip: (m) => refChip(m, papers, jump), wrap: wrapMine, after: (found) => evidence(found, rec) };
    doc.replaceChildren();
    if (!rec.text) {
      doc.append(el("p", "empty", rec.status === "pending" ? "만드는 중입니다. 몇 분 걸릴 수 있습니다." : "만들어진 글이 없습니다."));
      drawButtons();
      return;
    }
    const gaps = chk?.stats?.gaps || [];
    if (rec.kind === "gaps" && gaps.length) {
      gaps.forEach((g, i) => {
        const card = el("section", "rd-gap"), cb = checkbox(`빈틈 ${i + 1}로 아이디어 만들기`, st.gaps.has(i + 1), (on) => { on ? st.gaps.add(i + 1) : st.gaps.delete(i + 1); staleSend(); drawButtons(); }, "id-rq rd-gappick");
        if (g.bad_refs) {
          cb.querySelector("input").disabled = true;
          cb.append(" ", badge("지어낸 번호가 있어 쓸 수 없음", "bad"));
        }
        card.append(renderIdeas(g.text, papers, tags), sourceChips(g.refs, rec, jump), cb);
        doc.append(card);
      });
    } else {
      for (const g of rec.gaps || []) {
        const card = el("section", "rd-gap");
        card.dataset.ref = g.id;
        card.tabIndex = -1;
        card.append(el("h3", null, `${g.id}. ${g.title}`), el("div", "small muted", g.source === "mine" ? "내가 쓴 빈틈" : "고른 빈틈 후보"));
        if (g.source !== "mine") {
          let src = null;                                        // 빈틈 글의 번호는 그 글을 만든 기록의 노트·내 글이다
          const load = () => (src ??= getJSON(`/api/ideas/${encodeURIComponent(g.from[0])}`).catch((e) => { src = null; throw e; }));
          card.append(renderIdeas(g.text.split("\n").slice(1).join("\n"), papers, { ...tags, after: g.from ? (found) => evidence(found, rec, load) : null }), sourceChips(g.refs, rec, jump));
        }
        if (g.from) {
          const b = el("button", "btn small", "빈틈 기록 열기");
          b.type = "button";
          b.addEventListener("click", () => openRecord(g.from[0]));
          card.append(b);
        }
        doc.append(card);
      }
      const ideas = chk?.stats?.ideas || [];
      doc.append(renderIdeas(rec.text, papers, tags, (into, text) => {
        const m = text.match(/^아이디어 (\d+)\./), i = m && ideas.find((x) => x.n === Number(m[1]));
        if (!i) return;
        into.append(sourceChips(i.refs || [], rec, jump));
        const vals = CRITERIA.filter((c) => i.scores && c in i.scores).map((c) => `${c} ${i.scores[c]}`).join(" · ");
        if (vals) into.append(el("div", "small muted", `AI 자가 평가(실제 심사 아님): ${vals}`));
      }));
    }
    drawButtons();
  }

  async function openRecord(id) {
    const seq = ++st.openSeq;
    try {
      const rec = await getJSON(`/api/ideas/${encodeURIComponent(id)}`);
      if (seq !== st.openSeq) return;
      if (!rec.kind) { location.assign("/ideas"); return; }
      st.openId = id;
      if (st.send && st.send.rec?.id !== id) closeSend();
      renderRecord(rec);
      history.replaceState(null, "", `/reading?rec=${encodeURIComponent(id)}`);
      renderSaved();
      const cks = rec.papers.map((p) => p.citekey);
      if (!same(st.cmp?.cks || [], cks)) {
        try {
          if (await loadCompare(cks, { quiet: true })) {
            st.chosen = cks.filter((ck) => st.reads.some((r) => r.citekey === ck));
            renderChosen();
            renderReads();
          }
        } catch (e) {
          $("msg").textContent = `이 기록의 비교표를 열지 못했습니다: ${e.message}`;
        }
      }
      if (seq === st.openSeq) { $("resTitle").scrollIntoView({ block: "start" }); $("resTitle").focus({ preventScroll: true }); }
    } catch (e) {
      $("runMsg").textContent = `기록을 열지 못했습니다: ${e.message}`;
    }
  }

  async function delRecord(id) {
    if (st.delArm !== id) {
      st.delArm = id;
      renderSaved();
      setTimeout(() => { if (st.delArm === id) { st.delArm = null; renderSaved(); } }, 4000);
      return;
    }
    st.delArm = null;
    try {
      await postJSON(`/api/ideas/${encodeURIComponent(id)}/delete`, {});
      if (st.openId === id) { st.openId = null; st.rec = null; st.gaps = new Set(); $("result").hidden = true; if (st.send?.rec) closeSend(); }
    } catch (e) {
      $("runMsg").textContent = `지우지 못했습니다: ${e.message}`;
    }
    await refresh();
  }

  // ── 이벤트 ──
  $("dim").append(...[["", "모든 항목"], ...DIMS].map(([v, t]) => { const o = el("option", null, t); o.value = v; return o; }));
  $("dim").addEventListener("change", showDim);
  $("q").addEventListener("input", renderReads);
  $("pickAll").addEventListener("click", () => { for (const r of visible()) { if (st.chosen.length >= st.max) break; if (!st.chosen.includes(r.citekey)) st.chosen.push(r.citekey); } renderChosen(); renderReads(); });
  $("pickNone").addEventListener("click", () => { st.chosen = []; renderChosen(); renderReads(); });
  $("goCompare").addEventListener("click", async () => {
    const cks = [...st.chosen];
    try {
      if (!(await loadCompare(cks))) return;
      staleSend();
      history.replaceState(null, "", `/reading?${new URLSearchParams(cks.map((ck) => ["ck", ck]))}`);
      $("cmpTitle").scrollIntoView({ block: "start" });
      $("cmpTitle").focus({ preventScroll: true });
    } catch (e) {
      $("msg").textContent = `비교표를 만들지 못했습니다: ${e.message}`;
    }
  });
  $("ownGap").addEventListener("input", drawButtons);
  $("makeGaps").addEventListener("click", () => openSend("gaps"));
  $("makeIdeas").addEventListener("click", () => openSend("ideas"));
  $("sendGo").addEventListener("click", doSend);
  $("sendNo").addEventListener("click", () => { closeSend(); $("makeGaps").focus(); });
  for (const id of ["useRq", "count", "ownGap"]) $(id).addEventListener("input", staleSend);
  $("cancel").addEventListener("click", async () => {
    if (!st.current) return;
    try {
      await postJSON(`/api/ideas/${encodeURIComponent(st.current.id)}/cancel`, {});
      $("runMsg").textContent = "취소를 요청했습니다.";
    } catch (e) {
      $("runMsg").textContent = `취소하지 못했습니다: ${e.message}`;
    }
    await refresh();
  });

  (async () => {
    const q = new URLSearchParams(location.search);
    try {
      const [list, marks] = await Promise.all([getJSON("/api/papers"), getJSON("/api/reading")]);
      st.max = marks.max_papers || st.max;
      $("maxPapers").textContent = String(st.max);
      if (marks.problem) $("msg").textContent = marks.problem;
      st.reads = list.papers.filter((p) => marks.marks[p.citekey]?.read).map((p) => ({ ...p, at: marks.marks[p.citekey].at })).sort((a, b) => (a.at < b.at ? 1 : -1));
    } catch (e) {
      $("msg").textContent = `읽은 논문을 읽지 못했습니다: ${e.message}`;
    }
    st.chosen = q.getAll("ck").filter((ck, i, a) => a.indexOf(ck) === i && st.reads.some((r) => r.citekey === ck)).slice(0, st.max);
    renderChosen();
    renderReads();
    await refresh();
    if (q.get("rec")) await openRecord(q.get("rec"));
    else if (st.chosen.length) $("goCompare").click();
  })();
}

if (typeof document !== "undefined" && document.getElementById("reads")) init();
