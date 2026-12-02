"""연관 논문 탭 시험: OpenAlex 클라이언트(캐시·예산 정지·실패·고정 엔드포인트·리다이렉트·개인정보 없음), 탑티어 대조,
내 라이브러리 표시, RQ 점수, 탐색, KCI(모의 XML), 관심 논문 추가(가짜 paper_run), 마인드맵 연관 가지,
요청 경계·LAN 로그인, 화면 스크립트(XSS·링크 스킴). 바깥 호출은 모두 모의 응답이다(진짜 OpenAlex·KCI·paper-pipeline을 부르지 않는다)."""
import http.server
import json
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import unittest
import urllib.parse
from pathlib import Path

import helpers
import paper_paths
from app import kci, openalex, related
from app import lan as lanmod
from app.config import PROJECT
from app.server import create_app

STATIC = PROJECT / "app" / "static"
REAL_HTTP_GET = openalex.http_get                                              # 시험마다 모의 응답으로 바꾸기 전의 진짜 함수
CK = "dummy2022sample"
EVIL = '<img src=x onerror="window.__x=1"><script>window.__x=2</script>'
BASE = "http://127.0.0.1:8765"


def work(wid, title, year=2023, venue=None, sid=None, doi=None, cited=5, refs=(), rel=(), oa=None, abstract=None):
    w = {"id": f"https://openalex.org/{wid}", "doi": f"https://doi.org/{doi}" if doi else None, "display_name": title,
         "publication_year": year, "authorships": [{"author": {"display_name": "Ann Lee"}}, {"author": {"display_name": "Bo Kim"}}],
         "primary_location": {"source": {"id": f"https://openalex.org/{sid}", "display_name": venue}} if venue else None,
         "locations": [], "best_oa_location": {"pdf_url": oa} if oa else None, "open_access": {"oa_url": None},
         "cited_by_count": cited, "referenced_works": [f"https://openalex.org/{r}" for r in refs],
         "related_works": [f"https://openalex.org/{r}" for r in rel]}
    if abstract:
        w["abstract_inverted_index"] = {word: [i] for i, word in enumerate(abstract.split())}
    return w


ME = work("W100", "Invented Sample Title: Made Up Methods For Fictional Models", 2022, "arXiv", "S1", "10.48550/arxiv.2205.99998",
          refs=("W2", "W3"), rel=("W4",))
WORKS = {
    "W2": work("W2", EVIL, 2021, "2021 IEEE Symposium on Security and Privacy (SP)", "S9999", oa="javascript:alert(1)"),
    "W3": work("W3", "Fictional Methods for Imaginary Data [FAKE]", 2020, "NeurIPS", "S5", doi="10.5555/fake.0000001", cited=900),
    "W4": work("W4", "[FAKE] A Pretend Study of Sample Topics", 2023, "Proceedings of the 16th ACM Workshop on "
               "Artificial Intelligence and Security", "S6", oa="https://arxiv.org/pdf/2401.99997",
               abstract="sample class quiz spaced repetition"),
    "W5": work("W5", "Spaced repetition methods for sample classes", 2025, "Computers & Security", "S12529635", cited=12),
}


class FakeOpenAlex:
    """http_get 대역: 부른 주소를 남기고 경로·filter에 맞는 응답을 준다."""

    def __init__(self, remaining=0.09):
        self.urls, self.remaining, self.fail = [], remaining, {}

    def __call__(self, url, timeout, max_bytes=None):
        self.urls.append(url)
        u = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        for key, (status, body) in self.fail.items():
            if key in url:
                if status == "offline":
                    raise openalex.RelatedError("조회 실패·오프라인: URLError: no network", 502)
                return status, self.headers(0.0001), json.dumps(body).encode()
        self.remaining = round(self.remaining - 0.0001, 6)
        if u.path.startswith("/works/doi:"):
            doi = urllib.parse.unquote(u.path[len("/works/doi:"):])
            hit = ME if doi == "10.48550/arxiv.2205.99998" else None
            return (200 if hit else 404), self.headers(0), json.dumps(hit or {"error": "nf"}).encode()
        if u.path.startswith("/works/W"):
            w = WORKS.get(u.path.rsplit("/", 1)[1]) or (ME if u.path.endswith("W100") else None)
            return (200 if w else 404), self.headers(0), json.dumps(w or {}).encode()
        f = q.get("filter", "")
        if f.startswith("openalex:"):
            res = [WORKS[i] for i in f[len("openalex:"):].split("|") if i in WORKS]
        elif f.startswith("cites:"):
            res = [WORKS["W5"], WORKS["W3"]]
        elif f.startswith("title.search:"):
            res = [work("W7", "[FAKE] Another sample title", 2022), ME]
        elif f.startswith("primary_location.source.id:"):
            res = [WORKS["W5"]]
        else:
            res = []
        return 200, self.headers(0.001 if "search" in q or "title.search" in f else 0.0001), \
            json.dumps({"meta": {"count": len(res)}, "results": res}).encode()

    def headers(self, cost):
        return {"x-ratelimit-remaining-usd": str(self.remaining), "x-ratelimit-cost-usd": str(cost), "x-ratelimit-reset": "3600"}


