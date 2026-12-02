"""등록부 병합 규칙(resolve_meta)과 수집(선택 기능)의 기간 판정·초록·Pass2. 논문·사람은 모두 지어낸 것이다."""
import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import resolve_meta


def row(**kw):
    base = {"title": None, "authors": [], "year": None, "date": None, "venue": None, "type": None,
            "doi": None, "arxiv": None, "url": None, "pdf_url": None, "source": "paper-workspace", "note": None}
    return {**base, **kw}


class MergeTest(unittest.TestCase):
    def test_doi_duplicates_fill_blanks(self):
        papers = resolve_meta.resolve([
            row(title="Fake Game Bots", authors=["Alice Kim"], year=2025, doi="10.1000/ABC", note="첫 줄"),
            row(title="Fake game bots (extended)", authors=["Alice Kim"], year=2025, doi="https://doi.org/10.1000/abc",
                pdf_url="https://example.org/a.pdf", note="둘째 줄")])
        self.assertEqual(len(papers), 1)
        self.assertEqual((papers[0]["doi"], papers[0]["pdf_url"], papers[0]["note"]),
                         ("10.1000/abc", "https://example.org/a.pdf", "첫 줄 / 둘째 줄"))

    def test_arxiv_and_conference_versions_merge_by_title(self):
        p, = resolve_meta.resolve([
            row(title="Pretend Surfaces: A Study", authors=["Bob Lee"], year=2024, venue="arXiv", type="preprint",
                arxiv="arXiv:2412.99998v2", pdf_url="https://example.org/pdf"),
            row(title="Pretend surfaces - a study", authors=["Bob Lee"], year=2025, venue="Fake Conf", type="conference", doi="10.1000/f.1")])
        self.assertEqual((p["venue"], p["type"], p["year"], p["doi"], p["arxiv"], p["pdf_url"]),
                         ("Fake Conf", "conference", 2025, "10.1000/f.1", "2412.99998", "https://example.org/pdf"))

    def test_arxiv_id_merges_different_titles(self):
        self.assertEqual(len(resolve_meta.resolve([row(title="Old Title", arxiv="2501.99999v1"), row(title="New Title", arxiv="2501.99999")])), 1)

    def test_citekey_format_and_collision_suffix(self):
        keys = [p["citekey"] for p in resolve_meta.resolve([
            row(title="A Survey of Fakes", authors=["Chul Park"], year=2025, doi="10.1/a"),
            row(title="Survey on Kernel Fakes", authors=["Park, Dana"], year=2025, doi="10.1/b"),
            row(title="On the Security of Cars", authors=["Émile Müller"], year=2026, doi="10.1/c"),
            row(title="자동차 보안 연구", authors=["홍길동"], year=2025, doi="10.1/d")])]
        self.assertEqual(keys, ["park2025surveya", "park2025surveyb", "muller2026security", "홍길동2025자동차"])


