"""공개 PDF를 papers/<citekey>.pdf로 내려받는다. 한 편은 register_paper.py(관심 논문 추가)가 fetch로 부르고,
등록부의 pdf_url이 있는 항목 전체는 직접 실행한다(수집 선택 기능: 수집 설정 config/sources/*.yaml이 없으면 꺼져 있다. 단건 fetch에는 이 조건이 없다).

요청 간격 1초(robots.txt에 Crawl-delay가 있으면 그 값). 이미 있는 파일은 건너뛴다.
robots.txt 판정(RFC 9309): `*`는 임의 문자열, 패턴 끝의 `$`는 경로 끝 고정, 일치하는 규칙 가운데
  가장 긴 패턴을 따르고 Allow·Disallow 길이가 같으면 Allow. 같은 이름의 그룹이 여러 개면 합친다.
  이 스크립트(USER_AGENT), Claude-User, 일반 봇(`*`) 세 기준 모두에 허용된 주소만 받는다.
  robots.txt가 401·403·5xx이면 전부 불허, 그 밖의 오류(404 등)이면 전부 허용.
리다이렉트는 자동으로 따라가지 않는다(get_following): 단계마다 그 주소의 robots.txt·Crawl-delay를 확인한 뒤 요청하고,
  불허면 그 단계에서 멈춘다(그 주소로는 요청하지 않음). 최대 5단계. 거친 주소는 결과의 hops에 남긴다.
응답이 PDF가 아니면(%PDF 헤더 없음) 저장하지 않고 failed로 기록한다.
결과는 records/_logs/fetch-<YYYYMMDD-HHMMSS>.json에 남긴다(write_log).

실행: .venv/bin/python paper-pipeline/scripts/fetch_pdf.py [--limit N] [--only <citekey>]
"""
import argparse
import datetime
import json
import re
import sys
import time
from urllib.parse import quote, urljoin, urlsplit

import requests

from common import CACHE, PAPERS, REGISTRY, USER_AGENT, paper_os

HEADERS = {"User-Agent": USER_AGENT}
AGENTS = (USER_AGENT, "Claude-User", "*")   # Claude가 사용자 대신 실행하므로 Claude-User와 일반 봇 규칙도 지킨다
LOGS = CACHE / "_logs"
_robots = {}


def _token(agent):
    """User-agent 값 → 비교용 이름(앞쪽의 글자·'-'·'_'만, 소문자). 'paper-pipeline/0.1' → 'paper-pipeline'."""
    agent = agent.strip()
    return "*" if agent == "*" else re.match(r"[A-Za-z_-]*", agent).group(0).lower()


def _enc(s):
    """비교 전 ASCII 밖 글자만 퍼센트 인코딩한다(이미 인코딩된 %XX는 그대로)."""
    return quote(s, safe="".join(chr(c) for c in range(33, 127)))


