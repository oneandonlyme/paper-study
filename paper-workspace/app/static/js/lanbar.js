// 위 막대의 LAN 표시. 서버가 LAN 모드일 때만 무언가를 보인다. DOM은 textContent·createElement로만 만든다.
//  - LAN에서 로그인해 연 화면: "LAN 접속(HTTP)" 표시와 "로그아웃" 단추(Tailscale 주소로 열었으면 "Tailscale 접속")
//  - 휴대폰 막대: 표시 전체와 로그아웃은 ⋯ 안(data-more, js/more.js)에 두고 ⋯ 단추에 짧은 배지(HTTP·Tailscale·LAN)를 남긴다
//  - 이 컴퓨터(127.0.0.1)에서 연 화면: "LAN 모드 켜짐 · 주소(들)" 표시(지금 같은 Wi-Fi·Tailscale에 열려 있음을 알린다)
import { getJSON, postJSON } from "./common.js";

async function init() {
  const bar = document.querySelector(".topbar");
  if (!bar) return;
  let h;
  try {
    h = await getJSON("/api/health");
  } catch {
    return;
  }
  if (!h.lan) return;
  const local = document.querySelector(".local-badge");          // 목록 화면의 "127.0.0.1 전용" 문구를 LAN 모드에 맞게
  const open = h.tailscale_url ? "127.0.0.1 + LAN·Tailscale(로그인 필요)" : "127.0.0.1 + LAN(로그인 필요)";
  if (local) local.textContent = local.textContent.replace("127.0.0.1 전용", open);
  const badge = document.createElement("span");
  badge.className = "lan-badge";
  badge.dataset.more = "";
  if (h.via_lan) {
    badge.textContent = h.via_tailscale ? "Tailscale 접속" : "LAN 접속 · HTTP(암호화 없음)";
    badge.title = h.via_tailscale ? "주소는 HTTP지만 기기 사이는 Tailscale 터널 안에서 암호화됩니다."
      : "같은 Wi-Fi에서는 내용이 도청될 수 있습니다. 신뢰하는 집 네트워크에서만 쓰세요.";
    const out = document.createElement("button");
    out.type = "button";
    out.className = "btn small";
    out.dataset.more = "";
    out.textContent = "로그아웃";
    out.addEventListener("click", async () => {
      out.disabled = true;
      try {
        await postJSON("/api/logout", {});
      } catch {
        // 이미 끝난 세션이어도 로그인 화면으로 간다
      }
      location.replace("/login");
    });
    bar.append(badge, out);
    shortBadge(h.via_tailscale ? "Tailscale" : "HTTP", badge.textContent);
  } else {
    badge.textContent = `LAN 모드 켜짐 · ${[h.lan_url, h.tailscale_url].filter(Boolean).join(" · ")}`;
    badge.title = `${h.tailscale_url ? "같은 Wi-Fi와 Tailscale의" : "같은 Wi-Fi의"} 기기가 비밀번호로 접속할 수 있습니다. `
      + "끄려면 서버를 Ctrl-C로 끄고 ./run.sh(옵션 없음)로 다시 켜세요.";
    bar.append(badge);
    shortBadge("LAN", badge.textContent);
  }
}

function shortBadge(text, full) {
  const more = document.getElementById("moreBtn");
  if (!more) return;
  const s = document.createElement("span");
  s.className = "more-badge";
  s.textContent = text;
  more.append(s);
  more.setAttribute("aria-label", `더보기 · ${full}`);
  more.hidden = false;                                           // 목록 화면은 LAN 표시가 있을 때만 ⋯가 있다
}

init();