class FixedCitekeyTest(unittest.TestCase):
    def test_rerun_keeps_keys_and_new_paper_gets_free_suffix(self):
        first = resolve_meta.resolve([
            row(title="A Survey of Fakes", authors=["Chul Park"], year=2025, doi="10.1/a"),
            row(title="Graph Fakes", authors=["Ann Lee"], year=2026, arxiv="2601.99999"),
            row(title="자동차 보안 연구", authors=["홍길동"], year=2025)])
        self.assertEqual([p["citekey"] for p in first], ["park2025survey", "lee2026graph", "홍길동2025자동차"])
        first[0]["status"] = "screened"
        second = resolve_meta.resolve([
            row(title="Survey on Kernel Fakes", authors=["Park, Dana"], year=2025, doi="10.1/b"),
            row(title="자동차 보안 연구", authors=["홍길동"], year=2025, doi="10.1/kr"),
            row(title="Graph Fakes (extended)", authors=["Ann Lee"], year=2026, arxiv="2601.99999v2"),
            row(title="A Survey of Fakes", authors=["Chul Park"], year=2025, doi="10.1/A")], first)
        got = {p["title"]: (p["citekey"], p["status"]) for p in second}
        self.assertEqual(got, {"A Survey of Fakes": ("park2025survey", "screened"), "Graph Fakes (extended)": ("lee2026graph", "ingested"),
                               "자동차 보안 연구": ("홍길동2025자동차", "ingested"), "Survey on Kernel Fakes": ("park2025surveya", "ingested")})

    def test_rerun_keeps_fields_and_fixes(self):
        rows = [row(title="가짜 프레임워크", authors=["홍길동"], year=2026, note="DOI 없음."), row(title="Other", authors=["A Kim"], year=2025, doi="10.1/o")]
        first = resolve_meta.resolve(rows)
        first[0].update(relevance=3, status="needs-fix", verify={"quotes": "pass"}, fixes={"doi": {"value": "10.5555/fake.1", "source": "출판사 쪽"}})
        again = resolve_meta.resolve(rows, first)
        p = again[0]
        self.assertEqual((p["relevance"], p["status"], p["verify"], p["doi"]), (3, "needs-fix", {"quotes": "pass"}, "10.5555/fake.1"))
        self.assertEqual(p["note"], "DOI 없음. / doi = 10.5555/fake.1 (출판사 쪽)")
        self.assertEqual(resolve_meta.resolve(rows, again)[0]["note"], p["note"])      # 근거를 두 번 붙이지 않음
        self.assertNotIn("relevance", again[1])

    def test_same_previous_paper_is_not_reused_twice(self):
        prev = [{**row(title="T One", authors=["A Kim"], year=2025, doi="10.1/x"), "citekey": "kim2025t"}]
        papers = resolve_meta.assign_citekeys([row(title="T One", authors=["A Kim"], year=2025, doi="10.1/x"),
                                               row(title="T One", authors=["A Kim"], year=2025, doi="10.1/y")], prev)
        self.assertEqual([p["citekey"] for p in papers], ["kim2025t", "kim2025ta"])

    def test_write_meta_keeps_old_fields(self):
        with tempfile.TemporaryDirectory() as d:
            resolve_meta.write_meta([{"citekey": "a2025a", "pages": 9}], Path(d))
            resolve_meta.write_meta([{"citekey": "a2025a", "title": "A"}], Path(d))
            self.assertEqual(resolve_meta.read_meta("a2025a", Path(d)), {"citekey": "a2025a", "pages": 9, "title": "A"})


PERIOD = (datetime.date(2024, 11, 17), datetime.date(2026, 11, 17))           # 수집 설정 period(가짜 예시와 같은 꼴)


def collected(**kw):
    """수집 어댑터가 낸 행(professor·in_period가 있다)."""
    return row(**{"source": "example", "professor": None, "in_period": True} | kw)


class RegisterPathTest(unittest.TestCase):
    def test_without_period_only_merges(self):
        """관심 논문 추가(period 없음): 기간·Pass2·professor 칸을 만들지 않는다(기존 항목이 바뀌었다고 거절되지 않게)."""
        p, = resolve_meta.resolve([row(title="Fake Game Bots", authors=["Alice Kim"], year=2025, doi="10.1/g", note="포스터")])
        for k in ("in_period", "period_note", "issue_date", "first_public", "pass2_eligible", "pass2_reason", "professor"):
            self.assertNotIn(k, p)
        prev = [dict(p, citekey="kim2025fake", status="ingested")]
        again = resolve_meta.resolve([dict(q) for q in prev] + [row(title="Other", authors=["B Lee"], year=2025, doi="10.1/o")], prev)
        self.assertEqual(again[0], prev[0])


