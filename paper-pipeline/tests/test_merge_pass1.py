import json
import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
import merge_pass1


def pass1(citekey, **kw):
    c = {"text": "t", "basis": "초록"}
    base = {"citekey": citekey, "basis_scope": "서지+초록", "abstract_only": True,
            "five_c": {k: dict(c) for k in merge_pass1.FIVE_C}, "relevance": 4,
            "relevance_reason": "LLM 보안 일반이다. 경계(3/4)", "depth": "pass2", "judged_at": "2026-11-18",
            "evidence": "abstract"}
    return {**base, **kw}


class MergePass1Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, citekey, data):
        (self.cache / citekey).mkdir(exist_ok=True)
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        (self.cache / citekey / "pass1.json").write_text(text, encoding="utf-8")

    def test_merge_fields_and_summary(self):
        self.put("a", pass1("a"))
        self.put("b", pass1("b", basis_scope="서지", relevance=1, depth="skip", evidence=None,
                            relevance_reason="무관하다.", evidence_note="제목만 근거"))
        self.put("c", pass1("c", relevance=3, depth="pass2"))               # depth 규칙 위반
        self.put("d", "{not json")
        self.put("zz", pass1("zz"))                                         # registry에 없음
        registry = {"papers": [
            {"citekey": k, "in_period": True, "status": "ingested"} for k in ("a", "b", "c", "d", "e")
        ] + [{"citekey": "x", "in_period": False, "status": "ingested"}]}
        s = merge_pass1.merge(registry, self.cache)
        p = {q["citekey"]: q for q in registry["papers"]}
        self.assertEqual((p["a"]["relevance"], p["a"]["depth"], p["a"]["boundary"], p["a"]["status"]),
                         (4, "pass2", "3/4", "screened"))
        self.assertEqual((p["b"]["evidence"], p["b"]["evidence_note"], p["b"]["boundary"]),
                         ("title_only", "제목만 근거", None))          # evidence 없으면 basis_scope로 채움
        self.assertIn("depth가 관련도 규칙과 다름", p["c"]["pass1_error"])
        self.assertEqual(p["c"]["status"], "ingested")                       # 오류가 있으면 screened로 바꾸지 않음
        self.assertIn("JSON 읽기 실패", p["d"]["pass1_error"])
        self.assertEqual((s["merged"], s["missing"], s["orphans"], s["screened"]), (4, ["e"], ["zz"], 2))
        self.assertEqual(sorted(s["errors"]), ["c", "d"])
        self.assertNotIn("relevance", p["x"])                                # 기간 밖은 missing에도 안 셈

    def test_validate_rules(self):
        self.assertEqual(merge_pass1.validate(pass1("a"), "a"), [])
        self.assertEqual(merge_pass1.validate(pass1("a", relevance=5, depth="pass3"), "a"), [])
        bad = pass1("b", relevance=True, abstract_only=False)
        errs = merge_pass1.validate(bad, "a")
        self.assertTrue(any("relevance 값 오류" in e for e in errs))
        self.assertTrue(any("abstract_only" in e for e in errs))
        self.assertTrue(any("citekey 불일치" in e for e in errs))
        self.assertTrue(merge_pass1.validate(pass1("a", basis_scope="서지"), "a"))  # evidence와 basis_scope 불일치
        no_c = pass1("a")
        no_c["five_c"].pop("clarity")
        self.assertIn("five_c.clarity 형식 오류", merge_pass1.validate(no_c, "a"))
        self.assertEqual(merge_pass1.validate(pass1("a", basis_scope="서지+초록+본문", abstract_only=False,
                                                    evidence="fulltext"), "a"), [])

    def test_unknown_keys_and_boundary(self):
        d, unknown = merge_pass1.normalize(pass1("a", extra_flag=1))
        self.assertEqual(unknown, ["extra_flag"])
        self.assertEqual(merge_pass1.boundary("기준표 4점이다. 경계 (4／5)".replace("／", "/")), "4/5")
        self.assertEqual(merge_pass1.boundary("신뢰 경계를 넘는 공격 경로"), None)  # 단어 '경계'는 표기가 아님


if __name__ == "__main__":
    unittest.main()
