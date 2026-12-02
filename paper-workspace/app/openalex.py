"""바깥 학술 정보 조회의 공통 바탕: OpenAlex 클라이언트, 응답 캐시, 일일 예산 정지, 호출 기록, .env 키.

OpenAlex에는 DOI·제목·OpenAlex ID·학회 source ID·연도·검색어만 보낸다. 논문 본문·PDF·메모·대화·번역은
보내지 않는다. 이 컴퓨터 밖으로 나가는 새 경로는 OpenAlex(이 모듈)와 KCI(app/kci.py, 키가 있을 때만)뿐이다.

경계
  - 엔드포인트 고정: https://api.openalex.org 의 /works, /works/<W id>, /works/doi:<DOI>만 부른다(PATH_RE). 화면 요청 값으로 주소를
    만들지 않는다(임의 URL 프록시 없음, SSRF 방지). 리다이렉트는 따라가지 않는다(3xx는 실패).
  - 개인정보 없음: User-Agent는 "paper-workspace/0.1", mailto 같은 polite pool 매개변수를 넣지 않는다(params에 mailto·email이 있으면
    거절). 키 없이 동작하고, 자료 폴더 config/.env에 OPENALEX_API_KEY가 있으면 앱만 읽어 api_key로 붙인다(캐시 키·기록에는 넣지 않는다).
  - 캐시: web/related/cache/<sha256(경로+정렬한 매개변수)>.json, 유효 related_ttl_days일. 200·404만 둔다(실패는 두지 않아 다음에 다시
    시도). 시험 인스턴스는 data_dir가 달라 캐시·기록이 섞이지 않는다.
  - 상한: 화면 조회 1회 related_lookup_requests건(Budget), 이 서버 하루(UTC) related_daily_requests건, 요청 1건 related_timeout초,
    응답 8MiB. 바깥 요청은 서버 전체에서 한 번에 1건(0.2초 간격, 잠금 대기 30초 넘으면 503).
  - 일일 예산 정지: 응답 머리글 x-ratelimit-remaining-usd·x-ratelimit-reset(초)을 web/related/budget.json에 적고, 남은 값이
    related_min_budget_usd보다 낮으면 초기화 시각(UTC 자정)까지 바깥 요청을 보내지 않는다(캐시는 그대로 보인다). 429 daily_budget도 같다.
  - 실패는 RelatedError("조회 실패·오프라인: …")로 올린다. 호출 기록 web/related/calls.jsonl(시각·경로·매개변수(api_key 뺌)·상태·
    차감액·남은 예산·초. 1MiB 넘으면 .1로 넘김).
"""
import hashlib
import http.client
import json
import os
import sys
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .config import paper_os

BASE = "https://api.openalex.org"
USER_AGENT = "paper-workspace/0.1"            # 개인정보(이메일 등)를 넣지 않는다
MAX_BYTES = 8 * 1024 * 1024
GATE_WAIT = 30
MIN_INTERVAL = 0.2
LOG_MAX = 1024 * 1024
ENV_MAX = 64 * 1024
DOI_RE = re.compile(r"^10\.\d{4,9}/[^\s]{1,300}$")
W_RE = re.compile(r"^W\d{1,12}$")
PATH_RE = re.compile(r"^/works(?:/(?:W\d{1,12}|doi:10\.\d{4,9}/[^\s?#]{1,900}))?$")
FORBIDDEN_PARAMS = {"mailto", "email", "api_key"}   # 개인정보·키는 호출하는 쪽이 넣지 못한다(키는 이 모듈이 붙인다)
_gate = threading.Lock()
_last = [0.0]


class RelatedError(Exception):
    """화면에 보일 문구와 HTTP 상태."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


class BudgetStop(RelatedError):
    def __init__(self, message):
        super().__init__(message, 429)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # 3xx를 따라가지 않는다(HTTPError로 남음)
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def env_value(settings, name):
    """앱만 읽는 .env에서 name=값 한 줄. 없거나 읽지 못하면 None. 값은 기록·출력하지 않는다."""
    path = Path(settings.env_path)
    try:
        if paper_os.is_link(path) or not path.is_file() or path.stat().st_size > ENV_MAX:
            return None
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    for line in text.splitlines():
        k, sep, v = line.strip().partition("=")
        if sep and k.strip().removeprefix("export ").strip() == name:
            v = v.strip().strip('"').strip("'")
            return v or None
    return None


def http_get(url, timeout, max_bytes=MAX_BYTES, opener=None):
    """GET → (상태, 머리글 dict(소문자), 본문 bytes). 네트워크 오류는 RelatedError(오프라인). 리다이렉트는 따라가지 않는다."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json, application/xml"})
    try:
        with (opener or _opener).open(req, timeout=timeout) as r:
            body = r.read(max_bytes + 1)
            status, headers = r.status, r.headers
    except urllib.error.HTTPError as e:
        body = e.read(max_bytes + 1) if e.fp else b""
        status, headers = e.code, e.headers
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as e:   # DNS·연결·시간 초과·TLS·깨진 응답
        raise RelatedError(f"조회 실패·오프라인: {type(e).__name__}: {str(getattr(e, 'reason', e))[:200]}", 502)
    if len(body) > max_bytes:
        raise RelatedError("조회 실패: 응답이 너무 큽니다.", 502)
    return status, {k.lower(): v for k, v in (headers or {}).items()}, body


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _safe_dir(path):
    path = Path(path)
    if paper_os.is_link(path):
        raise RelatedError(f"{path.name} 폴더가 심볼릭 링크라 쓰지 않습니다.", 500)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_json(path, data):
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    paper_os.write_text(tmp, json.dumps(data, ensure_ascii=False))
    paper_os.replace(tmp, path)


