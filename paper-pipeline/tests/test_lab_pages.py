"""수집 어댑터(선택 기능): 기간 판정, 행 정리, 수집 설정이 없으면 꺼짐. 사람·논문은 지어낸 것이다."""
import datetime
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import lab_pages
import paper_paths

PERIOD = (datetime.date(2024, 11, 17), datetime.date(2026, 11, 17))


class InPeriodTest(unittest.TestCase):
    def test_true(self):
        p = lab_pages.in_period
        self.assertIs(p("2025-03-10", 2025, PERIOD), True)
        self.assertIs(p("2024-11-17", 2024, PERIOD), True)   # 시작일 포함
        self.assertIs(p(None, 2025, PERIOD), True)           # 월 미상 2025
        self.assertIs(p(None, 2026, PERIOD), True)           # 월 미상 2026
        self.assertIs(p("2024-12", 2024, PERIOD), True)

    def test_false(self):
        p = lab_pages.in_period
        self.assertIs(p("2024-11-16", 2024, PERIOD), False)
        self.assertIs(p("2024-10", 2024, PERIOD), False)
        self.assertIs(p(None, 2023, PERIOD), False)
        self.assertIs(p("2026-11-18", 2026, PERIOD), False)

    def test_unknown(self):
        p = lab_pages.in_period
        self.assertEqual(p(None, 2024, PERIOD), "unknown")   # 월 미상 2024
        self.assertEqual(p("2024-11", 2024, PERIOD), "unknown")
        self.assertEqual(p(None, None, PERIOD), "unknown")


class CollectTest(unittest.TestCase):
    def test_collect_rows(self):
        data = {"professor": "홍길동", "lab_url": "https://lab.example.org", "collected_at": "2026-11-17",
                "sources_checked": ["homepage"], "homepage_status": "ok",
                "papers": [{"title": "T", "authors": ["A B"], "year": 2025, "date": None, "venue": "V",
                            "type": "conference", "doi": None, "arxiv": None, "url": None, "pdf_url": None,
                            "found_in": ["homepage"], "note": None}]}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "홍길동.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            rows = lab_pages.collect(d, PERIOD, "example")
        self.assertEqual(len(rows), 1)
        self.assertEqual(set(rows[0]), {"title", "authors", "year", "date", "venue", "type", "doi", "arxiv",
                                        "url", "pdf_url", "source", "professor", "note", "in_period"})
        self.assertEqual((rows[0]["source"], rows[0]["professor"], rows[0]["in_period"]), ("example", "홍길동", True))


class EmptyCollectTest(unittest.TestCase):
    def test_missing_or_empty_collect_folder_stops(self):
        """조사 결과가 없으면 빈 후보 행을 내지 않고 멈춘다(빈 입력으로 등록부를 다시 만들지 않게)."""
        with tempfile.TemporaryDirectory() as d:
            for folder in (Path(d) / "없음", Path(d)):
                with self.assertRaises(SystemExit) as cm:
                    lab_pages.collect(folder, PERIOD, "example")
                self.assertIn("*.json이 없다", str(cm.exception))

    def test_datetime_period_values(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "s.yaml").write_text("period: {from: 2024-11-17 00:00:00, to: 2026-11-17}\n", encoding="utf-8")
            self.assertEqual(lab_pages.load_source(folder=d)["period"], PERIOD)


