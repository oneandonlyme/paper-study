// AI 모델·강도 설정 화면. 줄마다 엔진 → 모델 → 강도 순서로 고른다(모델·강도 목록은 고른 엔진의 것). 저장은 POST /api/settings/models.
// 작성자·검증자 짝이 같은 엔진이거나, 꺼진 agy(settings.yaml agy_command 빈 칸)·실행 파일이 없는 엔진을 고르면 저장 단추를 막는다(서버도 400으로 다시 거절한다).
// 글은 모두 textContent로 넣는다(HTML로 해석하지 않음). 값은 서버가 허용 목록으로 다시 검사한다.
import { getJSON, postJSON } from "./common.js";

const $ = (id) => document.getElementById(id);
const ENGINE = { claude: "Claude", codex: "Codex", agy: "Gemini(agy)" };
const COSTLY_NOTE = "비용이 큽니다(Fable은 Opus의 약 2배 단가). 번역은 run 확인 비용 $10에서 멈출 수 있고, 독해는 달러 상한이 없습니다.";
const AGY_NOTE = "Gemini(agy): 도구를 끌 수 없어 거부 규칙 + 출력 감사로 막고, 답한 모델은 확인되지 않습니다. 대화는 호출마다 agy 저장소에서 지웁니다(Google 계정 쪽 기록은 남을 수 있음). 학습 사용을 끈 계정에서만 켜세요.";
const AGY_OFF = "Gemini(agy)는 꺼져 있습니다(settings.yaml의 agy_command가 빈 칸). 학습 사용을 끈 뒤 README 'agy(Gemini)'대로 켜고 ./paper-run doctor로 확인하세요.";
let rows = [], costly = [], pairs = [], installed = {}, saved = "", broken = false, busy = false;
let off = [];                                         // 켜기 칸이 빈 엔진(지금은 agy만: settings.yaml agy_command). 문구도 agy 것

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function select(row, field, label) {
  const id = `${row.key}-${field}`;
  const wrap = el("label", "set-field");
  wrap.htmlFor = id;
  wrap.append(el("span", "small muted", label));
  const s = el("select", "input");
  s.id = id;
  s.dataset.key = row.key;
  s.dataset.field = field;
  if (field === "engine") {
    s.append(new Option(`기본값 따름 (${ENGINE[row.default_engine]})`, ""));
    for (const e of Object.keys(row.engines)) {
      const why = off.includes(e) ? " (꺼짐: settings.yaml agy_command)" : installed[e] === false ? " (실행 파일 없음)" : "";
      s.append(new Option(`${ENGINE[e] || e}${why}`, e));
    }
    s.value = row.engine || "";
  }
  wrap.append(s);
  return wrap;
}

const engineOf = (row) => $(`${row.key}-engine`).value || row.default_engine;

function fill(row, field, value) {                    // 모델·강도 목록은 고른 엔진의 것. 그 엔진 목록에 없는 값이면 기본값 따름
  const s = $(`${row.key}-${field}`), e = row.engines[engineOf(row)], list = e[`${field}s`];
  s.replaceChildren(new Option(`기본값 따름 (${e.default[field] || "넘기지 않음 · CLI 기본"})`, ""));
  for (const v of list) s.append(new Option(v, v));
  s.value = list.includes(value) ? value : "";
}

function note(cls, text) {
  const p = el("p", `small ${cls}`, text);
  p.setAttribute("role", "status");
  p.hidden = true;
  return p;
}

function card(row) {
  const c = el("fieldset", "set-card");
  c.dataset.key = row.key;
  const head = el("legend", "set-head");
  head.append(el("strong", null, row.name), el("span", "badge set-engine"));
  c.append(head, el("p", "small muted set-what", row.what), el("p", "small set-cap"));
  const fields = el("div", "set-fields");
  fields.append(select(row, "engine", "엔진"), select(row, "model", "모델"), select(row, "effort", "추론 강도"));
  const agy = note("set-agy", AGY_NOTE);
  agy.removeAttribute("role");                        // 고정 안내문: 고를 때마다 다시 읽히지 않게
  c.append(fields, note("set-costly", COSTLY_NOTE), agy, note("set-pair", ""), note("set-missing", ""));
  return c;
}

function current() {
  const out = {};
  for (const r of rows) {
    const g = $(`${r.key}-engine`).value || null, m = $(`${r.key}-model`).value || null, e = $(`${r.key}-effort`).value || null;
    if (g || m || e) out[r.key] = { engine: g, model: m, effort: e };
  }
  return out;
}

