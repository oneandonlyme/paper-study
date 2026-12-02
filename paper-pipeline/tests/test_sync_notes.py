import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
import sync_notes

NOTE = """---
type: source
status: {status}
pipeline: {pipeline}       # 주석은 무시된다
citekey: "{citekey}"
verify:
  quotes: {quotes}
  cross_model: pass
  spin: flag
  rounds: 2
  checked: 2026-11-18
---
본문
"""


def note(d, citekey, pipeline="verified", status="draft", quotes="pass"):
    (Path(d) / f"{citekey}.md").write_text(
        NOTE.format(citekey=citekey, pipeline=pipeline, status=status, quotes=quotes), encoding="utf-8")


class SyncNotesTest(unittest.TestCase):
    def test_sync_status_and_verify(self):
        registry = {"papers": [{"citekey": k, "status": "screened"} for k in ("a", "b", "c", "d", "e")]}
        registry["papers"][4]["status"] = "compiled"
        with tempfile.TemporaryDirectory() as d:
            note(d, "a")
            note(d, "b", pipeline="needs-fix")
            note(d, "c", status="reviewed")
            note(d, "d", pipeline="done")                     # 허용 값 밖
            note(d, "e", status="reviewed")                   # compiled는 그대로
            note(d, "zz")                                     # registry에 없음
            note(d, "f", quotes="fail")
            (Path(d) / "등록부.md").write_text("---\ntype: registry\n---\n", encoding="utf-8")
            registry["papers"].append({"citekey": "f", "status": "noted"})
            out = sync_notes.sync(registry, d)
        p = {x["citekey"]: x for x in registry["papers"]}
        self.assertEqual([p[k]["status"] for k in "abcdef"],
                         ["verified", "needs-fix", "reviewed", "screened", "compiled", "verified"])
        self.assertEqual(p["a"]["verify"], {"quotes": "pass", "cross_model": "pass", "spin": "flag", "rounds": 2,
                                            "checked": "2026-11-18"})
        self.assertEqual((out["notes"], out["orphans"], out["unchanged"]), (7, ["zz"], 0))
        self.assertEqual(len(out["warnings"]), 2)                         # d 값 오류, f verify 불일치
        self.assertIn({"citekey": "b", "from": "screened", "to": "needs-fix"}, out["updated"])

    def test_second_run_is_unchanged(self):
        registry = {"papers": [{"citekey": "a", "status": "screened"}]}
        with tempfile.TemporaryDirectory() as d:
            note(d, "a")
            sync_notes.sync(registry, d)
            out = sync_notes.sync(registry, d)
        self.assertEqual((out["updated"], out["unchanged"]), ([], 1))


if __name__ == "__main__":
    unittest.main()