class Base(unittest.TestCase):
    def setUp(self):
        self.env = helpers.Env()
        self.addCleanup(self.env.cleanup)
        self.env.add_pdf(CK)
        self.env.add_run("20261125-193319-dummy2022sample-explain", CK)        # 노트 title "Test Paper"
        self.env.write_registry([
            {"citekey": "mock2020fictional", "title": "Fictional Methods for Imaginary Data [FAKE]", "doi": "10.5555/fake.0000001",
             "authors": ["Tom Mock"], "year": 2020},
            {"citekey": CK, "title": "Invented Sample Title: Made Up Methods For Fictional Models", "doi": None,
             "arxiv": "2205.99998", "authors": ["Fábio Sample"], "year": 2022},
        ])
        self.fake = FakeOpenAlex()
        old = openalex.http_get, openalex.MIN_INTERVAL
        openalex.http_get, openalex.MIN_INTERVAL = self.fake, 0
        self.addCleanup(lambda: (setattr(openalex, "http_get", old[0]), setattr(openalex, "MIN_INTERVAL", old[1])))
        venues = self.env.root / "test-venues.yaml"
        venues.write_text((paper_paths.EXAMPLES / "venues.yaml").read_text("utf-8").replace("{term: machine learning, weight: 2}", "{term: spaced repetition, weight: 3}"), encoding="utf-8")
        self.settings = self.env.settings(env_file=self.env.root / ".env", pipeline_python=Path(sys.executable), venues_file=venues)

    def client(self, lan=None):
        return create_app(self.settings, lan=lan).test_client()

    def post(self, c, path, body=None, headers=None, base=BASE):
        h = {"X-Paper-Workspace": "1", "Origin": base} if headers is None else headers
        return c.post(path, headers=h, base_url=base, json=body or {})