class PeriodTest(unittest.TestCase):
    """정식 권호 발행일 기준, 없으면 최초 공개일. 경계 사례는 포함하고 사유를 적는다(수집 설정의 period)."""

    def test_judge_period(self):
        j = lambda i, f: resolve_meta.judge_period(i, f, PERIOD)       # noqa: E731
        self.assertEqual(j("2025-03", "2025-01-10"), (True, None))
        v, note = j("2024-12", "2024-09-12")                    # 권호는 기간 안, 선공개는 기간 전
        self.assertIs(v, True)
        self.assertIn("경계 사례", note)
        v, note = j("2027-02", "2026-09-23")                    # 권호는 기간 후, 온라인 공개는 기간 안
        self.assertIs(v, True)
        self.assertIn("2027-02", note)
        self.assertEqual(j("2024-10", "2024-08-01"), (False, None))
        v, note = j("2024", "2024-05-01")                       # 권호 연도만(미상), 최초 공개는 기간 전
        self.assertEqual(v, "unknown")
        self.assertIn("2024-05-01", note)
        self.assertEqual(j(None, "2025-06"), (True, None))      # 권호 없음 → 최초 공개일
        self.assertEqual(j(None, None), ("unknown", None))
        self.assertEqual(resolve_meta.judge_period("2025-03", None, (datetime.date(2025, 6, 1), datetime.date(2025, 12, 31))), (False, None))

    def test_period_dates(self):
        crossref = collected(title="T", year=2024, date="2024-12", doi="10.1/t",
                             crossref_dates={"print": "2024-12", "online": None, "posted": None, "created": "2024-09-12"})
        self.assertEqual(resolve_meta.period_dates(crossref), ("2024-12", "2024-09-12"))
        merged = collected(title="T", year=2025, type="conference", date="2025-02-05", arxiv="2408.99991")
        self.assertEqual(resolve_meta.period_dates(merged), ("2025-02-05", "2024-08"))    # arXiv ID 연월
        preprint = collected(title="T", year=2026, type="preprint", date="2026-07-20", arxiv="2607.99992")
        self.assertEqual(resolve_meta.period_dates(preprint), (None, "2026-07"))
        late_doi = collected(title="T", doi="10.1/t", crossref_dates={"print": "2024-08", "online": None, "posted": None, "created": "2025-03-01"})
        self.assertEqual(resolve_meta.period_dates(late_doi), ("2024-08", "2024-08"))      # 최초 공개 ≤ 권호
        year_only = collected(title="T", doi="10.1/t", crossref_dates={"print": "2024", "online": None, "posted": None, "created": "2024-05-01"})
        self.assertEqual(resolve_meta.period_dates(year_only), ("2024", "2024-05-01"))     # 연도만인 권호로 덮지 않음
        online_only = collected(title="T", doi="10.1/p", crossref_dates={"print": None, "issue": "2025-01", "online": "2025-01",
                                                                         "posted": None, "created": "2024-11-10"})
        self.assertEqual(resolve_meta.period_dates(online_only), ("2025-01", "2024-11-10"))   # 온라인 전용 학술지 권호

    def test_resolve_online_sets_period_from_crossref(self):
        def fake_lookup(p):
            return {"title": p["title"], "authors": [], "year": 2024, "venue": "Fake J.", "doi": p["doi"],
                    "arxiv": None, "dates": {"print": "2024-12", "online": None, "posted": None, "created": "2024-09-12"}}
        p = resolve_meta.resolve([collected(title="Toy Bus Study", authors=["H Hong"], year=2024, date="2024-12", doi="10.1/bus", type="journal")],
                                 online=True, lookup=fake_lookup, period=PERIOD)[0]
        self.assertEqual((p["issue_date"], p["first_public"], p["in_period"]), ("2024-12", "2024-09-12", True))
        self.assertIn("경계 사례", p["period_note"])
        out = resolve_meta.resolve([collected(title="Old", authors=["A B"], year=2024, date="2024-10", type="journal")], period=PERIOD)[0]
        self.assertEqual((out["in_period"], out["period_note"]), (False, None))

    def test_title_search_needs_first_author(self):
        original = {"title": "Pretend Gate Rules With Growing Lists", "authors": ["Gil Hong", "Dana Park"], "year": 2022,
                    "venue": "Fake Trans.", "doi": "10.1000/fake.2022.1", "arxiv": None, "dates": {"print": "2022"}}
        comment = collected(title='Comments on "Pretend Gate Rules With Growing Lists"', authors=["Ann Lee", "Bob Choi"])
        with mock.patch.object(resolve_meta, "crossref_by_title", return_value=original):
            self.assertIsNone(resolve_meta.crossref_lookup(comment))
            same = collected(title=original["title"], authors=["G. Hong"])
            self.assertEqual(resolve_meta.crossref_lookup(same)["doi"], "10.1000/fake.2022.1")

    def test_main_is_off_without_source_settings(self):
        """수집 설정(config/sources/*.yaml)이 없으면 등록부를 건드리지 않고 꺼져 있다고 알린다."""
        with mock.patch.object(resolve_meta, "load_source", side_effect=resolve_meta.Off("수집 기능이 꺼져 있다")), \
                mock.patch.object(resolve_meta.paper_os, "write_text") as w, mock.patch("sys.stderr"):
            self.assertEqual(resolve_meta.main(["없는.json"]), 1)
        w.assert_not_called()