class Budget:
    """화면 조회 1회가 보낼 수 있는 바깥 요청 수(캐시 적중은 세지 않음)."""

    def __init__(self, left):
        self.left, self.sent, self.cost = left, 0, 0.0
        self.offline = None                       # 네트워크 실패 사유. 있으면 같은 조회의 나머지 요청은 보내지 않는다


class Client:
    """OpenAlex 조회. get(path, params, budget, offline=False) → (상태 200|404, JSON 또는 None)."""

    def __init__(self, settings, http=None, now=time.time):
        self.settings, self.http, self.now = settings, http or http_get, now   # 시험은 모듈의 http_get을 바꿔 끼운다
        self.dir = Path(settings.related_dir)

    # ── 캐시 ──
    @staticmethod
    def cache_key(path, params):
        items = sorted((str(k), str(v)) for k, v in (params or {}).items())
        return hashlib.sha256(json.dumps([path, items], ensure_ascii=False).encode("utf-8")).hexdigest()

    def _cache_path(self, key):
        return self.dir / "cache" / f"{key}.json"

    def cached(self, path, params):
        p = self._cache_path(self.cache_key(path, params))
        try:
            if paper_os.is_link(p):
                return None
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(d, dict) or d.get("status") not in (200, 404) or not isinstance(d.get("at"), (int, float)):
            return None
        if self.now() - d["at"] > self.settings.related_ttl_days * 86400:
            return None
        return d

    # ── 예산 ──
    def budget_state(self):
        try:
            d = json.loads((self.dir / "budget.json").read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def budget_view(self):
        """화면용: 남은 일일 예산·초기화 시각·오늘 요청 수·정지 여부(이유). 키 값은 넣지 않고 있음/없음만."""
        st, now = self.budget_state(), self.now()
        stop = self._stop_reason(st, now)
        return {"remaining_usd": st.get("remaining_usd"), "reset_at": st.get("reset_at"),
                "requests_today": st.get("requests", 0) if st.get("date") == self._today(now) else 0,
                "daily_requests": self.settings.related_daily_requests, "min_budget_usd": self.settings.related_min_budget_usd,
                "stopped": stop, "api_key": bool(env_value(self.settings, "OPENALEX_API_KEY"))}

    @staticmethod
    def _today(now):
        return datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d")

    def _stop_reason(self, st, now):
        if st.get("date") == self._today(now) and st.get("requests", 0) >= self.settings.related_daily_requests:
            return f"이 서버의 오늘(UTC) OpenAlex 요청 상한 {self.settings.related_daily_requests}건에 닿았습니다."
        rem, reset = _num(st.get("remaining_usd")), _num(st.get("reset_at"))
        if rem is not None and rem < self.settings.related_min_budget_usd and (reset is None or now < reset):
            when = datetime.fromtimestamp(reset).strftime("%m.%d. %H:%M") if reset else "UTC 자정"
            return (f"OpenAlex 남은 일일 예산이 ${rem:.4f}로 기준(${self.settings.related_min_budget_usd})보다 낮아 조회를 멈췄습니다."
                    f" {when}(초기화) 뒤에 다시 하세요. 캐시된 결과는 볼 수 있습니다.")
        return None

    def _record(self, st, headers, now):
        st = dict(st)
        if st.get("date") != self._today(now):
            st["date"], st["requests"] = self._today(now), 0
        st["requests"] = st.get("requests", 0) + 1
        rem, reset = _num(headers.get("x-ratelimit-remaining-usd")), _num(headers.get("x-ratelimit-reset"))
        if rem is not None:                       # 초기화 머리글이 없으면 다음 UTC 자정(정지가 영원히 풀리지 않는 일을 막음)
            st["remaining_usd"] = rem
            st["reset_at"] = now + reset if reset is not None else (now // 86400 + 1) * 86400
        st["updated"] = datetime.fromtimestamp(now).isoformat(timespec="seconds")
        _write_json(self.dir / "budget.json", st)
        return st

    def _log(self, rec):
        path = self.dir / "calls.jsonl"
        try:
            if path.exists() and path.stat().st_size > LOG_MAX:
                paper_os.replace(path, path.with_name("calls.jsonl.1"))
            with paper_os.open_text(path, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:                       # 기록 실패로 조회를 막지는 않는다(서버 출력에 남김)
            print(f"주의: OpenAlex 호출 기록을 쓰지 못했습니다: {e}", file=sys.stderr, flush=True)

    # ── 조회 ──
    def get(self, path, params, budget, offline=False):
        if not PATH_RE.fullmatch(path) or FORBIDDEN_PARAMS & {str(k).lower() for k in (params or {})}:
            raise RelatedError("허용되지 않은 OpenAlex 요청입니다.", 500)
        hit = self.cached(path, params)
        if hit:
            return hit["status"], hit.get("body")
        if offline:
            return None, None
        if budget.offline:
            raise RelatedError(f"조회 실패·오프라인: 앞 요청이 실패해 나머지는 보내지 않았습니다({budget.offline[:120]})", 502)
        if budget.left <= 0:
            raise RelatedError(f"조회 1회 요청 상한({self.settings.related_lookup_requests}건)에 닿아 나머지는 조회하지 않았습니다.", 429)
        if not _gate.acquire(timeout=GATE_WAIT):
            raise RelatedError("다른 OpenAlex 조회가 진행 중입니다. 잠시 뒤 다시 하세요.", 503)
        try:
            return self._fetch(path, params, budget)
        except OSError as e:                         # web/related에 쓰지 못함(예산 기록을 못 남기면 더 보내지 않는다)
            raise RelatedError(f"연관 논문 기록 폴더(web/related)에 쓰지 못했습니다: {type(e).__name__}", 500)
        finally:
            _gate.release()

    def _fetch(self, path, params, budget):
        _safe_dir(self.dir)
        _safe_dir(self.dir / "cache")
        hit = self.cached(path, params)          # 기다리는 동안 다른 요청이 같은 것을 받았으면 그것을 쓴다
        if hit:
            return hit["status"], hit.get("body")
        st = self.budget_state()
        stop = self._stop_reason(st, self.now())
        if stop:
            raise BudgetStop(stop)
        wait = MIN_INTERVAL - (time.monotonic() - _last[0])
        if wait > 0:
            time.sleep(wait)
        q = dict(params or {})
        key = env_value(self.settings, "OPENALEX_API_KEY")
        if key:
            q["api_key"] = key
        url = BASE + urllib.parse.quote(path, safe="/:") + ("?" + urllib.parse.urlencode(q) if q else "")
        t0 = time.monotonic()
        try:
            status, headers, body = self.http(url, self.settings.related_timeout)
        except RelatedError as e:                    # 오프라인·시간 초과도 보낸 요청으로 센다(상한이 무력해지지 않게)
            budget.left -= 1
            budget.sent += 1
            budget.offline = str(e)
            now = self.now()
            st = self._record(st, {}, now)
            self._log({"at": datetime.fromtimestamp(now).isoformat(timespec="seconds"), "path": path,
                       "params": dict(params or {}), "status": "error", "error": str(e)[:300],
                       "remaining_usd": st.get("remaining_usd"), "seconds": round(time.monotonic() - t0, 3)})
            raise
        finally:
            _last[0] = time.monotonic()
        budget.left -= 1
        budget.sent += 1
        now = self.now()
        st = self._record(st, headers, now)
        cost = _num(headers.get("x-ratelimit-cost-usd"))
        budget.cost += cost or 0.0
        self._log({"at": datetime.fromtimestamp(now).isoformat(timespec="seconds"), "path": path,
                   "params": {k: v for k, v in (params or {}).items()}, "status": status, "cost_usd": cost,
                   "remaining_usd": st.get("remaining_usd"), "seconds": round(time.monotonic() - t0, 3)})
        if status == 429:
            reason = ""
            try:
                reason = str(json.loads(body.decode("utf-8")).get("reason") or "")
            except (ValueError, UnicodeDecodeError, AttributeError):
                pass
            rem = _num(headers.get("x-ratelimit-remaining-usd"))
            if reason == "daily_budget" or (rem is not None and rem <= 0):
                st["remaining_usd"] = 0.0
                if st.get("reset_at") is None:
                    st["reset_at"] = now + 86400
                _write_json(self.dir / "budget.json", st)
                raise BudgetStop(self._stop_reason(st, now) or "OpenAlex 일일 예산을 다 썼습니다.")
            raise RelatedError("조회 실패: OpenAlex가 요청이 너무 잦다고 했습니다(429). 잠시 뒤 다시 하세요.", 429)
        if status not in (200, 404):
            raise RelatedError(f"조회 실패·오프라인: OpenAlex HTTP {status}", 502)
        data = None
        if status == 200:
            try:
                data = json.loads(body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise RelatedError("조회 실패: OpenAlex 응답이 JSON이 아닙니다.", 502)
            if not isinstance(data, dict):
                raise RelatedError("조회 실패: OpenAlex 응답 형식이 아닙니다.", 502)
        try:
            _write_json(self._cache_path(self.cache_key(path, params)), {"at": now, "status": status, "body": data})
        except OSError:
            pass                               # 캐시를 못 쓰면 다음에 다시 조회할 뿐 결과는 그대로 쓴다
        return status, data
