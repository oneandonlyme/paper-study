// AI 모델·강도 설정 화면. 서버가 준 줄(엔진·허용 목록·고른 값·기본값)로 선택 상자를 만들고, 저장은 POST /api/settings/models.
// 글은 모두 textContent로 넣는다(HTML로 해석하지 않음). 값은 서버가 허용 목록으로 다시 검사한다.
import { getJSON, postJSON } from "./common.js";

const $ = (id) => document.getElementById(id);
const ENGINE = { claude: "Claude", codex: "Codex" };
const COSTLY_NOTE = "비용이 큽니다(Fable은 Opus의 약 2배 단가). 번역은 run 확인 비용 $10에서 멈출 수 있고, 독해는 달러 상한이 없습니다.";
let rows = [], costly = [], saved = "", broken = false, busy = false;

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
  const def = row.default[field];
  s.append(new Option(`기본값 따름 (${def || "넘기지 않음 · CLI 기본"})`, ""));
  for (const v of field === "model" ? row.models : row.efforts) s.append(new Option(v, v));
  s.value = row[field] || "";
  wrap.append(s);
  return wrap;
}

function card(row) {
  const c = el("fieldset", "set-card");
  c.dataset.key = row.key;
  const head = el("legend", "set-head");
  head.append(el("strong", null, row.name), el("span", "badge", ENGINE[row.engine] || row.engine));
  c.append(head, el("p", "small muted set-what", row.what), el("p", "small set-cap", `상한: ${row.cap}`));
  const fields = el("div", "set-fields");
  fields.append(select(row, "model", "모델"), select(row, "effort", row.engine === "codex" ? "추론 강도" : "추론 강도(Claude)"));
  c.append(fields);
  const warn = el("p", "small set-costly", COSTLY_NOTE);
  warn.setAttribute("role", "status");
  warn.hidden = true;
  c.append(warn);
  return c;
}

function current() {
  const out = {};
  for (const r of rows) {
    const m = $(`${r.key}-model`).value || null, e = $(`${r.key}-effort`).value || null;
    if (m || e) out[r.key] = { model: m, effort: e };
  }
  return out;
}

function refresh() {
  for (const c of document.querySelectorAll(".set-card")) {
    c.disabled = busy;                                 // 저장 중에는 고를 수 없다(응답으로 화면을 다시 그린다)
    const pick = [...c.querySelectorAll("select")].map((s) => s.value);
    c.querySelector(".set-costly").hidden = !pick.some((v) => costly.includes(v));
  }
  const now = JSON.stringify(current());
  $("save").disabled = busy || broken || now === saved;
  $("reset").disabled = busy || broken || now === "{}";
}

function render(d) {
  rows = d.rows || [];
  costly = d.costly || [];
  broken = Boolean(d.broken);
  const form = $("form");
  form.replaceChildren(...rows.map(card));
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

$("form").addEventListener("change", () => {
  if (!busy) $("msg").textContent = "";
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
  $("msg").textContent = "저장했습니다. 다음 호출부터 씁니다(튜터는 새 세션부터, 이어 하기는 처음 값).";
});
$("reset").addEventListener("click", () => {
  for (const s of document.querySelectorAll(".set-card select")) s.value = "";
  refresh();
  $("msg").textContent = "모든 줄을 '기본값 따름'으로 바꿨습니다. 저장을 눌러야 적용됩니다.";
});
load();
