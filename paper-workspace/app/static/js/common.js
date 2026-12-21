// 공용 함수: 서버 호출(같은 출처만), 글자 이스케이프, 시각·상태 표시.

// LAN 모드에서 로그인 세션이 끝나면(401) 로그인 화면으로 보낸다(127.0.0.1에서는 401이 나오지 않는다).
function toLogin(res) {
  if (res.status === 401 && location.pathname !== "/login") {
    location.assign("/login?" + new URLSearchParams({ next: location.pathname + location.search }));
  }
}

export async function getJSON(url) {
  const res = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" });
  const body = await res.json().catch(() => ({}));
  toLogin(res);
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

// 쓰기 요청은 X-Paper-Workspace 머리글을 붙인다(서버가 이 머리글 없는 POST를 거절한다).
export async function postJSON(url, data) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Paper-Workspace": "1", Accept: "application/json" },
    body: JSON.stringify(data || {}),
  });
  const body = await res.json().catch(() => ({}));
  if (url !== "/api/logout") toLogin(res);
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

export async function postForm(url, form, opts = {}) {
  const res = await fetch(url, { method: "POST", headers: { "X-Paper-Workspace": "1" }, body: form, signal: opts.signal });
  const body = await res.json().catch(() => ({}));
  toLogin(res);
  if (!res.ok) throw new Error(body.error || `${res.status} ${res.statusText}`);
  return body;
}

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// "2026-11-24T23:55:04" → "2026.11.24. 23:55"
export function fmtTime(iso) {
  if (!iso) return "";
  const m = String(iso).match(/^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?/);
  if (!m) return String(iso);
  return `${m[1]}.${m[2]}.${m[3]}.` + (m[4] ? ` ${m[4]}:${m[5]}` : "");
}

export function elapsed(fromIso, toIso) {
  if (!fromIso) return "";
  const a = new Date(fromIso), b = toIso ? new Date(toIso) : new Date();
  const s = Math.max(0, Math.round((b - a) / 1000));
  return s < 60 ? `${s}초` : `${Math.floor(s / 60)}분 ${s % 60}초`;
}

const JOB_CLASS = { queued: "muted", running: "run", passed: "ok", failed: "bad", interrupted: "warn", cancelled: "muted" };
const JOB_LABEL = { queued: "대기", running: "실행 중", passed: "통과", failed: "실패", interrupted: "중단", cancelled: "취소" };

export function jobBadge(status) {
  const dot = status === "running" ? '<span class="dot"></span>' : "";
  return `<span class="badge ${JOB_CLASS[status] || ""}">${dot}${esc(JOB_LABEL[status] || status)}</span>`;
}

export const RUN_LABEL = { passed: "통과", failed: "실패", interrupted: "중단", running: "실행 중", created: "생성됨" };

// 해설 run 상태 배지(목록·보기 화면 공통)
export function runBadge(latest) {
  if (!latest) return '<span class="badge muted">없음</span>';
  const cls = latest.status === "passed" ? "ok" : latest.status === "running" ? "run" : latest.status === "failed" ? "bad" : "warn";
  return `<span class="badge ${cls}">${esc(RUN_LABEL[latest.status] || latest.status)}</span>`;
}

export const engineName = (e) => (e === "codex" ? "Codex" : e === "agy" ? "Gemini(agy)" : "Claude");
// Codex·agy는 금액을 알려 주지 않는다: 달러 임계값에 잡히지 않고 호출 수 상한만 걸린다(설정 화면 카드와 같은 말)
export const NO_COST = "비용 미확인 · 호출 수 상한만";
// 대화형 1회 호출의 도구 상태. agy는 도구를 끄지 못해 거부 규칙 + 출력 감사로 막는다(paper_run call_agy)
export const toolNote = (e) => (e === "agy" ? "도구 거부 규칙·출력 감사" : "도구 없음");
export const costNote = (e) => (e === "codex" ? ` Codex: ${NO_COST}.` : e === "agy" ? ` Gemini(agy): ${NO_COST}, 답한 모델 미확인.` : "");

export const STAGE_LABEL = { extract: "전처리", explain: "해설 생성·점검", finalize: "저장" };
