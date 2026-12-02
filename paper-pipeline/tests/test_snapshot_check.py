"""전환 전후 대조 도구(tools/snapshot_check.py): 이 설치의 측정(위치·맥락 글·건수·주간), 해시 목록(링크는 따라가지 않음), 비교(의도한 차이 분리), 쓰기 없음."""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
import paper_paths as paths

spec = importlib.util.spec_from_file_location("snapshot_check", paths.REPO / "tools" / "snapshot_check.py")
sc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sc)


class MeasureTests(unittest.TestCase):
    def test_measure_this_install_reads_settings_places(self):
        before = sorted(paths.LIBRARY.rglob("*"))
        got = sc.measure(paths.REPO, os.sys.executable, os.sys.executable, "2027-01-04", reading=False)
        self.assertEqual(sorted(paths.LIBRARY.rglob("*")), before)                          # 쓰지 않는다
        self.assertEqual(got["layout"], "new")
        p = got["places"]
        self.assertEqual((p["papers"], p["records"], p["results"], p["notes"], p["web"], p["read_notes"], p["read_weekly"]),
                         tuple(str(x) for x in (paths.PAPERS, paths.RECORDS, paths.NOTES, paths.EXPORTS, paths.WEB, paths.EXPORTS)) + (None,))
        self.assertEqual(p["registry"], p["web_registry"])                                  # 실행기와 웹이 같은 등록부
        self.assertEqual({k: sorted(v) for k, v in got["context"].items()},
                         {k: ["chars", "sha256"] for k in ("research_summary", "codebook_pass1[0]", "codebook_pass1[1]", "codebook_fields")})
        self.assertIsNone(got["weekly"])                                                    # 커리큘럼이 없으면 주간은 재지 않는다
        self.assertIn("papers", got["counts"])


class HashCompareTests(unittest.TestCase):
    def test_hashes_mark_links_and_compare_separates_intended(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "자료 폴더"
            (root / "하위").mkdir(parents=True)
            (root / "하위" / "a.txt").write_text("가", encoding="utf-8")
            if os.name != "nt":
                (root / "링크").symlink_to(root / "하위", target_is_directory=True)
            got = sc.hashes([root])
        self.assertEqual(got["자료 폴더/하위/a.txt"], hashlib.sha256("가".encode("utf-8")).hexdigest())
        if os.name != "nt":
            self.assertEqual(got["자료 폴더/링크"], "링크")
        before = {"layout": "old", "places": {"papers": "/a"}, "config": {"research": "/old/guide.md"}, "context": {"r": {"sha256": "1"}}}
        after = {"layout": "new", "places": {"papers": "/a"}, "config": {"research": "/new/research.md"}, "context": {"r": {"sha256": "1"}}}
        self.assertEqual(sc.compare(before, after), ([], [("config.research", "/old/guide.md", "/new/research.md")]))
        after["context"]["r"]["sha256"] = "2"
        self.assertEqual(sc.compare(before, after)[0], [("context.r.sha256", "1", "2")])

    def test_missing_folders_and_errors_are_not_same(self):
        with tempfile.TemporaryDirectory() as d:
            for bad in ([Path(d) / "없음"], [Path(d) / "a" / "x", Path(d) / "b" / "x"]):
                for p in bad:
                    p.parent.mkdir(exist_ok=True)
                if bad[0].name == "x":
                    for p in bad:
                        p.mkdir()
                with self.assertRaises(SystemExit):
                    sc.hashes(bad)
            a, b = Path(d) / "전.json", Path(d) / "후.json"
            same_error = {"context": {"r": {"error": "StageError: 없음"}}}
            a.write_text(json.dumps(same_error), encoding="utf-8")
            b.write_text(json.dumps(same_error), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(sc.main(["compare", str(a), str(b)]), 2)                    # 같은 오류끼리도 '같음'이 아니다
        self.assertEqual(sc.compare({"places": {"x": None}}, {"places": {}})[0], [("places.x", None, sc.MISSING)])

    def test_cli_compare_and_out_never_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / "전.json", Path(d) / "후.json"
            a.write_text(json.dumps({"places": {"web": "/w"}}), encoding="utf-8")
            b.write_text(json.dumps({"places": {"web": "/x"}}), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(sc.main(["compare", str(a), str(b)]), 1)
                self.assertEqual(sc.main(["compare", str(a), str(a)]), 0)
            self.assertIn("다름 places.web: /w → /x", out.getvalue())
            with self.assertRaises(FileExistsError):
                sc.main(["hashes", d, "--out", str(a)])
            self.assertEqual(json.loads(a.read_text("utf-8")), {"places": {"web": "/w"}})


if __name__ == "__main__":
    unittest.main()