class CollectMainTest(unittest.TestCase):
    """직접 실행(수집): 경로 조각이 든 citekey는 아무것도 쓰지 않고 멈추고, 입력에 없는 기존 항목은 지우지 않는다."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="수집 실행 ")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.reg = self.dir / "registry.json"
        mine = {**row(title="Added By Hand", authors=["Mine, A."], year=2025, doi="10.1/mine"), "citekey": "mine2025added", "status": "ingested", "relevance": 4}
        self.reg.write_text(json.dumps({"papers": [mine]}), encoding="utf-8")
        for name, value in (("REGISTRY", self.reg), ("CACHE", self.dir)):
            p = mock.patch.object(resolve_meta, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(resolve_meta, "load_source", return_value={"period": PERIOD, "name": "example"})
        p.start()
        self.addCleanup(p.stop)

    def run_main(self, rows):
        f = self.dir / "rows.json"
        f.write_text(json.dumps(rows), encoding="utf-8")
        with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            return resolve_meta.main([str(f)])

    def test_previous_entries_are_kept(self):
        self.assertEqual(self.run_main([collected(title="Toy Collected Study", authors=["Hong, G."], year=2025)]), 0)
        got = {p["citekey"]: p for p in json.loads(self.reg.read_text("utf-8"))["papers"]}
        self.assertEqual(set(got), {"hong2025toy", "mine2025added"})
        self.assertEqual(got["mine2025added"]["relevance"], 4)
        self.assertEqual(self.run_main([]), 0)                                              # 빈 입력도 등록부를 비우지 않는다
        self.assertIn("mine2025added", self.reg.read_text("utf-8"))

    def test_path_like_citekey_stops_before_any_write(self):
        before = self.reg.read_bytes()
        with self.assertRaises(SystemExit) as cm:
            self.run_main([collected(title="Toy", authors=["김/../../밖"], year=2025)])
        self.assertIn("폴더 이름으로 쓸 수 없는 citekey", str(cm.exception))
        self.assertEqual(self.reg.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["registry.json", "rows.json"])
        with self.assertRaises(ValueError):
            resolve_meta.write_meta([{"citekey": "../x"}], self.dir)


class FakeResponse:
    def __init__(self, status_code, data=None, text=""):
        self.status_code, self._data, self.text = status_code, data, text

    def json(self):
        return self._data


class AbstractTest(unittest.TestCase):
    """초록: OpenAlex → arXiv → Semantic Scholar, meta.json에 abstract·abstract_source 저장."""

    def test_openalex_inverted_index_restored(self):
        inv = {"Toy": [0], "robots": [2, 5], "walking": [1], "are": [3], "small": [4]}
        with mock.patch.object(resolve_meta, "_get", return_value=FakeResponse(200, {"abstract_inverted_index": inv})) as g:
            text = resolve_meta.openalex_abstract(row(title="T", arxiv="2507.99993"))
        self.assertEqual(text, "Toy walking robots are small robots")
        self.assertIn("doi:10.48550/arxiv.2507.99993", g.call_args[0][0])
        self.assertIsNone(resolve_meta.openalex_abstract(row(title="No ids")))   # 식별자 없으면 조회하지 않음

    def test_arxiv_and_s2_parsers(self):
        page = '<meta name="citation_abstract" content="We study &quot;toys&quot;\n  and games." />'
        with mock.patch.object(resolve_meta, "_get", return_value=FakeResponse(200, text=page)), mock.patch.object(resolve_meta.time, "sleep"):
            self.assertEqual(resolve_meta.arxiv_abstract(row(title="T", arxiv="2501.99994")), 'We study "toys" and games.')
        match = FakeResponse(200, {"data": [{"title": "Toy Game Defense", "abstract": "S2 text"}]})
        other = FakeResponse(200, {"data": [{"title": "Something Else Entirely", "abstract": "wrong"}]})
        with mock.patch.object(resolve_meta, "_get", return_value=match):
            self.assertEqual(resolve_meta.s2_abstract(row(title="Toy game defense")), "S2 text")
        with mock.patch.object(resolve_meta, "_get", return_value=other):
            self.assertIsNone(resolve_meta.s2_abstract(row(title="Toy game defense")))

    def test_add_abstracts_order_cache_and_meta(self):
        calls = []

        def src(name, result):
            def fn(p):
                calls.append((name, p["citekey"]))
                return result
            return fn

        sources = [("openalex", src("openalex", None)), ("arxiv", src("arxiv", "from arxiv")), ("semanticscholar", src("semanticscholar", "from s2"))]
        papers = [{**collected(title="A"), "citekey": "a2025a"}, {**collected(title="B"), "citekey": "b2025b"},
                  {**collected(title="C", in_period=False), "citekey": "c2023c"}]
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "b2025b").mkdir()
            (d / "b2025b" / "meta.json").write_text(json.dumps({"abstract": "cached", "abstract_source": "openalex", "pages": 9}), encoding="utf-8")
            resolve_meta.add_abstracts(papers, cache_dir=d, sources=sources)
            resolve_meta.write_meta(papers, cache_dir=d)
            meta_a = json.loads((d / "a2025a" / "meta.json").read_text(encoding="utf-8"))
            meta_b = json.loads((d / "b2025b" / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(calls, [("openalex", "a2025a"), ("arxiv", "a2025a")])   # 캐시·기간 밖은 조회 안 함
        self.assertEqual((meta_a["abstract"], meta_a["abstract_source"]), ("from arxiv", "arxiv"))
        self.assertEqual((meta_b["abstract"], meta_b["pages"]), ("cached", 9))     # 기존 meta 항목 유지
        self.assertEqual((papers[2]["abstract"], papers[2]["abstract_source"]), (None, None))

    def test_abstract_equal_to_title_is_not_abstract(self):
        """초록이 제목과 같은 문자열(공백·대소문자 차이만)이면 초록 없음으로 보고 다음 출처를 찾는다."""
        title = "A Toy Plan to Count Robot Steps Over Many Days"
        same = title.replace("Robot Steps", "RobotSteps")
        papers = [{**collected(title=title), "citekey": "hong2025pretend"}, {**collected(title=title), "citekey": "hong2025b"}]
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "hong2025pretend").mkdir()
            (d / "hong2025pretend" / "meta.json").write_text(json.dumps({"abstract": same, "abstract_source": "openalex"}), encoding="utf-8")
            resolve_meta.add_abstracts(papers[:1], cache_dir=d, sources=())
            self.assertEqual((papers[0]["abstract"], papers[0]["abstract_source"]), (None, None))
            resolve_meta.add_abstracts(papers[1:], cache_dir=d, sources=[("openalex", lambda p: same.upper()), ("semanticscholar", lambda p: "Real abstract.")])
            resolve_meta.write_meta(papers[:1], cache_dir=d)
            meta = json.loads((d / "hong2025pretend" / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual((papers[1]["abstract"], papers[1]["abstract_source"]), ("Real abstract.", "semanticscholar"))
        self.assertEqual((meta["abstract"], meta["abstract_source"]), (None, None))


class Pass2Test(unittest.TestCase):
    """Pass2 적격: 저자 확인 필요·포스터·정식 게재 미확인(발표만)이면 부적격."""

    def test_pass2_flags(self):
        cases = {"저자 확인 필요: 홈페이지 목록에 없음.": (False, "저자 확인 필요"), "포스터(정식 논문 아님). 홈페이지에서만 확인": (False, "포스터"),
                 "발표 중심 행사로 정식 논문집 게재 여부 확인 필요.": (False, "정식 게재 미확인(발표만 확인)"),
                 "ePrint 페이지에 소속 표기, 정식 게재처 미확인(ePrint 'Preprint').": (True, None), None: (True, None)}
        for note, expected in cases.items():
            self.assertEqual(resolve_meta.pass2(row(title="T", note=note)), expected, note)

    def test_merged_note_keeps_flag(self):
        rows = [collected(title="Same Paper", doi="10.1/s", professor="홍길동", note="공개 PDF 미확인."),
                collected(title="Same Paper", doi="10.1/s", professor="김철수", note="다기관 공저 논문으로 저자 확인 필요.")]
        p = resolve_meta.resolve(rows, period=PERIOD)[0]
        self.assertEqual(p["professor"], ["홍길동", "김철수"])
        self.assertEqual((p["pass2_eligible"], p["pass2_reason"]), (False, "저자 확인 필요"))


if __name__ == "__main__":
    unittest.main()