function problems() {                                 // → {줄: 까닭}. 짝이 기본값을 푼 뒤 같은 엔진이거나, 고른 엔진이 꺼졌거나 실행 파일이 없음
  const out = {}, find = (k) => rows.find((r) => r.key === k);
  for (const [w, c] of pairs) {
    const a = find(w), b = find(c);
    if (a && b && engineOf(a) === engineOf(b)) {
      const why = `${a.name} ↔ ${b.name}: 같은 엔진(${ENGINE[engineOf(a)]})이라 저장할 수 없습니다. 작성자와 검증자는 다른 엔진이어야 합니다(모델이 달라도 같은 엔진이면 독립 검증이 아님).`;
      out[w] = out[c] = { pair: why };
    }
  }
  for (const r of rows) {
    const g = $(`${r.key}-engine`).value;
    if (g && off.includes(g)) out[r.key] = { ...out[r.key], missing: AGY_OFF };
    else if (g && installed[g] === false) out[r.key] = { ...out[r.key], missing: `${ENGINE[g] || g} 실행 파일을 찾지 못해 고를 수 없습니다(설치한 뒤 ./paper-run doctor로 확인).` };
  }
  return out;
}

function refresh() {
  const bad = problems();
  for (const c of document.querySelectorAll(".set-card")) {
    c.disabled = busy;                                 // 저장 중에는 고를 수 없다(응답으로 화면을 다시 그린다)
    const row = rows.find((r) => r.key === c.dataset.key), e = engineOf(row), p = bad[row.key] || {};
    c.querySelector(".set-engine").textContent = ENGINE[e];
    c.querySelector(".set-cap").textContent = `상한: ${row.cap[e]}`;
    const pick = [...c.querySelectorAll("select")].map((s) => s.value);
    c.querySelector(".set-costly").hidden = !pick.some((v) => costly.includes(v));
    c.querySelector(".set-agy").hidden = e !== "agy" || off.includes("agy");   // 꺼졌으면 '꺼짐' 이유만
    for (const k of ["pair", "missing"]) {
      const n = c.querySelector(`.set-${k}`);
      n.textContent = p[k] || "";
      n.hidden = !p[k];
    }
  }
  const now = JSON.stringify(current()), why = Object.values(bad)[0];
  $("save").disabled = busy || broken || now === saved || Boolean(why);
  if (why && !busy) $("msg").textContent = `저장할 수 없습니다: ${why.pair || why.missing}`;   // 막힌 까닭을 단추 옆에도(휴대폰에서 카드가 화면 밖일 때)
  $("reset").disabled = busy || broken || now === "{}";
}

function render(d) {
  rows = d.rows || [];
  costly = d.costly || [];
  pairs = d.pairs || [];
  installed = d.installed || {};
  off = d.off || [];
  broken = Boolean(d.broken);
  const form = $("form");
  form.replaceChildren(...rows.map(card));
  for (const r of rows) for (const f of ["model", "effort"]) fill(r, f, r[f]);
  const warns = d.warnings || [];
  $("warns").hidden = !warns.length;
  $("warns").replaceChildren(...warns.map((w) => el("p", null, w)));
  const as = $("assistants");
  as.replaceChildren(...(d.assistants || []).map((a) => {
    const li = el("li", "small");
    li.append(el("strong", null, a.name || "조교"), el("span", "badge", `${ENGINE[a.engine] || a.engine || "?"} · ${a.model || "?"}${a.effort ? ` · ${a.effort}` : ""}`));
    if (!a.available) li.append(el("span", "badge warn", "쓸 수 없음"));
    return li;
  }));
  if (!as.children.length) as.append(el("li", "empty", d.assistants_error || "설정된 조교가 없습니다."));
  saved = JSON.stringify(current());
  refresh();
}

async function load() {
  try {
    render(await getJSON("/api/settings/models"));
  } catch (e) {
    $("form").replaceChildren(el("p", "error-box", `설정을 불러오지 못했습니다: ${e.message}`));
    $("assistants").replaceChildren(el("li", "empty", "불러오지 못했습니다."));
  }
}

$("form").addEventListener("change", (e) => {
  if (!busy) $("msg").textContent = "";
  const row = e.target.dataset?.field === "engine" && rows.find((r) => r.key === e.target.dataset.key);
  if (row) for (const f of ["model", "effort"]) fill(row, f, $(`${row.key}-${f}`).value);   // 새 엔진 목록에 없으면 기본값 따름
  refresh();
});
$("form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (busy) return;                                    // 저장 중에 다시 누르거나 바꿔도 요청은 하나(늦게 온 응답이 새 선택을 덮지 않게)
  busy = true;
  refresh();
  $("msg").textContent = "저장하는 중…";
  let d;
  try {
    d = await postJSON("/api/settings/models", { features: current() });
  } catch (err) {
    $("msg").textContent = `저장하지 못했습니다: ${err.message}`;
    return;
  } finally {
    busy = false;
    refresh();
  }
  render(d);
  $("msg").textContent = "저장했습니다. 다음 호출부터 씁니다(튜터는 새 세션부터, 이어 하기는 처음 값, 주간 준비의 독해는 엔진을 따르지 않음).";
});
$("reset").addEventListener("click", () => {
  for (const r of rows) {
    $(`${r.key}-engine`).value = "";
    for (const f of ["model", "effort"]) fill(r, f, "");
  }
  refresh();
  $("msg").textContent = "모든 줄을 '기본값 따름'으로 바꿨습니다. 저장을 눌러야 적용됩니다.";
});
load();
