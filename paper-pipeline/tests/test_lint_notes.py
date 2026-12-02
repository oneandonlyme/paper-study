import tempfile
import unittest
from pathlib import Path

import _path  # noqa: F401
import lint_notes

FRONT = """---
type: source
category: paper
status: draft
pipeline: {pipeline}
citekey: "test2025a"
title: "T"
authors: ["A Kim"]
year: 2025
venue: "V"
pdf: "papers/test2025a.pdf"
relevance: 4
depth: pass2
key_results:
  - "결과 하나 | 조건 | p.2"
  - "결과 둘 | 조건 | p.3"
verify:
  quotes: pass
  cross_model: pass
  spin: ok
  rounds: 0
  reason: {reason}
created: "2026-11-18"
---
"""

BODY = """# T

## 핵심 요약

- 결과 하나를 보고한다 (R1) [사실-p.2].
- 근거 행이 없는 사실 문장이다 [사실-p.2].
- 쪽이 다른 사실 문장이다 (C1) [사실-p.3].
- 여러 근거 중 하나가 맞으면 된다 (C1, R1) [사실-p.2].
- 없는 행을 가리킨다 (C9) [사실-p.1].

## 주장-근거표

| ID | 주장 | 태그 | 쪽·표 | 원문 인용 |
|---|---|---|---|---|
| R1 | 결과 하나 | [사실-p.2] | p.2 | result one |
| R2 | 결과 둘 | [사실-p.4] | p.4 | result two |
| C1 | 주장 | [사실-p.1] | p.1 | {korean} |
| C2 | 해석 | [해석] | p.1 | 근거: C1 |

## 관련 지식

[[간격 반복 학습]] [[개념/없는 노트]]
"""


def write(d, pipeline="verified", reason="[]", korean="짧은한국어인용"):
    path = Path(d) / "test2025a.md"
    path.write_text(FRONT.format(pipeline=pipeline, reason=reason) + BODY.format(korean=korean), encoding="utf-8")
    return path


class LintNotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        vault = self.d / "vault" / "개념"
        vault.mkdir(parents=True)
        (vault / "간격 반복 학습.md").write_text("x", encoding="utf-8")
        self.roots = (self.d / "vault",)
        (self.d / "notes").mkdir()
        lint_notes._names.clear()

    def tearDown(self):
        self.tmp.cleanup()
        lint_notes._names.clear()

    def rules(self, **kw):
        issues = lint_notes.lint_note(write(self.d / "notes", **kw), self.roots)
        return [(i["rule"], i.get("detail")) for i in issues]

    def test_key_results_and_fact_rows(self):
        got = self.rules()
        self.assertIn(("key_results_page", "key_results[1] p.3, R2 p.4"), got)
        self.assertNotIn("key_results_count", [r for r, _ in got])
        self.assertEqual([d for r, d in got if r == "fact_without_row"], ["- 근거 행이 없는 사실 문장이다 [사실-p.2]."])
        self.assertEqual([d for r, d in got if r == "fact_row_page_mismatch"], ["p.3, 근거 C1=p.1", "p.1, 근거 C9=p.None"])

    def test_key_results_count(self):
        path = write(self.d / "notes")
        path.write_text(path.read_text(encoding="utf-8").replace('  - "결과 둘 | 조건 | p.3"\n', ""), encoding="utf-8")
        rules = [(i["rule"], i.get("detail")) for i in lint_notes.lint_note(path, self.roots)]
        self.assertIn(("key_results_count", "key_results 1개, R행 2개"), rules)

    def test_broken_link_searches_roots(self):
        """같은 폴더에 없어도 지정한 루트(노트 폴더 등) 아래에 같은 이름이 있으면 깨진 링크가 아니다."""
        got = [d for r, d in self.rules() if r == "broken_link"]
        self.assertEqual(got, ["개념/없는 노트"])
        issues = lint_notes.lint_note(write(self.d / "notes"), ())          # 루트 없음: 같은 폴더만 본다
        self.assertEqual([i["detail"] for i in issues if i["rule"] == "broken_link"],
                         ["간격 반복 학습", "개념/없는 노트"])

    def test_needs_fix_reason(self):
        """X2: needs-fix인데 verify.reason이 비어 있으면 보고한다."""
        self.assertIn("needs_fix_without_reason", [r for r, _ in self.rules(pipeline="needs-fix")])
        self.assertNotIn("needs_fix_without_reason", [r for r, _ in self.rules(pipeline="needs-fix", reason="[note_spin]")])
        self.assertNotIn("needs_fix_without_reason", [r for r, _ in self.rules(pipeline="verified")])

    def test_long_korean_quote(self):
        """X3: 한글 인용이 공백을 뺀 100자를 넘으면 경고. 공백은 세지 않는다."""
        self.assertNotIn("long_korean_quote", [r for r, _ in self.rules(korean="가" * 100 + " " * 30)])
        got = [d for r, d in self.rules(korean="가나 " * 50 + "다") if r == "long_korean_quote"]
        self.assertEqual(got, ["공백 제외 101자"])


if __name__ == "__main__":
    unittest.main()