class Robots:
    """robots.txt 한 개(RFC 9309 판정)."""

    def __init__(self, lines):
        self.groups = []                          # [(이름 집합, [(allow, 패턴)], crawl_delay)]
        agents, rules, delay, in_rules = [], [], None, False
        for line in lines:
            key, sep, value = line.split("#", 1)[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if not sep:
                continue
            if key == "user-agent":
                if in_rules:                      # 규칙 뒤의 user-agent 줄은 새 그룹
                    self.groups.append((set(agents), rules, delay))
                    agents, rules, delay, in_rules = [], [], None, False
                agents.append(_token(value))
            elif key in ("allow", "disallow", "crawl-delay"):
                in_rules = True
                if key == "crawl-delay":
                    try:
                        delay = float(value)
                    except ValueError:
                        pass
                elif value:                       # 빈 Disallow는 규칙이 아니다
                    rules.append((key == "allow", _enc(value)))
        if agents:
            self.groups.append((set(agents), rules, delay))

    def _groups(self, agent):
        """agent 이름의 그룹(여러 개면 모두). 없으면 `*` 그룹."""
        t = _token(agent)
        return [g for g in self.groups if t in g[0]] or [g for g in self.groups if "*" in g[0]]

    def can_fetch(self, agent, url):
        parts = urlsplit(url)
        path = _enc((parts.path or "/") + ("?" + parts.query if parts.query else ""))
        best = None                               # (패턴 길이, allow): 길이가 같으면 allow(True)가 이긴다
        for _, rules, _ in self._groups(agent):
            for allow, pat in rules:
                end = pat.endswith("$")
                rx = ".*".join(re.escape(p) for p in (pat[:-1] if end else pat).split("*"))
                if re.match(rx + (r"\Z" if end else ""), path, re.S):
                    best = max(best or (len(pat), allow), (len(pat), allow))
        return best is None or best[1]

    def crawl_delay(self, agent):
        return max((g[2] for g in self._groups(agent) if g[2] is not None), default=None)


def _host(url):
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def allowed(url):
    """robots.txt 확인(호스트별 1회 조회). AGENTS 모두에게 허용된 주소만 받는다."""
    host = _host(url)
    if host not in _robots:
        time.sleep(1)
        r = requests.get(host + "/robots.txt", headers=HEADERS, timeout=30)
        if r.status_code in (401, 403) or r.status_code >= 500:
            _robots[host] = Robots(["User-agent: *", "Disallow: /"])
        else:
            _robots[host] = Robots(r.text.splitlines() if r.status_code == 200 else [])
    return all(_robots[host].can_fetch(a, url) for a in AGENTS)


def crawl_delay(url):
    """robots.txt의 Crawl-delay(AGENTS 중 가장 긴 값, 없으면 1초, 최소 1초)."""
    return max([1] + [d for a in AGENTS if (d := _robots[_host(url)].crawl_delay(a)) is not None])


MAX_REDIRECTS = 5
REDIRECT_CODES = (301, 302, 303, 307, 308)


def get_following(url, method="GET", timeout=60):
    """robots.txt·Crawl-delay를 단계마다 확인하며 리다이렉트를 손으로 따라간다.
    → (응답 또는 None, hops [{url, robots, status}], 멈춘 사유 또는 None). 불허 주소에는 요청하지 않는다."""
    hops = []
    for _ in range(MAX_REDIRECTS + 1):
        if not allowed(url):
            hops.append({"url": url, "robots": "불허", "status": None})
            return None, hops, f"robots.txt 불허({'리다이렉트 ' + str(len(hops) - 1) + '단계' if len(hops) > 1 else '처음 주소'})"
        time.sleep(crawl_delay(url))
        r = requests.request(method, url, headers=HEADERS, timeout=timeout, allow_redirects=False)
        hops.append({"url": url, "robots": "허용", "status": r.status_code})
        if r.status_code in REDIRECT_CODES and r.headers.get("Location"):
            url = urljoin(url, r.headers["Location"])
            continue
        return r, hops, None
    return None, hops, f"리다이렉트 {MAX_REDIRECTS}단계 초과"


def fetch(paper, papers_dir=PAPERS):
    dest = papers_dir / f"{paper['citekey']}.pdf"
    if dest.exists():
        return {"citekey": paper["citekey"], "status": "skipped", "path": str(dest)}
    url = paper["pdf_url"]
    try:
        r, hops, stop = get_following(url)
    except requests.RequestException as e:
        return {"citekey": paper["citekey"], "status": "failed", "url": url, "reason": str(e)}
    if stop:
        return {"citekey": paper["citekey"], "status": "failed", "url": url, "reason": stop, "hops": hops}
    if r.status_code != 200 or not r.content.startswith(b"%PDF"):
        reason = f"HTTP {r.status_code}" if r.status_code != 200 else "PDF 아님(%PDF 헤더 없음)"
        return {"citekey": paper["citekey"], "status": "failed", "url": url, "reason": reason, "hops": hops}
    paper_os.write_bytes(dest, r.content)
    return {"citekey": paper["citekey"], "status": "downloaded", "path": str(dest), "bytes": len(r.content), "hops": hops}


def write_log(report, logs_dir=LOGS, now=None):
    """report를 logs_dir/fetch-<YYYYMMDD-HHMMSS>.json에 저장하고 경로를 돌려준다."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    path = logs_dir / f"fetch-{(now or datetime.datetime.now()):%Y%m%d-%H%M%S}.json"
    paper_os.write_text(path, json.dumps(report, ensure_ascii=False, indent=2))
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--limit", type=int, help="내려받기 시도 건수 상한(건너뛴 것은 세지 않는다)")
    ap.add_argument("--only", help="이 citekey만")
    args = ap.parse_args(argv)
    from sources.lab_pages import Off, require_on        # 직접 실행은 수집 선택 기능(수집 설정이 없으면 읽지도 쓰지도 않는다)
    try:
        require_on()
    except Off as e:
        print(e, file=sys.stderr)
        return 1
    papers = [p for p in json.loads(REGISTRY.read_text(encoding="utf-8"))["papers"] if p.get("pdf_url")]
    if args.only:
        papers = [p for p in papers if p["citekey"] == args.only]
    results, tried = [], 0
    for p in papers:
        if args.limit is not None and tried >= args.limit:
            break
        res = fetch(p)
        tried += res["status"] != "skipped"
        results.append(res)
    summary = {s: sum(r["status"] == s for r in results) for s in ("downloaded", "skipped", "failed")}
    report = {"summary": summary, "results": results}
    write_log(report, LOGS)
    json.dump(report, sys.stdout, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