class ClientTest(Base):
    def test_cache_avoids_repeat_and_logs_without_key(self):
        (self.env.root / ".env").write_text("OTHER=1\nOPENALEX_API_KEY=sekret-123\n", encoding="utf-8")
        cl = openalex.Client(self.settings)
        b = openalex.Budget(6)
        self.assertEqual(cl.get("/works/W3", {"select": "id"}, b)[0], 200)
        self.assertEqual(cl.get("/works/W3", {"select": "id"}, b)[0], 200)        # 캐시
        self.assertEqual(len(self.fake.urls), 1)
        self.assertIn("api_key=sekret-123", self.fake.urls[0])                    # 앱만 .env에서 읽어 붙인다
        stored = "".join(p.read_text("utf-8") for p in (self.settings.related_dir).rglob("*") if p.is_file())
        self.assertNotIn("sekret-123", stored)                                    # 캐시·기록·예산 파일에 키 없음
        log = [json.loads(x) for x in (self.settings.related_dir / "calls.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual(len(log), 1)
        self.assertEqual(log[0]["path"], "/works/W3")
        self.assertIsNotNone(log[0]["remaining_usd"])
        self.assertEqual(cl.get("/works/W3", {"select": "id"}, b, offline=True)[0], 200)
        self.assertEqual(cl.get("/works/W2", {"select": "id"}, b, offline=True), (None, None))   # 캐시만: 바깥 요청 없음
        self.assertEqual(len(self.fake.urls), 1)

    def test_cache_expires_after_ttl(self):
        t = [1000.0]
        cl = openalex.Client(self.settings, now=lambda: t[0])
        cl.get("/works/W3", {}, openalex.Budget(6))
        t[0] += self.settings.related_ttl_days * 86400 + 1
        cl.get("/works/W3", {}, openalex.Budget(6))
        self.assertEqual(len(self.fake.urls), 2)

    def test_budget_stop_when_remaining_low_until_reset(self):
        t = [1000.0]
        cl = openalex.Client(self.settings, now=lambda: t[0])
        self.fake.remaining = 0.0095                                               # 다음 응답이 기준($0.01) 밑
        cl.get("/works/W3", {}, openalex.Budget(6))
        with self.assertRaises(openalex.BudgetStop) as cm:
            cl.get("/works/W2", {}, openalex.Budget(6))
        self.assertEqual(cm.exception.status, 429)
        self.assertIn("남은 일일 예산", str(cm.exception))
        self.assertEqual(len(self.fake.urls), 1)                                  # 정지 중에는 보내지 않는다
        self.assertEqual(cl.get("/works/W3", {}, openalex.Budget(6))[0], 200)     # 캐시는 그대로
        self.assertTrue(cl.budget_view()["stopped"])
        t[0] += 3601                                                               # 초기화(x-ratelimit-reset) 뒤
        self.fake.remaining = 0.09
        self.assertEqual(cl.get("/works/W2", {}, openalex.Budget(6))[0], 200)

    def test_daily_budget_429_and_local_caps(self):
        cl = openalex.Client(self.settings)
        self.fake.fail["/works/W2"] = (429, {"reason": "daily_budget"})
        with self.assertRaises(openalex.BudgetStop):
            cl.get("/works/W2", {}, openalex.Budget(6))
        self.assertEqual(cl.budget_state()["remaining_usd"], 0.0)
        with self.assertRaises(openalex.BudgetStop):
            cl.get("/works/W3", {}, openalex.Budget(6))
        self.assertEqual(len(self.fake.urls), 1)
        # 조회 1회 상한·하루 상한
        s2 = self.env.settings(env_file=self.env.root / ".env", data_dir=self.env.root / "d2", related_daily_requests=2)
        cl2 = openalex.Client(s2)
        b = openalex.Budget(1)
        cl2.get("/works/W3", {}, b)
        with self.assertRaises(openalex.RelatedError) as cm:
            cl2.get("/works/W4", {}, b)
        self.assertIn("조회 1회 요청 상한", str(cm.exception))
        cl2.get("/works/W4", {}, openalex.Budget(5))
        with self.assertRaises(openalex.BudgetStop) as cm:
            cl2.get("/works/W5", {}, openalex.Budget(5))
        self.assertIn("요청 상한 2건", str(cm.exception))

    def test_fixed_endpoint_and_no_personal_params(self):
        cl = openalex.Client(self.settings)
        for path in ("https://evil.example/x", "/authors/A1", "/works/../x", "//evil.example/works", "/works?x=1"):
            with self.subTest(path=path), self.assertRaises(openalex.RelatedError):
                cl.get(path, {}, openalex.Budget(6))
        for p in ({"mailto": "me@example.com"}, {"email": "x"}, {"api_key": "k"}):
            with self.subTest(params=p), self.assertRaises(openalex.RelatedError):
                cl.get("/works", p, openalex.Budget(6))
        self.assertEqual(self.fake.urls, [])
        self.assertNotIn("@", openalex.USER_AGENT)
        src = (PROJECT / "app" / "openalex.py").read_text("utf-8") + (PROJECT / "app" / "related.py").read_text("utf-8")
        self.assertNotIn('"mailto"' + ":", src)

    def test_redirect_is_not_followed(self):
        """실제 소켓: 302를 주는 127.0.0.1 서버 → http_get은 따라가지 않고 302를 돌려준다(다른 주소로 새지 않음)."""
        hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                self.send_response(302)
                self.send_header("Location", "/secret")
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = socketserver.TCPServer(("127.0.0.1", 0), H)                       # HTTPServer는 이름 조회로 수십 초 걸린다
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        status, _, _ = REAL_HTTP_GET(f"http://127.0.0.1:{srv.server_address[1]}/works", 5)
        self.assertEqual(status, 302)
        self.assertEqual(hits, ["/works"])

    def test_offline_error_message(self):
        with self.assertRaises(openalex.RelatedError) as cm:
            REAL_HTTP_GET("http://127.0.0.1:9/works", 2)                         # 닫힌 포트
        self.assertIn("조회 실패·오프라인", str(cm.exception))


class RelatedLogicTest(Base):
    def test_lookup_three_lists_tier_library_rq_and_link_scheme(self):
        d = related.lookup(self.settings, CK)
        self.assertTrue(d["found"])
        self.assertEqual(d["matched_by"], "arxiv")
        refs = {x["id"]: x for x in d["lists"]["references"]["items"]}
        self.assertEqual(refs["W2"]["title"], EVIL)                               # 글 그대로(화면이 textContent로)
        self.assertIsNone(refs["W2"]["oa_url"])                                   # javascript: 링크는 버림
        self.assertEqual(refs["W2"]["tier"]["id"], "sp")                          # 이름 대조
        self.assertEqual(refs["W2"]["tier"]["by"], "name")
        self.assertEqual(refs["W3"]["library"]["citekey"], "mock2020fictional")   # 등록부 DOI 대조
        cited = d["lists"]["cited_by"]["items"]
        self.assertEqual(cited[0]["tier"], {"id": "cose", "name": "Computers & Security", "badge": "Q1 저널", "by": "id"})
        rel = d["lists"]["related"]["items"][0]
        self.assertEqual(rel["oa_url"], "https://arxiv.org/pdf/2401.99997")
        self.assertIsNone(rel["tier"])                                            # ACM 워크숍은 CCS가 아님
        self.assertGreater(rel["rq_score"], 0)
        self.assertIn("spaced repetition", rel["rq_terms"])
        sent = len(self.fake.urls)
        self.assertLessEqual(sent, self.settings.related_lookup_requests)
        self.assertTrue(all(u.startswith("https://api.openalex.org/works") for u in self.fake.urls))
        related.lookup(self.settings, CK)                                          # 다시 열면 모두 캐시
        self.assertEqual(len(self.fake.urls), sent)
        self.assertTrue(any("cites%3AW100" in u for u in self.fake.urls))

    def test_title_search_identifies_unregistered_paper(self):
        self.env.write_registry([])                                                # 등록부에 없음 → 목록 제목(노트 title)
        self.env.add_pdf("sample2007how")
        self.env.add_run("20261125-193319-sample2007how-explain", "sample2007how")
        # 노트 title "Test Paper"는 8자 이상이지만 후보 제목과 달라 찾지 못한다
        with self.assertRaises(openalex.RelatedError) as cm:
            related.lookup(self.settings, "sample2007how")
        self.assertEqual(cm.exception.status, 404)
        self.assertTrue(any("title.search" in urllib.parse.unquote(u) for u in self.fake.urls))

    def test_list_failure_is_isolated(self):
        self.fake.fail["cites%3A"] = (500, {})
        d = related.lookup(self.settings, CK)
        self.assertIn("조회 실패", d["lists"]["cited_by"]["error"])
        self.assertTrue(d["lists"]["references"]["items"])

    def test_tier_matching_by_name_and_id(self):
        tiers = related.load_config(self.settings)["tiers"]
        cases = {
            "2022 IEEE Symposium on Security and Privacy (SP)": "sp",
            "2023 IEEE 8th European Symposium on Security and Privacy (EuroS&P)": None,
            "2020 IEEE Security and Privacy Workshops (SPW)": None,
            "Proceedings of the 2022 ACM SIGSAC Conference on Computer and Communications Security": "ccs",
            "Proceedings of the 2023 ACM Asia Conference on Computer and Communications Security": None,
            "USENIX Security Symposium": "usenix",
            "Proceedings 2019 Network and Distributed System Security Symposium": "ndss",
            "IEEE Transactions on Dependable and Secure Computing": "tdsc",
            "IEEE Transactions on Information Forensics and Security": "tifs",
            "Computers & Security": "cose",
            "Computers & Security Review": None,
            "arXiv (Cornell University)": None,
        }
        for name, want in cases.items():
            with self.subTest(name=name):
                t = related.tier_of([(None, name)], tiers)
                self.assertEqual(t["id"] if t else None, want)
        self.assertEqual(related.tier_of([("S4306420590", "whatever")], tiers)["id"], "ndss")

    def test_library_title_match_needs_long_title(self):
        idx = related.library_index(self.settings)
        self.assertEqual(related.library_match(idx, None, "2205.99998", "x")["citekey"], CK)
        self.assertEqual(related.library_match(idx, None, None, "fictional methods for imaginary DATA fake!")["citekey"],
                         "mock2020fictional")
        self.assertIsNone(related.library_match(idx, None, None, "Short"))

    def test_bad_config_degrades(self):
        bad = self.env.root / "venues.yaml"
        bad.write_text("version: 1\ntiers:\n  - {id: 'BAD ID', name: x, badge: y}\n  - {id: ok, name: OK, badge: B, sources: [S1, x]}\n"
                       "explore: {years: 99, keywords: 'a|b'}\nrq_keywords: [{term: x, weight: 99}]\n", encoding="utf-8")
        cfg = related.load_config(self.env.settings(venues_file=bad))
        self.assertEqual([t["id"] for t in cfg["tiers"]], ["ok"])
        self.assertEqual(cfg["tiers"][0]["sources"], ["S1"])
        self.assertEqual(cfg["explore"]["years"], 3)
        self.assertEqual(cfg["rq"], [])
        self.assertTrue(cfg["problems"])
        bad.write_text(": : :", encoding="utf-8")
        self.assertIn("읽지 못했습니다", related.load_config(self.env.settings(venues_file=bad))["error"])

    def test_explore_sends_only_sources_years_keywords(self):
        d = related.explore(self.settings, {"tiers": ["cose", "tifs"], "years": 3, "keywords": '"spaced repetition" OR quiz',
                                            "sort": "cited"})
        self.assertEqual(d["items"][0]["tier"]["badge"], "Q1 저널")
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.fake.urls[-1]).query))
        self.assertEqual(set(q), {"filter", "search", "sort", "per_page", "select"})
        cur = time.localtime().tm_year
        self.assertEqual(q["filter"], f"primary_location.source.id:S61310614|S12529635,publication_year:{cur - 2}-{cur}")   # 설정 순서
        self.assertEqual(q["search"], '"spaced repetition" OR quiz')
        self.assertEqual(q["sort"], "cited_by_count:desc")
        for body in ({"keywords": "a|b"}, {"keywords": "x" * 301}, {"years": 0}, {"years": 11}, {"sort": "x"},
                     {"tiers": "sp"}, {"tiers": ["nope"]}, {"keywords": " OR ".join("abcdefghij")}):
            with self.subTest(body=body), self.assertRaises(openalex.RelatedError):
                related.explore(self.settings, body)

    def test_rq_score(self):
        terms = [{"term": "spaced repetition", "weight": 3}, {"term": "class", "weight": 1}]
        self.assertEqual(related.rq_score("Spaced Repetition in Classes", "spaced repetition", terms), (9.0, ["spaced repetition"]))
        self.assertEqual(related.rq_score("class plans", "", terms)[0], 2.0)


