"""paper_run.py 테스트. 모델 호출(call_claude·call_codex)은 모의 함수로 바꾼다(네트워크·API 호출 없음)."""
import contextlib
import hashlib
import io
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

import _path  # noqa: F401
import paper_run as pr
REAL_CALL_CLAUDE = pr.call_claude                       # 모의로 바꾸기 전 원래 함수(결과 JSON 해석 시험용)
REAL_CALL_CODEX = pr.call_codex

CK = "toy2026bench"
PAGE_LINES = {
    1: ["GARBLE: A fictional benchmark for testing only.", "We propose a toy method that",
        "reduces the error rate from 40% to 10% on the toy dataset."],
    2: ["Results: the toy method achieves 90% accuracy on ToySet", "with five runs.",
        "Limitations: we only evaluate one dataset."],
}
NOTE = """---
type: source
category: paper
status: draft
pipeline: noted
citekey: toy2026bench
title: "Toy"
authors: [A]
year: 2026
venue: "Toy Conf"
doi: ""
arxiv: ""
pdf: "PDFPATH"
relevance: 3
depth: skip
key_results:
  - "정확도 90% | ToySet, 5회 | p.R1PAGE"
limitations:
  - "(저자) 데이터셋 1개 | p.2"
verify:
  quotes: pending        # pending | pass | fail
  cross_model: pending
  spin: pending
  rounds: 0
  checked: ""
  reason: []
created: ""
---

# Toy

## 핵심 요약

- 제안 방법은 ToySet에서 정확도 90%다 (R1) [사실-p.R1PAGE]

## 주장-근거표

| ID | 주장 | 태그 | 쪽·표 | 원문 인용 |
|---|---|---|---|---|
| R1 | 정확도 90% | [사실-p.R1PAGE] | p.R1PAGE | the toy method achieves 90% accuracy on ToySet |
| C1 | 오류율 감소 | [사실-p.1] | p.1 | reduces the error rate from 40% to 10% |
| C2 | 한계는 데이터셋 1개 | [사실-p.2] | p.2 | we only evaluate one dataset |

## 한계

- (저자) 데이터셋 1개 (C2) [사실-p.2]

## Spin 점검

- 일반화 범위: ok — 데이터셋 1개 [해석]
- 비교 기준선: ok — 설명 [해석]
- 반복 횟수·분산: ok — 5회 [해석]
- 인과 주장: na — 해당 없음 [해석]

## 검증 기록

| 게이트 | 결과 | 세부 | 일자 |
|---|---|---|---|
| ① 인용 대조 (check_quotes) |  |  |  |
| ② 교차 검증 (Codex) |  |  |  |
| ③ Spin 점검 (spin-check) |  |  |  |

### 사용자 표본 대조

| 순번 | 주장 ID | 쪽 | 결과 | 메모 |
|---|---|---|---|---|
| 1 |  |  |  |  |
| 2 |  |  |  |  |
| 3 |  |  |  |  |

## 나의 해석

## 관련 지식
"""
EXTRACT = {"citekey": CK, "results": [{"id": "V1", "metric": "accuracy", "value": "90%", "condition": "ToySet",
                                       "page": 2, "evidence_quote": "achieves 90% accuracy on ToySet"}],
           "conclusions": [], "notes": ""}
MISMATCH = {"type": "condition_mismatch", "note_ref": "R1", "note_value": "정확도 90%", "verifier_ref": "V1",
            "verifier_value": "ToySet, five runs", "page": 2, "evidence_quote": "achieves 90% accuracy on ToySet",
            "reason": "조건 누락(가상)"}
SPIN_OK = {"citekey": CK, "paper": [{"aspect": a, "verdict": "ok", "claim_page": None, "claim_quote": None,
                                     "result_page": None, "result_quote": None, "reason": "ok"} for a in pr.ASPECTS],
           "note_flags": []}


def make_pdf(path):
    doc = pymupdf.open()
    for n in (1, 2):
        page = doc.new_page()
        for i, line in enumerate(PAGE_LINES[n]):
            page.insert_text((50, 72 + 20 * i), line, fontsize=10)
    doc.save(path)


# 1단계에서 Codex가 pages.txt를 읽는 명령(가짜). Windows는 정해진 PowerShell 꼴만 통과한다(paper_run.windows_read_ok)
STAGE1_READ = "Get-Content -Encoding utf8 -LiteralPath pages.txt" if os.name == "nt" else "/bin/zsh -lc 'cat pages.txt'"


def yaml_path(p):
    """노트 frontmatter의 큰따옴표 안에 넣을 경로(Windows의 \\U 같은 역슬래시가 YAML 이스케이프로 읽히지 않게)."""
    return json.dumps(str(p))[1:-1]

class Models:
    """모의 모델. 호출 순서·횟수를 기록한다. 동작은 속성으로 바꾼다."""

    def __init__(self, note):
        self.note, self.calls = note, []
        self.compare_mismatches = lambda r: []
        self.spin = lambda: SPIN_OK
        self.reread = lambda prompt, note: note
        self.stage1_commands = [STAGE1_READ]
        self.fail_on = None                     # (종류, 예외)
        self.compare_refs = None                # None = 노트의 필수 비교 위치 전부
        self.recheck_checked = None             # None = 요청한 점검 대상 전부
        self.safety_stops = {}                  # 종류 → claude 결과 safety_stops 값

    def claude(self, prompt, workdir, log_path, model, timeout):
        kind = ("reread" if "<targets>" in prompt else "read" if prompt.startswith("# Pass2") else
                "recheck" if prompt.startswith("# Spin 재점검") else "spin" if prompt.startswith("# Spin 점검") else "?")
        self.calls.append(kind)
        Path(log_path).write_text("mock", encoding="utf-8")
        if self.fail_on and self.fail_on[0] == kind:
            raise self.fail_on[1]
        if kind == "read":
            text = self.note
        elif kind == "reread":
            cur = re.search(r"\n<current_note>\n(.*)\n</current_note>", prompt, re.S).group(1)
            text = self.reread(prompt, cur) + "\n" + pr.REREAD_MARK + '\n[{"id": "R1", "action": "유지", "reason": "가상"}]'
        elif kind == "spin":
            s = self.spin()
            text = s if isinstance(s, str) else json.dumps(s)
        else:
            prior = json.loads(re.search(r"\n<prior_flags>\n(.*?)\n</prior_flags>", prompt, re.S).group(1))
            r = int(re.search(r"- 라운드: (\d+)", prompt).group(1))
            asked = re.findall(r"- 점검 대상: (.*)", prompt)[-1]              # 지시문 본문 예시 줄 다음의 실제 값
            note = re.search(r"\n<note>\n(.*?)\n</note>", prompt, re.S).group(1)
            refs = [x for x in ([] if asked == "없음" else asked.split(", ")) + [f["note_ref"] for f in prior]
                    if x in pr.note_refs(note)[1]]
            checked = self.recheck_checked if self.recheck_checked is not None else list(dict.fromkeys(refs))
            text = json.dumps({"citekey": CK, "round": r, "checked_refs": checked,
                               "prior_flags": [{**f, "status": "resolved"} for f in prior], "new_flags": []})
        return {"text": text, "session_id": f"s{len(self.calls)}", "models": ["mock-claude"], "cost_usd": 0,
                "duration_ms": 1, "num_turns": 1, "permission_denials": [], "model_usage": {}, "usage": {},
                "argv": ["claude"], "safety_stops": self.safety_stops.get(kind, 0)}

    def codex(self, workdir, prompt_arg, stdin_text, schema, out_path, log_path, model, effort, timeout):
        kind = "stage1" if "[1단계]" in prompt_arg else "stage2"
        self.calls.append(kind)
        Path(log_path).write_text("mock", encoding="utf-8")
        if self.fail_on and self.fail_on[0] == kind:
            raise self.fail_on[1]
        if kind == "stage1":
            data, cmds = EXTRACT, self.stage1_commands
        else:
            r = sum(c == "stage2" for c in self.calls) - 1
            refs = self.compare_refs if self.compare_refs is not None else \
                pr.note_refs((Path(workdir) / "note.md").read_text("utf-8"))[0]
            data = {"citekey": CK, "compared_refs": refs, "mismatches": self.compare_mismatches(r)}
            cmds = ["/bin/zsh -lc 'cat note.md'"]
        Path(out_path).write_text(json.dumps(data), encoding="utf-8")
        return {"header": {"model": model, "sandbox": "read-only"},
                "commands": [{"command": c, "cwd": str(workdir)} for c in cmds], "tokens_used": "1", "argv": ["codex"]}


class PaperRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.runs, self.out, cache, self.notes = t / "runs", t / "out", t / "cache", t / "notes"
        papers = t / "papers"
        for d in (cache / CK, self.notes, papers):
            d.mkdir(parents=True)
        self.pdf = papers / f"{CK}.pdf"
        make_pdf(self.pdf)
        (cache / CK / "pass1.json").write_text(json.dumps({"citekey": CK, "relevance": 3, "depth": "skip"}), "utf-8")
        (cache / CK / "meta.json").write_text(json.dumps({"citekey": CK, "title": "GARBLE"}), "utf-8")
        self.note = NOTE.replace("PDFPATH", yaml_path(self.pdf)).replace("R1PAGE", "2")
        self.models = Models(self.note)
        patches = [mock.patch.object(pr, k, v) for k, v in
                   (("RUNS", self.runs), ("OUT_RUNS", self.out), ("CACHE", cache), ("NOTES_DIR", self.notes),
                    ("PAPERS", papers), ("REGISTRY", t / "no-registry.json"), ("tool_versions", lambda: {}),
                    ("call_claude", self.models.claude), ("call_codex", self.models.codex))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def main(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = pr.main(list(argv))
        return code, json.loads(buf.getvalue())

    def state(self, run_id):
        return json.loads((self.runs / run_id / "state.json").read_text("utf-8"))

    def test_read_verified_and_independence_logged(self):
        code, out = self.main("read", CK)
        self.assertEqual(code, 0)
        st = self.state(out["run_id"])
        self.assertEqual(st["status"], "verified")
        self.assertEqual(self.models.calls, ["stage1", "read", "stage2", "spin"])     # 1단계가 독해보다 먼저
        note = Path(out["note"]).read_text("utf-8")
        self.assertEqual(Path(out["note"]).parent, self.out / out["run_id"])
        for line in ("status: draft", "pipeline: verified", "  quotes: pass", "  cross_model: pass", "  spin: ok",
                     "  rounds: 0", "  reason: []"):
            self.assertIn(line, note)
        self.assertNotIn("reviewed", re.search(r"^status: .*$", note, re.M).group(0))
        self.assertRegex(note, r"\| 1 \| (R1|C1|C2) \| p\.\d \|")             # 사용자 표본 칸
        ind = st["independence"]
        self.assertEqual([f["name"] for f in ind["workdir_files"]], ["pages.txt"])
        self.assertEqual(ind["run_notes_at_lock"], [])
        self.assertEqual(ind["extract_sha256"],
                         hashlib.sha256((self.runs / out["run_id"] / "verify/verify-extract.json").read_bytes()).hexdigest())
        prompt1 = (self.runs / out["run_id"] / "prompts/codex-extract.1.txt").read_text("utf-8")
        self.assertNotIn("주장-근거표\n", prompt1.split("<stdin>")[0])
        self.assertNotIn("| R1 | 정확도 90%", prompt1)
        report = Path(out["report"]).read_text("utf-8")
        self.assertIn("사용자 검토가 아니다", report)
        self.assertIn(f"paper_run.py sha256 {pr.sha(pr.__file__)[:12]}", report)          # 실행 코드 판
        self.assertEqual(len(st["code_runs"]), 1)

    def test_paths_fit_windows(self):
        import _path
        self.models.compare_mismatches = lambda r: [MISMATCH]
        self.assertEqual(self.main("read", CK)[0], 1)                                  # 재독해 2회까지 간 가장 긴 실행
        _path.check_windows_lengths(self, self.runs, self.out, CK)

    def test_max_two_rereads_then_needs_fix(self):
        self.models.compare_mismatches = lambda r: [MISMATCH]
        code, out = self.main("read", CK)
        self.assertEqual(code, 1)
        self.assertEqual(self.models.calls.count("read") + self.models.calls.count("reread"), 3)   # r0 + 재독해 2회
        self.assertEqual(self.models.calls.count("reread"), 2)
        st = self.state(out["run_id"])
        self.assertEqual(st["status"], "needs-fix")
        self.assertEqual(st["result"]["reasons"], ["cross_model"])
        note = Path(out["note"]).read_text("utf-8")
        self.assertIn("pipeline: needs-fix", note)
        self.assertIn("  reason: [cross_model]", note)
        self.assertIn("  rounds: 2", note)
        self.assertEqual(st["result"]["remaining"][0]["ref"], "R1")

    def test_unverified_evidence_is_recorded_not_blocking(self):
        bad = {**MISMATCH, "evidence_quote": "accuracy of 99.9% on all benchmarks"}       # 원문에 없는 근거
        self.models.compare_mismatches = lambda r: [bad, {**MISMATCH, "type": "omitted_in_note", "note_ref": None}]
        code, out = self.main("read", CK)
        self.assertEqual(code, 0)
        rec = self.state(out["run_id"])["result"]["records"]
        self.assertEqual(sorted(r["record_reason"] for r in rec), sorted(["기록만(omitted_in_note)", "검증자 근거 미확인"]))

    def test_model_failure_is_not_recorded_as_success(self):
        self.models.fail_on = ("stage2", pr.StageError("model_call_failed", "codex rc=1: usage limit"))
        code, out = self.main("read", CK)
        self.assertEqual(code, 2)
        st = self.state(out["run_id"])
        self.assertEqual((st["status"], st["failure"]["stage"], st["failure"]["code"]),
                         ("failed", "codex-compare-r0", "model_call_failed"))
        self.assertIsNone(st["result"])
        files = sorted(p.name for p in (self.out / out["run_id"]).iterdir())
        self.assertNotIn(f"{CK}.md", files)
        self.assertNotIn("report.md", files)
        self.assertTrue(files[0].startswith("status-"))
        self.assertIn("성공(verified)으로 기록하지 않았고", (self.out / out["run_id"] / files[0]).read_text("utf-8"))

    def test_invalid_json_fails_then_resume_skips_done_stages(self):
        self.models.spin = lambda: "이건 JSON이 아니다"
        code, out = self.main("read", CK)
        self.assertEqual(code, 2)
        st = self.state(out["run_id"])
        self.assertEqual((st["failure"]["stage"], st["failure"]["code"]), ("spin-r0", "invalid_output"))
        self.assertEqual(self.models.calls.count("spin"), 2)                         # 형식 오류는 1회만 다시 부름
        self.models.spin = lambda: SPIN_OK
        code, out2 = self.main("resume", out["run_id"])
        self.assertEqual(code, 0)
        self.assertEqual(self.models.calls.count("read"), 1)                         # 완료 단계는 다시 부르지 않음
        self.assertEqual(self.models.calls.count("stage1"), 1)
        self.assertEqual(self.models.calls.count("stage2"), 1)
        self.assertEqual(self.state(out["run_id"])["stages"]["spin-r0"]["attempts"], 2)
        code, out3 = self.main("resume", out["run_id"])                              # 끝난 실행은 그대로
        self.assertEqual((code, len(self.models.calls)), (0, 6))

    def test_interrupt_then_resume(self):
        self.models.fail_on = ("stage2", KeyboardInterrupt())
        code, out = self.main("read", CK)
        self.assertEqual(code, 2)
        st = self.state(out["run_id"])
        self.assertEqual((st["status"], st["stages"]["codex-compare-r0"]["status"]), ("interrupted", "interrupted"))
        self.models.fail_on = None
        code, _ = self.main("resume", out["run_id"])
        self.assertEqual(code, 0)
        self.assertEqual(self.models.calls.count("stage1"), 1)

    def test_verify_keeps_input_note_and_never_writes_reviewed(self):
        src = self.notes / f"{CK}.md"
        src.write_text(self.note.replace("status: draft", "status: reviewed"), "utf-8")
        before = (src.read_bytes(), sorted(p.name for p in self.notes.iterdir()))
        self.models.compare_mismatches = lambda r: [MISMATCH] if r == 0 else []
        code, out = self.main("verify", str(src))
        self.assertEqual(code, 0)
        self.assertEqual((src.read_bytes(), sorted(p.name for p in self.notes.iterdir())), before)
        st = self.state(out["run_id"])
        self.assertTrue(st["result"]["input_unchanged"])
        self.assertEqual(self.models.calls, ["stage1", "stage2", "spin", "reread", "stage2", "recheck"])
        new = Path(out["note"]).read_text("utf-8")
        self.assertIn("status: draft", new)
        self.assertIn("  rounds: 1", new)
        self.assertNotEqual(Path(out["note"]).resolve(), src.resolve())
        self.assertEqual(Path(st["independence"]["notes_checked_absent"][0]).name, "input.md")

    def test_reread_outside_targets_fails(self):
        self.models.compare_mismatches = lambda r: [MISMATCH]
        self.models.reread = lambda prompt, note: note.replace("| C2 | 한계는 데이터셋 1개", "| C2 | 한계를 바꿈")
        code, out = self.main("read", CK)
        self.assertEqual(code, 2)
        st = self.state(out["run_id"])
        self.assertEqual((st["failure"]["stage"], st["failure"]["code"]), ("reread-r1", "invalid_output"))
        self.assertIn("대상 밖", st["failure"]["detail"])

    def test_reread_may_add_condition_row(self):
        self.models.compare_mismatches = lambda r: [MISMATCH] if r == 0 else []
        row = "| C3 | 5회 실행 조건 | [사실-p.2] | p.2 | with five runs |"
        self.models.reread = lambda prompt, note: note.replace("| C2 | 한계는 데이터셋 1개 | [사실-p.2] | p.2 | "
                                                               "we only evaluate one dataset |",
                                                               "| C2 | 한계는 데이터셋 1개 | [사실-p.2] | p.2 | "
                                                               "we only evaluate one dataset |\n" + row)
        code, out = self.main("read", CK)
        self.assertEqual(code, 0)
        rr = json.loads((self.runs / out["run_id"] / "steps/reread-r1.json").read_text("utf-8"))
        self.assertEqual(rr["added_rows"], ["C3"])
        self.assertIn("C3", rr["check_refs"])

    def test_tampered_extract_is_detected(self):
        def read_and_tamper(prompt, workdir, log_path, model, timeout, orig=self.models.claude):
            res = orig(prompt, workdir, log_path, model, timeout)
            if prompt.startswith("# Pass2"):
                f = Path(workdir).parent.parent / "verify/verify-extract.json"
                f.write_text(f.read_text("utf-8").replace("90%", "95%"), "utf-8")
            return res
        with mock.patch.object(pr, "call_claude", read_and_tamper):
            code, out = self.main("read", CK)
        self.assertEqual(code, 2)
        self.assertEqual(self.state(out["run_id"])["failure"]["code"], "integrity")

    def test_stage1_reading_outside_workdir_fails(self):
        self.models.stage1_commands = [STAGE1_READ, "/bin/zsh -lc 'cat ../../notes/x.md'"]
        code, out = self.main("read", CK)
        self.assertEqual(code, 2)
        st = self.state(out["run_id"])
        self.assertEqual((st["failure"]["stage"], st["failure"]["code"]), ("codex-extract", "independence"))
        self.assertNotIn("read", self.models.calls)

    def test_stage1_reading_any_settings_place_fails(self):
        """설정의 모든 위치(적은 값·실제 경로)와 다른 디스크(/Volumes·/mnt·/media)를 읽는 1단계 명령은 independence로 멈춘다."""
        s = pr.SETTINGS                                                                     # 이 시험 묶음은 pr.PAPERS 등을 임시 폴더로 바꿔 끼운다 → 설정 값으로 본다
        for place in (s["papers_dir"], s["records_dir"], s["results_dir"], s["results_dir"] / "runs", s["notes_dir"], s["web_dir"], *s["written"], "/Volumes/", "/mnt/", "/media/"):
            self.assertIn(str(place), pr.STAGE1_FORBIDDEN)
        self.assertNotIn("library", pr.STAGE1_FORBIDDEN)                                   # 정상 명령이 걸리지 않게 낱말은 넣지 않는다
        self.models.stage1_commands = [STAGE1_READ, "/bin/zsh -lc 'cat /mnt/data/notes/x.txt'"]
        code, out = self.main("read", CK)
        self.assertEqual(code, 2)
        self.assertEqual(self.state(out["run_id"])["failure"]["code"], "independence")

    def test_near_page_fixed_without_round(self):
        self.models.note = NOTE.replace("PDFPATH", yaml_path(self.pdf)).replace("R1PAGE", "1")   # 인용은 p.2에 있음
        code, out = self.main("read", CK)
        rr = json.loads((self.runs / out["run_id"] / "steps/read-r0.json").read_text("utf-8"))
        self.assertEqual(rr["near_page_fixes"], [{"id": "R1", "from": 1, "to": 2}])
        g = json.loads((self.runs / out["run_id"] / "steps/gate1-r0.json").read_text("utf-8"))
        self.assertEqual(g["summary"]["near_page"], 0)
        self.assertEqual(g["total"], g["summary"]["exact"])

    def test_existing_run_dir_is_not_overwritten(self):
        class Fixed(pr.datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 11, 18, 12, 0, 0)
        with mock.patch.object(pr.datetime, "datetime", Fixed):
            inputs = {"pdf": str(self.pdf), "pdf_sha256": "x"}
            pr.create_run("read", CK, inputs, pr.DEFAULTS | {"timeout": 1})
            with self.assertRaises(FileExistsError):
                pr.create_run("read", CK, inputs, pr.DEFAULTS | {"timeout": 1})

    # ── 독립 검토 F1: 재개 무결성 ──
    def test_f1_resume_after_note_tampering_fails_integrity(self):
        self.models.spin = lambda: "이건 JSON이 아니다"
        code, out = self.main("read", CK)
        self.assertEqual(code, 2)
        note = self.runs / out["run_id"] / "notes/note-r0.md"
        note.write_text(note.read_text("utf-8").replace("reduces the error rate from 40% to 10%",
                                                        "FABRICATED QUOTATION NO SOURCE"), "utf-8")
        self.models.spin = lambda: SPIN_OK
        n_calls = len(self.models.calls)
        code, _ = self.main("resume", out["run_id"])
        st = self.state(out["run_id"])
        self.assertEqual((code, st["status"], st["failure"]["code"]), (2, "failed", "integrity"))
        self.assertIn("notes/note-r0.md", st["failure"]["detail"])
        self.assertEqual(len(self.models.calls), n_calls)                    # 모델을 다시 부르지 않음
        self.assertIsNone(st["result"])
        self.assertFalse((self.out / out["run_id"] / f"{CK}.md").exists())
        self.assertIn("FABRICATED", note.read_text("utf-8"))                 # 증거를 고치지 않음

    def test_f1_resume_after_input_pdf_or_verify_note_change_fails(self):
        src = self.notes / f"{CK}.md"
        src.write_text(self.note, "utf-8")
        self.models.fail_on = ("stage2", pr.StageError("model_call_failed", "가상 실패"))
        code, out = self.main("verify", str(src))
        self.assertEqual(code, 2)
        src.write_text(self.note + "\n추가 문장\n", "utf-8")                 # 원래 노트가 실행 뒤 바뀜
        self.models.fail_on = None
        code, _ = self.main("resume", out["run_id"])
        st = self.state(out["run_id"])
        self.assertEqual((code, st["failure"]["code"]), (2, "integrity"))
        self.assertIn("원래 노트", st["failure"]["detail"])

    # ── 독립 검토 F2: 비교·재점검 범위 ──
    def test_f2_empty_compare_coverage_is_not_verified(self):
        self.models.compare_refs = []
        code, out = self.main("read", CK)
        st = self.state(out["run_id"])
        self.assertEqual((code, st["status"], st["failure"]["stage"], st["failure"]["code"]),
                         (2, "failed", "codex-compare-r0", "invalid_output"))
        self.assertIn("compared_refs 누락", st["failure"]["detail"])
        self.assertEqual(self.models.calls.count("stage2"), 2)              # 형식 오류 1회 다시 부른 뒤 실패

    def test_f2_compare_duplicate_or_unknown_refs_rejected(self):
        full = pr.note_refs(self.note)[0]
        for refs, word in ((full + ["R1"], "중복"), (full + ["C99"], "노트에 없는 위치")):
            with self.subTest(word=word):
                with self.assertRaises(pr.OutputError) as cm:
                    pr.check_compare({"citekey": CK, "compared_refs": refs, "mismatches": []}, CK, self.note)
                self.assertIn(word, str(cm.exception))
        with self.assertRaises(pr.OutputError):
            pr.check_compare({"citekey": CK, "compared_refs": full, "mismatches": [{**MISMATCH, "note_ref": "C99"}]},
                             CK, self.note)

    def test_h1_out_of_schema_verifier_output_codex_path(self):
        """Codex 검토 H1(기본 Codex 검증에도 같은 로컬 스키마 검사, argv는 그대로): enum 밖 type은 형식 오류 → 1회 다시 → invalid_output."""
        self.models.compare_mismatches = lambda r: [{**MISMATCH, "type": "condition-mismach"}]
        code, out = self.main("read", CK)
        st = self.state(out["run_id"])
        self.assertEqual((code, st["status"], st["failure"]["code"]), (2, "failed", "invalid_output"))
        self.assertEqual(self.models.calls.count("stage2"), 2)
        full = pr.note_refs(self.note)[0]
        for bad, word in (({**EXTRACT, "results": [{**EXTRACT["results"][0], "page": "2"}]}, "results[0].page: integer 아님"),
                          ({**EXTRACT, "results": [{**EXTRACT["results"][0], "page": True}]}, "results[0].page: integer 아님"),
                          ({**EXTRACT, "extra": 1}, "$.extra: 스키마 밖 키"),
                          ({k: v for k, v in EXTRACT.items() if k != "notes"}, "$.notes: 없음"),
                          ({**EXTRACT, "conclusions": [{"id": "V2", "statement": "s", "page": 2}]}, "conclusions[0].evidence_quote: 없음")):
            with self.subTest(word=word), self.assertRaises(pr.OutputError) as cm:
                pr.check_extract(bad, CK)
            self.assertIn(word, str(cm.exception))
        for m, word in (({**MISMATCH, "page": "2"}, "page: integer|null 아님"), ({**MISMATCH, "reason": None}, "reason: string 아님"),
                        ({k: v for k, v in MISMATCH.items() if k != "reason"}, "reason: 없음")):
            with self.subTest(word=word), self.assertRaises(pr.OutputError) as cm:
                pr.check_compare({"citekey": CK, "compared_refs": full, "mismatches": [m]}, CK, self.note)
            self.assertIn(word, str(cm.exception))
        pr.check_extract(EXTRACT, CK)
        pr.check_compare({"citekey": CK, "compared_refs": full, "mismatches": [{**MISMATCH, "page": None, "evidence_quote": None}]}, CK, self.note)

    def test_f2_empty_recheck_coverage_is_not_verified(self):
        self.models.compare_mismatches = lambda r: [MISMATCH] if r == 0 else []
        self.models.recheck_checked = []
        code, out = self.main("read", CK)
        st = self.state(out["run_id"])
        self.assertEqual((code, st["failure"]["stage"], st["failure"]["code"]),
                         (2, "spin-recheck-r1", "invalid_output"))
        self.assertIn("checked_refs 누락", st["failure"]["detail"])
        self.assertIsNone(st["result"])

    # ── verify: 노트 머리말 pdf가 상대 경로일 때 PDF 폴더(자료 폴더 밖일 수 있음)에서도 찾는다 ──
    def _verify_pdf(self, pdf_text, lib_pdf=None, papers_pdf=None):
        """자료 폴더(lib)와 PDF 폴더(papers)를 임시로 갈라 두고 verify. lib_pdf·papers_pdf는 각 폴더에 둘 파일 이름(None이면 안 둠)."""
        t = Path(self.tmp.name)
        lib, papers = t / "lib", t / "outside" / "Papers"
        for d in (lib / "papers", papers):
            d.mkdir(parents=True, exist_ok=True)
        for d, name in ((lib / "papers", lib_pdf), (papers, papers_pdf)):
            if name:
                make_pdf(d / name)
        src = self.notes / f"{CK}.md"
        src.write_text(self.note.replace(yaml_path(self.pdf), yaml_path(pdf_text)), "utf-8")
        self.before = src.read_bytes()
        self.src, self.lib, self.papers_dir = src, lib, papers
        with mock.patch.object(pr, "LIBRARY", lib), mock.patch.object(pr, "PAPERS", papers):
            return self.main("verify", str(src))

    def _assert_found(self, out, pdf):
        self.assertEqual(self.state(out["run_id"])["input"]["pdf"], str(pdf))
        self.assertEqual(self.state(out["run_id"])["input"]["pdf_sha256"], hashlib.sha256(Path(pdf).read_bytes()).hexdigest())
        self.assertEqual(self.src.read_bytes(), self.before)                      # 원래 노트는 그대로

    def test_verify_papers_dir_outside_library(self):
        for i, text in enumerate((f"papers/{CK}.pdf", f"old-refs/Papers/{CK}.pdf")):       # 요즘 주간 준비 노트·더 옛 노트
            with self.subTest(text):
                time.sleep(1.1 * i)                                              # run-id는 초 단위
                code, out = self._verify_pdf(text, papers_pdf=f"{CK}.pdf")
                self.assertEqual(code, 0)
                self._assert_found(out, self.papers_dir / f"{CK}.pdf")

    def test_verify_library_first_then_default_layout(self):
        code, out = self._verify_pdf(f"papers/{CK}.pdf", lib_pdf=f"{CK}.pdf", papers_pdf=f"{CK}.pdf")     # 양쪽에 있으면 자료 폴더 쪽
        self.assertEqual(code, 0)
        self._assert_found(out, self.lib / "papers" / f"{CK}.pdf")
        time.sleep(1.1)
        with mock.patch.object(pr, "LIBRARY", self.lib), mock.patch.object(pr, "PAPERS", self.lib / "papers"):      # 기본 배치(PDF 폴더 = library/papers)
            code, out = self.main("verify", str(self.src))
        self.assertEqual(code, 0)
        self._assert_found(out, self.lib / "papers" / f"{CK}.pdf")

    def test_verify_absolute_path_is_exact(self):
        elsewhere = Path(self.tmp.name) / "elsewhere" / f"{CK}.pdf"
        elsewhere.parent.mkdir()
        make_pdf(elsewhere)
        code, out = self._verify_pdf(str(elsewhere))
        self.assertEqual(code, 0)
        self._assert_found(out, elsewhere)
        gone = str(Path(self.tmp.name) / "gone" / f"{CK}.pdf")                  # 절대 경로가 없으면 PDF 폴더의 같은 이름으로 넘어가지 않는다
        with self.assertRaises(SystemExit) as cm:
            self._verify_pdf(gone, papers_pdf=f"{CK}.pdf")
        self.assertIn(gone, str(cm.exception))

    def test_verify_missing_pdf_stops_before_model_and_lists_places(self):
        with self.assertRaises(SystemExit) as cm:
            self._verify_pdf(f"papers/{CK}.pdf", papers_pdf="other2026x.pdf")   # 비슷한 이름·다른 논문은 집지 않는다
        msg = str(cm.exception)
        self.assertIn(str(self.lib / "papers" / f"{CK}.pdf"), msg)
        self.assertIn(str(self.papers_dir / f"{CK}.pdf"), msg)
        self.assertEqual(self.models.calls, [])
        self.assertEqual(self.src.read_bytes(), self.before)

    def test_verify_papers_dir_lookup_is_file_name_only(self):
        outside = Path(self.tmp.name) / "outside"
        (outside / "Papers" / "sub").mkdir(parents=True)
        for decoy in (outside / "Papers" / "sub" / f"{CK}.pdf", outside / f"{CK}.pdf", outside / "Papers" / f"{CK}.txt"):    # 하위·상위 폴더, 다른 확장자
            make_pdf(decoy)
        for text in (f"papers/sub/{CK}.pdf", f"../{CK}.pdf", f"papers/../sub/{CK}.pdf", f"papers/{CK}.txt"):
            with self.subTest(text), self.assertRaises(SystemExit) as cm:
                self._verify_pdf(text)
            self.assertIn("찾아본 자리", str(cm.exception))
        self.assertEqual(self.models.calls, [])

    def test_verify_empty_pdf_value_is_refused(self):
        for text in ("", "."):
            with self.subTest(text), self.assertRaises(SystemExit):
                self._verify_pdf(text, papers_pdf=f"{CK}.pdf")
        self.assertEqual(self.models.calls, [])

    # ── 독립 검토 F6: 호출 위치 기준 상대 경로 ──
    def test_f6_relative_paths_from_other_cwd(self):
        import os
        src = self.notes / f"{CK}.md"
        src.write_text(self.note, "utf-8")
        elsewhere = Path(self.tmp.name) / "elsewhere"
        elsewhere.mkdir()
        cwd = os.getcwd()
        try:
            os.chdir(elsewhere)
            code, out = self.main("verify", "../notes/" + src.name)
            self.assertEqual(code, 0)
            self.assertEqual(self.state(out["run_id"])["input"]["note"], str(src.resolve()))
            time.sleep(1.1)                                                  # run-id는 초 단위
            code, out = self.main("read", "../papers/" + self.pdf.name)
            self.assertEqual(code, 0)
        finally:
            os.chdir(cwd)
        with mock.patch.object(pr, "LIBRARY", Path(self.tmp.name)):        # 자료 폴더 기준 경로 대체
            self.assertEqual(pr.input_path("notes/" + src.name), src.resolve())

    # ── 재검토 N1: finalize 직후 중단 경계와 최종 산출물 무결성 ──
    def _interrupt_after_finalize(self):
        orig = pr.Run.step

        def step(run, name, fn):
            res = orig(run, name, fn)
            if name == "finalize":
                raise KeyboardInterrupt
            return res
        with mock.patch.object(pr.Run, "step", step):
            code, out = self.main("read", CK)
        st = self.state(out["run_id"])
        self.assertEqual((code, st["status"], st["stages"]["finalize"]["status"]), (2, "interrupted", "done"))
        return out["run_id"], len(self.models.calls)

    def test_n1_interrupt_after_finalize_resume_without_change_is_ok(self):
        run_id, n = self._interrupt_after_finalize()
        code, out = self.main("resume", run_id)
        self.assertEqual((code, out["status"], len(self.models.calls)), (0, "verified", n))

    def test_n1_tampered_final_note_or_report_fails_integrity(self):
        for target in (f"{CK}.md", "report.md"):
            with self.subTest(target=target):
                run_id, n = self._interrupt_after_finalize()
                f = self.out / run_id / target
                f.write_text(f.read_text("utf-8").replace("the toy method achieves 90% accuracy on ToySet",
                                                          "FABRICATED QUOTATION NO SOURCE") + "\n변조\n", "utf-8")
                code, _ = self.main("resume", run_id)
                st = self.state(run_id)
                self.assertEqual((code, st["status"], st["failure"]["code"]), (2, "failed", "integrity"))
                self.assertIn(target, st["failure"]["detail"])
                self.assertEqual(len(self.models.calls), n)                     # 모델을 다시 부르지 않음
                self.assertIn("변조", f.read_text("utf-8"))                     # 증거 보존
                time.sleep(1.1)

    # ── #72 3-3: 결과 폴더를 옮긴 뒤(기록에는 옛 절대 경로) ──
    def _run_at_old_place(self, **kw):
        """옛 결과 폴더(지금 설정 밖)에 run을 만들고 그 run 폴더를 지금 결과 폴더로 옮긴다 → (run_id, 옛 run 폴더)."""
        old = Path(self.tmp.name) / "Outputs" / "paper-pipeline" / "claude" / "runs"
        with mock.patch.object(pr, "OUT_RUNS", old):
            run_id = self._interrupt_after_finalize()[0] if kw.get("finalize") else self.main("read", CK)[1]["run_id"]
        self.assertEqual(self.state(run_id)["out_dir"], str(old / run_id))                # 기록에는 옛 자리
        self.out.mkdir(parents=True, exist_ok=True)
        (old / run_id).rename(self.out / run_id)
        return run_id, old / run_id

    def test_s4_resume_after_results_move_writes_new_place(self):
        self.models.fail_on = ("stage2", pr.StageError("model_call_failed", "가상 실패"))
        run_id, old = self._run_at_old_place()
        self.models.fail_on = None
        code, out = self.main("resume", run_id)
        self.assertEqual((code, out["status"]), (0, "verified"))
        self.assertEqual((Path(out["note"]).parent, Path(out["report"]).parent), (self.out / run_id, self.out / run_id))
        self.assertFalse(old.exists())                                                  # 옛 결과 폴더를 다시 만들지 않는다
        st = self.state(run_id)
        self.assertEqual(st["out_dir"], str(old))                                       # 기록은 고쳐 쓰지 않는다
        self.assertTrue(all(Path(f["path"]).parent == self.out / run_id for f in st["output_files"]))
        self.assertEqual(self.main("resume", run_id), (0, {"run_id": run_id, "status": "verified", "note": "이미 끝난 실행이다(다시 하지 않음)"}))

    def test_s4_moved_final_files_pass_integrity_and_tampering_still_fails(self):
        run_id, old = self._run_at_old_place(finalize=True)
        n = len(self.models.calls)
        code, out = self.main("resume", run_id)                                         # 옮긴 최종 노트·보고서를 해시로 대조
        self.assertEqual((code, out["status"], len(self.models.calls)), (0, "verified", n))
        self.assertFalse(old.exists())
        time.sleep(1.1)                                                                 # run-id(초 단위)가 겹치지 않게
        run_id, old = self._run_at_old_place(finalize=True)
        f = self.out / run_id / "report.md"
        f.write_text(f.read_text("utf-8") + "\n변조\n", "utf-8")
        code, _ = self.main("resume", run_id)
        st = self.state(run_id)
        self.assertEqual((code, st["failure"]["code"]), (2, "integrity"))
        self.assertIn(str(self.out / run_id / "report.md"), st["failure"]["detail"])    # 지금 자리를 보고 거절(옛 자리 '없음'이 아님)
        self.assertFalse(old.exists())

    def test_s4_run_without_out_root_keeps_recorded_place(self):
        """시험 기록·새 run(out_root 없음)은 기록 그대로 쓴다(지금 결과 폴더로 바꾸지 않는다)."""
        run_id, old = self._run_at_old_place()
        self.assertEqual(pr.Run(self.runs / run_id).out, old)
        self.assertEqual(pr.Run(self.runs / run_id, out_root=self.out).out, self.out / run_id)

    def test_s4_legacy_verify_note_in_results_folder_is_leak_checked(self):
        """옛 검증 노트(<citekey>.md)는 결과 폴더(NOTES_DIR)와 함께 옮긴다: 1단계 누출 확인이 그 노트를 대조 대상으로 본다."""
        legacy = self.notes / f"{CK}.md"
        legacy.write_text(self.note, "utf-8")
        code, out = self.main("read", CK)
        self.assertEqual(code, 0)
        self.assertEqual(self.state(out["run_id"])["independence"]["notes_checked_absent"], [pr.rel(legacy)])

    # ── #72 3-3 수정 1회차(Codex F1·F2·F4) ──
    def test_fix1_resume_refuses_unresolvable_out_dir_and_linked_run_folder(self):
        """F1: 기록 out_dir 이름이 run_id가 아니면(옛 공용 폴더) 그 자리로 이어 쓰지 않고 명시 거절한다.
        F2: 지금 결과 폴더의 run 폴더가 밖으로 가는 링크면 거절한다. 둘 다 모델을 부르지 않고 기록을 고치지 않는다."""
        self.models.fail_on = ("stage2", pr.StageError("model_call_failed", "가상 실패"))
        run_id, old = self._run_at_old_place()
        self.models.fail_on = None
        n, sf = len(self.models.calls), self.runs / run_id / "state.json"
        before = sf.read_text("utf-8")
        sf.write_text(json.dumps(self.state(run_id) | {"out_dir": str(old.parent)}), "utf-8")
        with self.assertRaisesRegex(SystemExit, "이어 할 수 없다.*바로 아래가 아니다"):
            self.main("resume", run_id)
        sf.write_text(before, "utf-8")
        outside = Path(self.tmp.name) / "outside" / run_id
        outside.parent.mkdir()
        (self.out / run_id).rename(outside)
        (self.out / run_id).symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(SystemExit, "이어 할 수 없다.*링크"):
            self.main("resume", run_id)
        self.assertEqual((len(self.models.calls), sf.read_text("utf-8")), (n, before))
        self.assertFalse(old.exists())

    def test_fix1_finished_run_resume_checks_results_without_model_call(self):
        """F4: 끝난 run의 이어 하기는 모델을 다시 부르지 않지만 결과가 지금 결과 폴더에 그대로인지 확인한다. 없거나 링크면
        0이 아닌 코드와 integrity 사유(기록은 고치지 않는다). F2: 해시가 같은 밖의 파일로 가는 링크도 거절."""
        code, out = self.main("read", CK)
        run_id, status = out["run_id"], out["status"]
        self.assertEqual(self.main("resume", run_id), (0, {"run_id": run_id, "status": status, "note": "이미 끝난 실행이다(다시 하지 않음)"}))
        n, before = len(self.models.calls), (self.runs / run_id / "state.json").read_text("utf-8")
        report, outside = self.out / run_id / "report.md", Path(self.tmp.name) / "report-outside.md"
        report.rename(outside)
        code, out = self.main("resume", run_id)
        self.assertEqual((code, out["status"], out["failure"]["code"]), (2, status, "integrity"))
        self.assertIn("report.md(없음)", out["failure"]["detail"])
        report.symlink_to(outside)
        code, out = self.main("resume", run_id)
        self.assertEqual((code, out["failure"]["code"]), (2, "integrity"))
        self.assertIn("링크", out["failure"]["detail"])
        self.assertEqual((len(self.models.calls), (self.runs / run_id / "state.json").read_text("utf-8")), (n, before))

    # ── 재검토 N2: 사라진 앞 라운드 flag 위치 ──
    def test_n2_vanished_prior_flag_ref_cannot_be_resolved(self):
        prior = [{"aspect": "generalization", "note_ref": "C9", "note_text": "x", "result_page": 1,
                  "result_quote": "q", "reason": "r"}]
        base = {"citekey": CK, "round": 1, "checked_refs": [], "new_flags": []}
        with self.assertRaises(pr.OutputError) as cm:
            pr.check_recheck({**base, "prior_flags": [{**prior[0], "status": "resolved"}]}, CK, 1, prior, self.note, [])
        self.assertIn("노트에 없는", str(cm.exception))
        pr.check_recheck({**base, "prior_flags": [{**prior[0], "status": "unresolved"}]}, CK, 1, prior, self.note, [])

    def test_n2_reread_cannot_delete_flagged_row(self):
        flag = {"aspect": "generalization", "note_ref": "C1", "note_text": "오류율 감소", "result_page": 1,
                "result_quote": "reduces the error rate from 40% to 10%", "reason": "조건 누락(가상)"}
        self.models.spin = lambda: {**SPIN_OK, "note_flags": [flag]}
        self.models.reread = lambda prompt, note: "\n".join(l for l in note.splitlines() if not l.startswith("| C1 |"))
        code, out = self.main("read", CK)
        st = self.state(out["run_id"])
        self.assertEqual((code, st["failure"]["stage"], st["failure"]["code"]), (2, "reread-r1", "invalid_output"))
        self.assertIn("삭제", st["failure"]["detail"])

    # ── 한계 대상이 근거로 쓰는 행 수정 ──
    def basis_note(self, lim_bullets=True):
        n = self.note.replace('  - "(저자) 데이터셋 1개 | p.2"\n',
                              '  - "(저자) 데이터셋 1개 | p.2"\n  - "(AI) 오류율 근거는 한 데이터셋뿐"\n')
        if lim_bullets:
            n = n.replace("- (저자) 데이터셋 1개 (C2) [사실-p.2]\n",
                          "- (저자) 데이터셋 1개 (C2) [사실-p.2]\n- (AI) 오류율 근거는 한 데이터셋뿐이다 [해석] (근거: C1)\n")
        return n.replace("- 제안 방법은 ToySet에서 정확도 90%다 (R1) [사실-p.2]\n",
                         "- 제안 방법은 ToySet에서 정확도 90%다 (R1) [사실-p.2]\n- 오류율 감소는 한 데이터셋 결과다 (근거: C1, C9) [해석]\n")

    C1_OLD = "| C1 | 오류율 감소 | [사실-p.1] | p.1 | reduces the error rate from 40% to 10% |"
    C1_NEW = "| C1 | 오류율이 40%에서 10%로 감소 | [사실-p.1] | p.1 | reduces the error rate from 40% to 10% |"

    def test_basis_row_of_limitation_or_summary_target_may_change_and_is_rechecked(self):
        old = self.basis_note()
        self.assertEqual(pr.target_basis_ids(old, [{"ref": "limitations[1]"}]), {"C1"})
        new = old.replace(self.C1_OLD, self.C1_NEW)
        for ref in ("limitations[1]", "summary-2"):
            refs, added = pr.reread_diff(old, new, [{"ref": ref}])
            self.assertEqual(added, [])
            self.assertIn("C1", refs)                                               # 바뀐 근거 행 = 재점검 대상
            self.assertIn(ref, refs)
        refs, _ = pr.reread_diff(old, old, [{"ref": "limitations[1]"}])
        self.assertNotIn("C1", refs)                                                # 안 바뀌면 재점검 대상 아님

    def test_basis_rule_still_rejects_unrelated_change_and_deletion(self):
        old = self.basis_note()
        unrelated = old.replace("| C2 | 한계는 데이터셋 1개", "| C2 | 한계를 바꿈")
        with self.assertRaises(pr.OutputError) as cm:
            pr.reread_diff(old, unrelated, [{"ref": "limitations[1]"}])
        self.assertIn("대상 밖", str(cm.exception))
        deleted = old.replace(self.C1_OLD + "\n", "")
        with self.assertRaises(pr.OutputError) as cm:
            pr.reread_diff(old, deleted, [{"ref": "limitations[1]"}])
        self.assertIn("삭제", str(cm.exception))

    def test_basis_id_missing_from_table_is_ignored(self):
        old = self.basis_note()
        self.assertEqual(pr.target_basis_ids(old, [{"ref": "summary-2"}]), {"C1"})  # C9는 표에 없음 → 범위에 안 넣음
        added_c9 = old.replace("| C2 | 한계는 데이터셋 1개 | [사실-p.2] | p.2 | we only evaluate one dataset |",
                               "| C2 | 한계는 데이터셋 1개 | [사실-p.2] | p.2 | we only evaluate one dataset |\n"
                               "| C9 | 새 행 | [사실-p.2] | p.2 | with five runs |")
        refs, added = pr.reread_diff(old, old, [{"ref": "summary-2"}])              # 없는 ID 때문에 오류 나지 않음
        self.assertEqual((added, "C9" in refs), ([], False))
        refs, added = pr.reread_diff(old, added_c9, [{"ref": "summary-2"}])         # C9를 새로 붙이면 기존 새 행 규칙대로
        self.assertEqual(added, ["C9"])                                              # (마지막 C 번호 뒤 C행 추가)
        with self.assertRaises(pr.OutputError) as cm:
            pr.reread_diff(old, added_c9.replace("| C9 |", "| R9 |"), [{"ref": "summary-2"}])
        self.assertIn("새 행", str(cm.exception))

    def test_targets_without_basis_notation_unchanged(self):
        old = self.basis_note()
        self.assertEqual(pr.target_basis_ids(old, [{"ref": "limitations[0]"}]), set())   # "(C2)"는 근거 표기 아님
        self.assertEqual(pr.target_basis_ids(old, [{"ref": "summary-1"}]), set())
        changed = old.replace("| C2 | 한계는 데이터셋 1개", "| C2 | 한계를 바꿈")
        with self.assertRaises(pr.OutputError):
            pr.reread_diff(old, changed, [{"ref": "limitations[0]"}])
        mism = self.basis_note(lim_bullets=False)                                    # 한계 절 항목 수 ≠ frontmatter → 넓히지 않음
        self.assertEqual(pr.target_basis_ids(mism, [{"ref": "limitations[1]"}]), set())
        with self.assertRaises(pr.OutputError):
            pr.reread_diff(mism, mism.replace(self.C1_OLD, self.C1_NEW), [{"ref": "limitations[1]"}])

    def test_limitation_line_falls_back_to_similarity_when_counts_differ(self):
        old = self.basis_note().replace("- (저자) 데이터셋 1개 (C2) [사실-p.2]\n",
                                        "- (저자) 데이터셋 1개 (C2) [사실-p.2]\n- (AI) 반복 실행 정보가 없다 [추정]\n")
        self.assertEqual(len(pr.fm_list(old, "limitations")), 2)                     # 본문 항목 3개 ≠ frontmatter 2개
        self.assertIn("(근거: C1)", pr.limitation_line(old, 1))                       # 순번(2번째 = 추정 항목)이 아니라 내용으로 대응
        self.assertEqual(pr.target_basis_ids(old, [{"ref": "limitations[1]"}]), {"C1"})
        far = old.replace('  - "(AI) 오류율 근거는 한 데이터셋뿐"', '  - "(AI) 전혀 다른 문장으로 바뀐 항목"')
        self.assertEqual(pr.limitation_line(far, 1), "")                              # 기준 미달이면 넓히지 않음
        with self.assertRaises(pr.OutputError):
            pr.reread_diff(far, far.replace(self.C1_OLD, self.C1_NEW), [{"ref": "limitations[1]"}])

    def test_changed_fact_basis_row_enters_gate1_codex_and_recheck(self):
        note = self.basis_note()
        self.models.note = note
        flag = {"aspect": "generalization", "note_ref": "limitations[1]", "note_text": "오류율 근거는 한 데이터셋뿐",
                "result_page": None, "result_quote": None, "reason": "과대 서술(가상)"}
        self.models.spin = lambda: {**SPIN_OK, "note_flags": [flag]}
        bad = "| C1 | 오류율이 0이 됨 | [사실-p.1] | p.1 | reduces the error rate to zero |"   # 원문에 없는 인용
        self.models.reread = lambda prompt, n: n.replace(self.C1_OLD, bad)
        code, out = self.main("read", CK)
        run = self.runs / out["run_id"]
        rr = json.loads((run / "steps/reread-r1.json").read_text("utf-8"))
        self.assertIn("C1", rr["check_refs"])                                        # ③ 재점검 대상
        g1 = json.loads((run / "steps/gate1-r1.json").read_text("utf-8"))
        self.assertIn("C1", [f["ref"] for f in g1["quote_failures"]])                # ① 인용 대조가 바뀐 [사실] 행을 잡음
        self.assertEqual(self.models.calls.count("stage2"), 3)                      # ② 매 회차 노트 전체 비교(r0·r1·r2)
        cmp1 = json.loads((run / "steps/codex-compare-r1.json").read_text("utf-8"))
        self.assertGreaterEqual(cmp1["compared_refs"], len(pr.table_rows(note)))     # 표 행 전부(C1 포함)를 비교
        st = self.state(out["run_id"])
        self.assertEqual((code, st["status"]), (1, "needs-fix"))                     # 고쳐지지 않은 인용은 끝까지 남음
        self.assertIn("C1", [x.get("ref") for x in st["result"]["remaining"]])

    # ── 태그 칸 대괄호 누락 ──
    def test_bare_tags_are_bracketed_and_reread_diff_ignores_brackets(self):
        bare = self.note.replace("| [사실-p.2] |", "| 사실-p.2 |").replace("| [사실-p.1] |", "| 사실-p.1 |")
        self.models.note = bare
        code, out = self.main("read", CK)
        self.assertEqual(code, 0)
        rr = json.loads((self.runs / out["run_id"] / "steps/read-r0.json").read_text("utf-8"))
        self.assertEqual(sorted(f["id"] for f in rr["near_page_fixes"] if f.get("kind") == "tag_brackets"), ["C1", "C2", "R1"])
        g = json.loads((self.runs / out["run_id"] / "steps/gate1-r0.json").read_text("utf-8"))
        self.assertEqual((g["total"], g["summary"]["exact"]), (3, 3))
        fixed = bare.replace("| 사실-p.2 |", "| [사실-p.2] |").replace("| 사실-p.1 |", "| [사실-p.1] |")
        refs, added = pr.reread_diff(bare, fixed, [{"ref": None}])                  # 대괄호만 다르면 대상 밖 변경 아님
        self.assertEqual(added, [])
        with self.assertRaises(pr.OutputError):                                      # 내용이 바뀌면 여전히 거부
            pr.reread_diff(bare, fixed.replace("오류율 감소", "오류율 크게 감소"), [{"ref": None}])

    def test_tag_without_page_uses_page_cell(self):
        nopage = self.note.replace("| [사실-p.2] | p.2 |", "| 사실 | p.2 |").replace("| [사실-p.1] | p.1 |", "| 사실 | p.1 |")
        self.assertIn("| 사실 | p.2 |", nopage)
        self.models.note = nopage
        code, out = self.main("read", CK)
        self.assertEqual(code, 0)
        rr = json.loads((self.runs / out["run_id"] / "steps/read-r0.json").read_text("utf-8"))
        self.assertIn({"id": "R1", "kind": "tag_brackets", "from": "사실", "to": "[사실-p.2]"}, rr["near_page_fixes"])
        refs, _ = pr.reread_diff(nopage, self.note, [{"ref": None}])                 # "사실 | p.N" ≡ "[사실-p.N] | p.N"
        self.assertNotIn("C2", refs)
        self.assertEqual(pr.fix_tag_brackets("| C9 | x | 사실 | 표 2 | q |\n")[1], [])   # 쪽 칸이 p.N이 아니면 고치지 않음

    def test_unrecognized_tag_format_stops_and_resume_reuses_codex_extract(self):
        weird = self.note.replace("| [사실-p.2] | p.2 |", "| 사실(p.2) | p.2 |", 1)
        self.models.note = weird
        code, out = self.main("read", CK)
        st = self.state(out["run_id"])
        self.assertEqual((code, st["failure"]["stage"], st["failure"]["code"]), (2, "read-r0", "format_unrecognized"))
        self.assertIn("R1='사실(p.2)'", st["failure"]["detail"])
        self.assertEqual(self.models.calls, ["stage1", "read"])                     # 다시 부르지 않음, 비교·점검 없음
        self.assertFalse((self.runs / out["run_id"] / "notes/note-r0.md").exists())
        self.models.note = self.note                                                 # (규칙 보강을 흉내: 정상 출력)
        code, _ = self.main("resume", out["run_id"])
        self.assertEqual(code, 0)
        self.assertEqual(self.models.calls.count("stage1"), 1)                       # Codex 1단계 재사용
        self.assertEqual(self.models.calls.count("read"), 2)                         # 독해만 다시
        self.assertEqual(self.state(out["run_id"])["status"], "verified")           # 무결성 검사 통과

    def test_safety_stop_fails_without_format_retry(self):
        self.models.safety_stops = {"read": 1}
        self.models.note = "안전 분류기로 중단되어 노트를 돌려줄 수 없다."            # 형식 오류 출력이어도 재시도하지 않음
        code, out = self.main("read", CK)
        st = self.state(out["run_id"])
        self.assertEqual((code, st["status"], st["failure"]["stage"], st["failure"]["code"]),
                         (2, "failed", "read-r0", "model_safety_stop"))
        self.assertIn("safety_stops=1", st["failure"]["detail"])
        self.assertIn("raw/read-r0.1.txt", st["failure"]["detail"])
        self.assertEqual(self.models.calls, ["stage1", "read"])                     # 같은 단계 재호출 없음
        self.assertTrue((self.runs / out["run_id"] / "raw/read-r0.1.txt").exists())
        self.assertFalse((self.runs / out["run_id"] / "notes/note-r0.md").exists())

    def test_safety_stop_in_valid_output_still_fails(self):
        self.models.safety_stops = {"spin": 2}                                       # 출력이 형식상 정상이어도 멈춘다
        code, out = self.main("read", CK)
        st = self.state(out["run_id"])
        self.assertEqual((code, st["failure"]["code"]), (2, "model_safety_stop"))
        self.assertIn("safety_stops=2", st["failure"]["detail"])
        self.assertEqual(self.models.calls.count("spin"), 1)

    def test_call_claude_passes_safety_stops(self):
        out = json.dumps({"is_error": False, "subtype": "success", "result": "x", "safety_stops": 1, "usage": {}})
        with mock.patch.object(pr, "run_cmd", lambda *a, **k: (0, out, "")):
            meta = REAL_CALL_CLAUDE("p", ".", "l", "m", 1)
        self.assertEqual(meta["safety_stops"], 1)

    def test_call_codex_blocks_parent_agents_md_walk(self):
        seen = {}
        def fake_run(argv, *a, **k):
            seen["argv"] = argv
            return 0, "", ""
        with mock.patch.object(pr, "run_cmd", fake_run):
            REAL_CALL_CODEX(".", "p", "", "s.json", "o.json", "l", "m", "low", 1)
        a = seen["argv"]
        self.assertEqual(a[:3], ["codex", "exec", "--ignore-user-config"])
        self.assertEqual(a[a.index("project_root_markers=[]") - 1], "-c")   # git 루트 AGENTS.md를 읽지 않게

    def test_decide_last_round_new_flags_recorded_only(self):
        g1 = {"quote_failures": [], "blocking_lint": []}
        cmp_ = {"blocking": [], "recorded": []}
        flag = {"ref": "C1", "gate": "③", "type": "generalization", "evidence_check": "exact", "evidence_quote": "x",
                "source_flag": {"note_ref": "C1"}}
        spin = {"unresolved": [], "new_blocking": [flag], "recorded": [], "resolved": ["R1"]}
        self.assertFalse(pr.decide(1, g1, cmp_, spin)["pass"])
        last = pr.decide(2, g1, cmp_, spin)
        self.assertTrue(last["pass"])
        self.assertEqual(last["records"][0]["record_reason"], "마지막 라운드 new_flags: 기록만")
        spin["unresolved"] = [flag]
        self.assertEqual(pr.decide(2, g1, cmp_, spin)["reasons"], ["note_spin"])


if __name__ == "__main__":
    unittest.main()
