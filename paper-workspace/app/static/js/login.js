// LAN 로그인 화면. 비밀번호는 이 스크립트가 서버(같은 출처)에만 보낸다. 글자는 textContent로만 넣는다.

const form = document.getElementById("loginForm");
const pw = document.getElementById("pw");
const msg = document.getElementById("msg");
const submit = document.getElementById("submit");
document.addEventListener("touchstart", () => {}, { passive: true });   // iOS Safari는 touch 처리기가 있어야 :active를 건다

// 로그인 뒤 갈 곳: 같은 서버의 경로만("/"로 시작하고 "//"·"/\"는 아님). 그 밖은 목록으로.
function nextPath() {
  const n = new URLSearchParams(location.search).get("next") || "/";
  return /^\/(?![\/\\])/.test(n) ? n : "/";
}

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  submit.disabled = true;
  msg.textContent = "확인 중…";
  try {
    const res = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Paper-Workspace": "1", Accept: "application/json" },
      body: JSON.stringify({ password: pw.value }),
      credentials: "same-origin",
      cache: "no-store",
    });
    const body = await res.json().catch(() => ({}));
    if (res.ok) {
      pw.value = "";
      msg.textContent = "로그인했습니다.";
      location.replace(nextPath());
      return;
    }
    msg.textContent = body.error || `로그인하지 못했습니다(${res.status}).`;
    pw.select();
  } catch (e) {
    msg.textContent = `서버에 닿지 못했습니다: ${e.message}`;
  } finally {
    submit.disabled = false;
  }
});