class KciTest(Base):
    XML = ("<MetaData><outputData><result><total>1</total></result><record><journalInfo><journal-name>가짜학회논문지"
           "</journal-name><pub-year>2025</pub-year></journalInfo><articleInfo article-id=\"ART0001\"><title-group>"
           "<article-title lang=\"original\">온라인 수업 &lt;script&gt; 보안</article-title></title-group><author-group>"
           "<author>홍길동(가나대)</author></author-group><doi>10.5555/FAKE.2025.1</doi><url>javascript:alert(1)</url>"
           "<citation-count>3</citation-count></articleInfo></record></outputData></MetaData>").encode()

    def test_no_key_disables(self):
        r = self.post(self.client(), "/api/related/kci", {"field": "title", "query": "LLM"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.get_json()["enabled"])
        self.assertIn("KCI 키 미설정", r.get_json()["messages"][0])
        self.assertFalse(self.client().get("/api/related/config", base_url=BASE).get_json()["kci"])

    def test_with_key_parses_and_keeps_key_out(self):
        (self.env.root / ".env").write_text("KCI_API_KEY=kci-sekret\n", encoding="utf-8")
        urls = []
        res = kci.search(self.settings, {"field": "keyword", "query": "분산 반복"},
                         http=lambda u, t, m: (urls.append(u), (200, {}, self.XML))[1])
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(urls[0]).query))
        self.assertTrue(urls[0].startswith(kci.BASE + "?"))
        self.assertEqual(set(q), {"apiCode", "keyword", "displayCount", "page", "key"})
        x = res["items"][0]
        self.assertEqual((x["title"], x["venue"], x["year"], x["doi"], x["cited_by"]),
                         ("온라인 수업 <script> 보안", "가짜학회논문지", 2025, "10.5555/fake.2025.1", 3))
        self.assertIsNone(x["oa_url"])                                            # javascript: 버림
        stored = "".join(p.read_text("utf-8") for p in self.settings.related_dir.rglob("*") if p.is_file())
        self.assertNotIn("kci-sekret", stored)
        again = kci.search(self.settings, {"field": "keyword", "query": "분산 반복"}, http=None)
        self.assertTrue(again["cached"])
        for body in ({"field": "abstract", "query": "x"}, {"field": "doi", "query": "nope"}, {"field": "title", "query": ""}):
            with self.subTest(body=body), self.assertRaises(openalex.RelatedError):
                kci.search(self.settings, body, http=lambda *a: (200, {}, self.XML))

    def test_doctype_and_error_xml(self):
        with self.assertRaises(openalex.RelatedError):
            kci.parse(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><MetaData/>')
        items, msgs = kci.parse("<MetaData><outputData><result><resultMsg>필수 요청 파라미터가 없음 =&gt; key</resultMsg>"
                                "</result></outputData></MetaData>".encode())
        self.assertEqual(items, [])
        self.assertIn("필수 요청 파라미터가 없음 => key", msgs)


FAKE_RUN = r'''
import json, sys
from pathlib import Path
here = Path(__file__).resolve().parent
data = sys.stdin.read()
with open(here / "calls.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "stdin": data}, ensure_ascii=False) + "\n")
mode = (here / "MODE").read_text().strip() if (here / "MODE").exists() else "ok"
if sys.argv[1] == "register":
    if mode == "exists":
        print(json.dumps({"action": "exists", "citekey": "lee2025spaced"})); sys.exit(2)
    print(json.dumps({"action": "registered", "citekey": "lee2025spaced", "pdf": {"status": "failed", "reason": "robots.txt 불허"}}))
else:
    print(json.dumps({"action": "exported", "run_id": sys.argv[2], "path": "/vault/x-mindmap.canvas"}))
'''


class RegisterAndMindmapTest(Base):
    def setUp(self):
        super().setUp()
        scripts = self.env.pipeline / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "paper_run.py").write_text(FAKE_RUN, encoding="utf-8")
        self.scripts = scripts

    def calls(self):
        p = self.scripts / "calls.jsonl"
        return [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []

    def test_register_builds_row_from_openalex_only(self):
        c = self.client()
        r = self.post(c, "/api/related/register", {"work_id": "W5", "title": "<forged>", "url": "http://evil.example"})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["citekey"], "lee2025spaced")
        call = self.calls()[0]
        self.assertEqual(call["argv"], ["register"])                               # 공용 등록부(시험 옵션 없음)
        row = json.loads(call["stdin"])
        self.assertEqual(row["title"], "Spaced repetition methods for sample classes")   # 화면 값이 아니라 OpenAlex 값
        self.assertEqual(row["source"], "paper-workspace")
        self.assertEqual(set(row), {"title", "authors", "year", "date", "venue", "type", "doi", "arxiv", "url", "pdf_url",
                                    "source", "note"})
        self.assertTrue(all(u.startswith("https://api.openalex.org/works/W5") for u in self.fake.urls))

    def test_register_row_is_accepted_by_the_real_paper_run(self):
        """화면이 만드는 행의 칸이 실행기의 입력 검사와 어긋나지 않는다(가짜 paper_run으로는 알 수 없다)."""
        c = self.client()
        self.post(c, "/api/related/register", {"work_id": "W5"})
        code = "import sys, json; sys.path.insert(0, sys.argv[1]); import register_paper; register_paper.check_row(json.load(sys.stdin))"
        r = subprocess.run([sys.executable, "-B", "-c", code, str(paper_paths.REPO / "paper-pipeline" / "scripts")],
                           input=self.calls()[0]["stdin"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_register_refuses_library_items_and_bad_ids(self):
        c = self.client()
        self.assertEqual(self.post(c, "/api/related/register", {"work_id": "W3"}).status_code, 409)   # 내 목록에 있음
        self.assertEqual(self.post(c, "/api/related/register", {"work_id": "../x"}).status_code, 400)
        self.assertEqual(self.post(c, "/api/related/register", {"work_id": "W999"}).status_code, 404)
        self.assertEqual(self.calls(), [])
        (self.scripts / "MODE").write_text("exists")
        self.assertEqual(self.post(c, "/api/related/register", {"work_id": "W5"}).status_code, 409)

    def test_register_trial_target_passes_options(self):
        s = self.env.settings(env_file=self.env.root / ".env", pipeline_python=Path(sys.executable),
                              register_target=(self.env.root / "reg.json", self.env.root / "pdfs"))
        related.register(s, "W5")
        self.assertEqual(self.calls()[0]["argv"], ["register", "--registry", str(self.env.root / "reg.json"),
                                                   "--papers-dir", str(self.env.root / "pdfs")])

    def test_mindmap_items_cache_only_and_canvas_option(self):
        c = self.client()
        r = c.get(f"/api/related/paper/{CK}/mindmap", base_url=BASE)
        self.assertEqual(r.get_json(), {"found": False, "items": []})
        self.assertEqual(self.fake.urls, [])                                       # 캐시가 없으면 바깥 요청 없이 끝
        self.post(c, f"/api/related/paper/{CK}")
        n = len(self.fake.urls)
        items = c.get(f"/api/related/paper/{CK}/mindmap", base_url=BASE).get_json()["items"]
        self.assertEqual(len(self.fake.urls), n)
        self.assertEqual(items[0]["list"], "references")
        self.assertEqual(items[0]["tier"], "Top-4 학회")                           # 탑티어 먼저
        rid = "20261125-193319-dummy2022sample-explain"
        self.post(c, f"/api/runs/{rid}/mindmap-export")
        self.post(c, f"/api/runs/{rid}/mindmap-export", {"related": True})
        calls = self.calls()
        self.assertEqual(calls[0]["argv"], ["mindmap-export", rid])                 # 기본은 넣지 않음
        self.assertEqual(calls[1]["argv"], ["mindmap-export", rid, "--related", "-"])
        self.assertEqual(json.loads(calls[1]["stdin"]), items)


class BoundaryTest(Base):
    LAN_IP, PORT = "192.168.50.21", 8798

    def test_request_boundary(self):
        c = self.client()
        for path in (f"/api/related/paper/{CK}", "/api/related/explore", "/api/related/kci", "/api/related/register"):
            with self.subTest(path=path):
                self.assertEqual(self.post(c, path, headers={}).status_code, 403)
                self.assertEqual(self.post(c, path, headers={"X-Paper-Workspace": "1", "Origin": "http://evil.example"})
                                 .status_code, 403)
                self.assertEqual(self.post(c, path, base="http://evil.example:8765").status_code, 403)
        self.assertEqual(c.get("/api/related/config", base_url="http://evil.example:8765").status_code, 403)
        self.assertEqual(c.get(f"/api/related/paper/{CK}", base_url=BASE).status_code, 405)   # 바깥 조회는 GET으로 못 건다
        r = c.post("/api/related/explore", headers={"X-Paper-Workspace": "1", "Origin": BASE}, base_url=BASE,
                   data="x" * 5000, content_type="application/json")
        self.assertEqual(r.status_code, 413)
        self.assertEqual(self.fake.urls, [])

    def test_failure_status_and_page_survives(self):
        self.fake.fail["/works/doi:"] = ("offline", None)
        r = self.post(self.client(), f"/api/related/paper/{CK}")
        self.assertEqual(r.status_code, 502)
        self.assertIn("조회 실패·오프라인", r.get_json()["error"])

    def test_lan_requires_login(self):
        from test_lan import PW, make_gate
        gate, _ = make_gate(lanmod.lan_dir(self.settings), ip=self.LAN_IP, port=self.PORT)
        c = self.client(lan=gate)
        base = f"http://{self.LAN_IP}:{self.PORT}"
        c.environ_base.update({"REMOTE_ADDR": "192.168.50.10", "paper_ws.listener": "lan"})
        self.assertEqual(self.post(c, f"/api/related/paper/{CK}", base=base).status_code, 401)
        self.assertEqual(self.post(c, "/api/related/explore", base=base).status_code, 401)
        self.assertEqual(c.get("/api/related/config", base_url=base).status_code, 401)
        self.assertEqual(c.get(f"/api/related/paper/{CK}/mindmap", base_url=base).status_code, 401)
        self.assertEqual(self.fake.urls, [])
        r = c.post("/api/login", json={"password": PW}, base_url=base, headers={"X-Paper-Workspace": "1", "Origin": base})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.post(c, f"/api/related/paper/{CK}", base=base).status_code, 200)
        self.assertEqual(self.post(c, "/api/related/explore", headers={"X-Paper-Workspace": "1", "Origin": BASE},
                                   base=base).status_code, 403)                     # 로그인 뒤에도 출처 검사


class PageTest(unittest.TestCase):
    def test_page_tab_and_static_checks(self):
        html = (STATIC / "paper.html").read_text("utf-8")
        for needle in ('id="tabRelated"', 'data-tab="related"', 'id="panelRelated"', 'id="rpTierOnly"', 'id="rpSort"',
                       'value="rq"', 'id="rpExplore"', 'id="rpKci"', 'id="mmRelated"', 'id="mmExportRelated"'):
            self.assertIn(needle, html)
        js = (STATIC / "js" / "related.js").read_text("utf-8")
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "DOMParser",
                    "setAttribute(\"on", ".download", "\"download\""):
            with self.subTest(bad=bad):
                self.assertNotIn(bad, js)
        self.assertEqual(js.count(".href ="), 2)                                    # safeLink(http(s) 검사)와 내 목록(같은 서버)뿐
        self.assertIn('a.rel = "noopener noreferrer"', js)
        self.assertIn("fetch", (STATIC / "js" / "common.js").read_text("utf-8"))
        self.assertNotIn("api.openalex.org", js)                                    # 화면은 바깥 주소를 직접 부르지 않는다
        mm = (STATIC / "js" / "mindmap.js").read_text("utf-8")
        self.assertNotIn("innerHTML", mm)