class CollectionCliOffTest(unittest.TestCase):
    """수집 후처리 CLI(fetch_pdf·merge_pass1·sync_notes 직접 실행)는 수집 설정이 없으면 꺼짐: 등록부를 읽지도 쓰지도 않는다.
    관심 논문 추가가 쓰는 단건 fetch_pdf.fetch에는 이 조건이 없다(기본 기능)."""

    def test_fetch_pdf_main_is_off_without_sources(self):
        import fetch_pdf
        self.assertFalse(paper_paths.config_file("sources").exists())
        with tempfile.TemporaryDirectory() as d, mock.patch.object(fetch_pdf, "REGISTRY", Path(d) / "없는 등록부.json"), \
                mock.patch.object(fetch_pdf, "LOGS", Path(d) / "_logs"), mock.patch("sys.stdout") as out, mock.patch("sys.stderr") as err:
            self.assertEqual(fetch_pdf.main([]), 1)
            self.assertEqual(list(Path(d).iterdir()), [])                                          # 기록을 남기지 않는다
        out.write.assert_not_called()
        self.assertIn("꺼져 있다", "".join(c.args[0] for c in err.write.call_args_list))

    def test_fetch_pdf_main_runs_with_sources(self):
        import fetch_pdf
        src = paper_paths.config_file("sources")
        src.mkdir()
        self.addCleanup(lambda: (src / "example.yaml").unlink() or src.rmdir())
        (src / "example.yaml").write_text("period: {from: 2025-01-01, to: 2025-12-31}\n", encoding="utf-8")
        with tempfile.TemporaryDirectory() as d:
            reg = Path(d) / "registry.json"
            reg.write_text(json.dumps({"papers": [{"citekey": "toy2026paper", "pdf_url": None}]}), encoding="utf-8")
            with mock.patch.object(fetch_pdf, "REGISTRY", reg), mock.patch.object(fetch_pdf, "LOGS", Path(d) / "_logs"), mock.patch("sys.stdout"):
                self.assertEqual(fetch_pdf.main([]), 0)
            self.assertEqual(len(list((Path(d) / "_logs").glob("fetch-*.json"))), 1)

    def test_post_collection_scripts_are_off_without_sources(self):
        import subprocess
        import sys
        for script in ("merge_pass1.py", "sync_notes.py", "fetch_pdf.py"):
            r = subprocess.run([sys.executable, "-B", str(_path.SCRIPTS / script), "--dry-run"] if script != "fetch_pdf.py" else
                               [sys.executable, "-B", str(_path.SCRIPTS / script)], capture_output=True, text=True, encoding="utf-8", timeout=120)
            self.assertEqual((r.returncode, r.stdout), (1, ""), script)
            self.assertIn("수집 기능이 꺼져 있다", r.stderr, script)


class SourceSettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="수집 설정 ")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "sources"

    def test_off_without_settings(self):
        """설정 폴더가 없거나 비었으면 꺼짐(기간을 기본값으로 만들지 않는다). 시험 자료 폴더에도 없다."""
        with self.assertRaises(lab_pages.Off):
            lab_pages.load_source(folder=self.dir)
        self.dir.mkdir()
        with self.assertRaises(lab_pages.Off) as cm:
            lab_pages.load_source(folder=self.dir)
        self.assertIn("examples/sources/example.yaml", str(cm.exception))
        self.assertFalse(paper_paths.config_file("sources").exists())
        with mock.patch("sys.stdout") as out, mock.patch("sys.stderr"):
            self.assertEqual(lab_pages.main([]), 1)
        out.write.assert_not_called()

    def test_example_and_wrong_values(self):
        self.dir.mkdir()
        (self.dir / "example.yaml").write_text((paper_paths.EXAMPLES / "sources" / "example.yaml").read_text("utf-8"), encoding="utf-8")
        src = lab_pages.load_source(folder=self.dir)
        self.assertEqual((src["name"], src["period"]), ("example", (datetime.date(2025, 1, 1), datetime.date(2026, 12, 31))))
        for text, word in (("period: {from: 2026-01-01}", "period.from·to"), ("period: {from: 2026-02-01, to: 2026-01-01}", "보다 늦다"),
                           ("period: {from: '어제', to: 2026-01-01}", "period.from·to"), ("- x", "period.from·to")):
            (self.dir / "example.yaml").write_text(text, encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                lab_pages.load_source(folder=self.dir)
            self.assertIn(word, str(cm.exception), text)
        (self.dir / "other.yaml").write_text("period: {from: 2025-01-01, to: 2025-12-31}", encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            lab_pages.load_source(folder=self.dir)
        self.assertIn("--source", str(cm.exception))
        self.assertEqual(lab_pages.load_source("other", folder=self.dir)["period"][0], datetime.date(2025, 1, 1))


if __name__ == "__main__":
    unittest.main()