class RenderJsTest(unittest.TestCase):
    """renderItem·sortItems·withRelated를 node로 돌린다(node가 없으면 건너뜀)."""

    def test_render_item_and_branch(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node 없음")
        tmp = helpers.Env()
        self.addCleanup(tmp.cleanup)
        shim = tmp.root / "related.mjs"
        shim.write_text((STATIC / "js" / "related.js").read_text("utf-8").replace(
            'import { getJSON, postJSON } from "./common.js";', "const getJSON=null, postJSON=null;"), encoding="utf-8")
        mm = tmp.root / "mindmap.mjs"
        mm.write_text((STATIC / "js" / "mindmap.js").read_text("utf-8").replace(
            'import { getJSON, postJSON } from "./common.js";', "const getJSON=null, postJSON=null;"), encoding="utf-8")
        script = r'''
class N { constructor(t){ this.tagName=t; this.children=[]; this.className=""; this.dataset={}; this._t=""; this.attrs={}; }
  append(...xs){ for (const x of xs) this.children.push(x); } setAttribute(k,v){ this.attrs[k]=v; } addEventListener(){}
  set textContent(v){ this._t=String(v); this.children=[]; } get textContent(){ return this._t + this.children.map(c=>c.textContent).join(""); } }
globalThis.document = { createElement: (t)=>new N(t.toUpperCase()), createTextNode: (t)=>({tagName:"#text", textContent:t}) };
const R = await import(process.argv[2]);
const M = await import(process.argv[3]);
const EVIL = '<img src=x onerror=alert(1)><script>alert(1)</script>';
const li = R.renderItem({ id: "W1", title: EVIL, authors: [EVIL, "B", "C", "D"], authors_total: 5, year: 2024, venue: EVIL,
  doi: "10.1/x", doi_url: "javascript:alert(1)", oa_url: "https://arxiv.org/pdf/1", cited_by: 3,
  tier: { badge: "Top-4 학회", name: "IEEE S&P", by: "id" }, library: null, rq_score: 2, rq_terms: ["LLM"] }, () => {});
const tags = []; const links = [];
const walk = (n) => { tags.push(n.tagName); if (n.tagName === "A") links.push([n.href, n.target, n.rel]); (n.children||[]).forEach(walk); };
walk(li);
const lib = R.renderItem({ id: "W2", title: "t", library: { citekey: "a b", pdf: true, explained: true }, rq_score: 0 }, () => {});
const libLinks = []; const w2 = (n) => { if (n.tagName === "A") libLinks.push(n.href); if (n.tagName === "BUTTON") libLinks.push("BUTTON"); (n.children||[]).forEach(w2); }; w2(lib);
const sorted = R.sortItems([{ year: 2020, cited_by: 9, rq_score: 1 }, { year: 2024, cited_by: 1, rq_score: 5 }], "cited").map(x => x.year);
const rq = R.sortItems([{ year: 2020, cited_by: 9, rq_score: 1 }, { year: 2024, cited_by: 1, rq_score: 5 }], "rq").map(x => x.year);
const tree = { root: { id: "root", kind: "root", label: "T", children: [{ id: "s1", kind: "section", side: "right", label: "1", children: [] }] } };
const t2 = M.withRelated(tree, [{ list: "references", title: EVIL, year: 2021, tier: "Top-4 학회", doi: "10.1/x", cited_by: 2 },
  { list: "bogus", title: "x" }]);
let big = null; try { M.withRelated({ root: { id: "root", children: Array.from({ length: 1499 }, (_, i) => ({ id: "n" + i })) } },
  [{ list: "related", title: "a" }]); } catch (e) { big = e.message; }
console.log(JSON.stringify({ tags, links, text: li.textContent, libLinks, sorted, rq, rel: t2.root.children[1],
  none: M.withRelated(tree, []), big, origLen: tree.root.children.length }));
'''
        runner = tmp.root / "run.mjs"
        runner.write_text(script, encoding="utf-8")
        p = subprocess.run([node, str(runner), shim.as_uri(), mm.as_uri()], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout)
        self.assertNotIn("IMG", out["tags"])
        self.assertNotIn("SCRIPT", out["tags"])
        self.assertIn("<script>alert(1)</script>", out["text"])                   # 글로만 남는다
        self.assertEqual(out["links"], [["https://arxiv.org/pdf/1", "_blank", "noopener noreferrer"]])   # javascript: DOI 링크 없음
        self.assertEqual(out["libLinks"], ["/paper/a%20b"])                       # 내 목록 링크, 추가 버튼 없음
        self.assertEqual(out["sorted"], [2020, 2024])
        self.assertEqual(out["rq"], [2024, 2020])
        rel = out["rel"]
        self.assertEqual((rel["id"], rel["kind"], rel["children"][0]["label"]), ("rel", "section", "참고문헌"))
        leaf = rel["children"][0]["children"][0]
        self.assertEqual((leaf["tag"], leaf["badge"], leaf["pages"]), ("rel", "Top-4 학회", []))
        self.assertTrue(leaf["text"].startswith(EVIL := '<img src=x onerror=alert(1)><script>alert(1)</script>'))
        self.assertEqual(len(rel["children"]), 1)                                   # 모르는 목록 이름은 버림
        self.assertIsNone(out["none"])
        self.assertIn("상한 1500개", out["big"])
        self.assertEqual(out["origLen"], 1)                                         # 원래 트리는 그대로


if __name__ == "__main__":
    unittest.main()


class ReviewRegressionTest(Base):
    """지난 결함의 재현."""

    def test_missing_reset_header_does_not_stop_forever(self):
        t = [1000.0]
        cl = openalex.Client(self.settings, now=lambda: t[0])
        self.fake.headers = lambda cost: {"x-ratelimit-remaining-usd": "0.001", "x-ratelimit-cost-usd": str(cost)}   # reset 없음
        cl.get("/works/W3", {}, openalex.Budget(6))
        with self.assertRaises(openalex.BudgetStop):
            cl.get("/works/W2", {}, openalex.Budget(6))
        t[0] += 86400 + 1                                                          # 다음 UTC 자정이 지나면 풀린다
        self.fake.headers = FakeOpenAlex.headers.__get__(self.fake)
        self.assertEqual(cl.get("/works/W2", {}, openalex.Budget(6))[0], 200)

    def test_network_failure_counts_and_stops_rest_of_lookup(self):
        self.fake.fail["/works/W2"] = ("offline", None)
        cl = openalex.Client(self.settings)
        b = openalex.Budget(6)
        with self.assertRaises(openalex.RelatedError):
            cl.get("/works/W2", {}, b)
        with self.assertRaises(openalex.RelatedError) as cm:
            cl.get("/works/W3", {}, b)                                              # 같은 조회의 나머지는 보내지 않는다
        self.assertIn("오프라인", str(cm.exception))
        self.assertEqual(len(self.fake.urls), 1)
        self.assertEqual(cl.budget_state()["requests"], 1)                          # 실패한 시도도 센다
        log = (self.settings.related_dir / "calls.jsonl").read_text("utf-8")
        self.assertIn("/works/W2", log)

    def test_http_exception_becomes_offline_error(self):
        import http.client

        class Opener:
            def open(self, *a, **kw):
                raise http.client.BadStatusLine("garbage")
        with self.assertRaises(openalex.RelatedError) as cm:
            REAL_HTTP_GET("https://api.openalex.org/works", 2, opener=Opener())
        self.assertIn("조회 실패·오프라인", str(cm.exception))

    def test_partial_batch_kept_when_second_batch_fails(self):
        ids = ["W2", "W3"] + [f"W{9000 + i}" for i in range(120)]
        self.fake.fail["W9119"] = ("offline", None)
        cfg, lib = related.load_config(self.settings), related.library_index(self.settings)
        items, missing, err = related._batch(openalex.Client(self.settings), ids, cfg, lib, openalex.Budget(6), False)
        self.assertEqual({x["id"] for x in items}, {"W2", "W3"})
        self.assertIn("조회 실패", err)

    def test_doi_with_query_char_falls_back_to_title(self):
        self.env.write_registry([{"citekey": CK, "title": "Invented Sample Title: Made Up Methods For Fictional Models",
                                  "doi": "10.1234/abc?x=1", "arxiv": None}])
        w, how = related.identify(openalex.Client(self.settings), self.settings, CK, openalex.Budget(6))
        self.assertEqual((short := related.short_id(w["id"]), how), ("W100", "title"))
        del short

    def test_author_not_dict_is_ignored(self):
        w = work("W8", "T")
        w["authorships"] = [{"author": "x"}, "y", {"author": {"display_name": "Ok"}}]
        self.assertEqual(related.item(w, related.load_config(self.settings), related.library_index(self.settings))["authors"], ["Ok"])

    def test_kci_cache_never_holds_echoed_key_and_errors_not_cached(self):
        (self.env.root / ".env").write_text("KCI_API_KEY=kci-sekret\n", encoding="utf-8")
        echo = (KciTest.XML.decode().replace("<MetaData>", "<MetaData><inputData><key>kci-sekret</key></inputData>")).encode()
        kci.search(self.settings, {"field": "title", "query": "보안"}, http=lambda u, t, m: (200, {}, echo))
        stored = "".join(p.read_text("utf-8") for p in self.settings.related_dir.rglob("*") if p.is_file())
        self.assertNotIn("kci-sekret", stored)
        err = "<MetaData><outputData><result><resultMsg>등록되지 않은 key 입니다</resultMsg></result></outputData></MetaData>".encode()
        calls = []
        for _ in range(2):
            kci.search(self.settings, {"field": "keyword", "query": "x"}, http=lambda u, t, m: (calls.append(u), (200, {}, err))[1])
        self.assertEqual(len(calls), 2)                                              # 오류 응답은 캐시하지 않는다

    def test_kci_non_utf8_xml_refused(self):
        x = '<?xml version="1.0" encoding="utf-16"?><!DOCTYPE a [<!ENTITY b "c">]><MetaData/>'.encode("utf-16")
        with self.assertRaises(openalex.RelatedError):
            kci.parse(x)


class ReviewRegressionMindmapTest(RegisterAndMindmapTest):
    def test_canvas_related_without_cache_is_refused_not_silent(self):
        rid = "20261125-193319-dummy2022sample-explain"
        r = self.post(self.client(), f"/api/runs/{rid}/mindmap-export", {"related": True})
        self.assertEqual(r.status_code, 409)
        self.assertIn("캐시된 연관 논문이 없", r.get_json()["error"])
        self.assertEqual(self.calls(), [])
