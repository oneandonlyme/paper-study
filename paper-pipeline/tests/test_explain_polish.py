"""테스트: 해설 지시문(조건·이유·양태, 점검 규칙), 점 둘 이상인 수, 회차별 시간·비용 기록,
Vault 내보내기(explain_export), citekey 제안(citekey_suggest). 모델 호출은 모의 함수, Vault·기록은 임시 폴더다
(진짜 Vault·registry·네트워크를 쓰지 않는다)."""
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

import _path  # noqa: F401
import citekey_suggest as cs
import explain_check as ec
import explain_export as ee
import paper_run as pr
import resolve_meta
import test_explain_check as tec

GOOD, PAGES, CK = tec.GOOD, tec.PAGES, tec.CK


class PromptRulesTest(unittest.TestCase):
    """R1·R2: 첫 호출 지시문에 보존 규칙과 점검 규칙이 들어 있다."""

    def setUp(self):
        self.text = (pr.PROMPTS / "explain.md").read_text("utf-8")

    def test_preservation_rules_present(self):
        sec = pr.md_section(self.text, "원문의 뜻 보존")
        for word in ("should", "must", "may", "otherwise", "unless", "because", "usually", "단정문", "적용 범위"):
            self.assertIn(word, sec)

    def test_gate_fix_rules_present(self):
        """M1(선택지 안의 양태), A1(원문에 없는 연결 금지·가능성 제안 유지), M2(표의 행별 조건)."""
        sec = pr.md_section(self.text, "원문의 뜻 보존")
        for word in ("선택지·나열 안의 양태", "perhaps", "if needed", "필수 선행 절차", "원문에 없는 연결",
                     "`[해석]` 문장으로 따로", "일 수 있다고 제안한다", "표의 행별 조건", "\"조건\" 열", "행마다",
                     "[사실-p.5][사실-p.13]"):
            self.assertIn(word, sec)

    def test_gate_fix2_rule_present(self):
        """한계·주의·비교 조건은 그 실험에만, [해석]의 사실 전제도 원문과 맞게."""
        sec = pr.md_section(self.text, "원문의 뜻 보존")
        for word in ("다른 실험으로 옮기지 않는다", "`[해석]` 문장의 사실 전제", "무엇을 무엇과 비교했는지"):
            self.assertIn(word, sec)

    def test_check_rules_present_in_first_call(self):
        """첫 호출 지시문에 기계 점검 항목(절 구성·태그 형식·쪽 범위·숫자 글자 일치)이 모두 있다."""
        for word in ("다른 `##` 절 금지", "나의 메모", "표 머리행", "1~쪽 수", "글자 그대로", "July 2007",
                     "five to ten minutes", "출력 전 확인"):
            self.assertIn(word, self.text)
        for title in ec.SECTIONS + [ec.MEMO] + ec.LIMIT_SUBS:      # 절 이름을 점검기와 같은 글자로 알린다
            self.assertIn(title, self.text)
        self.assertIn(ec.TAG_RE.pattern, self.text)

    def test_prompt_shorter_than_previous(self):
        """규칙을 더해도 지시문은 길지 않다(출력·비용 증가 억제)."""
        self.assertLess(len(self.text.encode("utf-8")), 12000)
        self.assertIn("분량 상한", self.text)


class DottedNumberTest(unittest.TestCase):
    def test_dotted_tokens_kept_whole(self):
        self.assertEqual(ec.fact_numbers("도구는 SmartPLS 4.0.9.6이다"), ["4.0.9.6"])
        self.assertEqual(ec.fact_numbers("2026.11.25. 발표, 정확도 90.5%, 1,000개"), ["2026.11.25", "90.5", "1000"])
        pages = {1: "We used SmartPLS 4.0.9.6 for analysis.", 2: "We used SmartPLS 4.0.9 for analysis."}
        base = GOOD.replace("- 제목은 Toy Paper다 [사실-p.1].", "- 분석 도구는 SmartPLS 4.0.9.6이다 [사실-p.{p}].")
        ok = ec.check_text(base.replace("{p}", "1"), {**PAGES, 1: PAGES[1] + "\n" + pages[1]})
        self.assertEqual(ok["errors"], [])
        bad = ec.check_text(base.replace("{p}", "2"), {**PAGES, 2: PAGES[2] + "\n" + pages[2]})
        self.assertTrue(any("4.0.9.6" in e for e in bad["errors"]))

    def test_plain_numbers_unchanged(self):
        self.assertEqual(ec.fact_numbers("오류율은 40%에서 10%로, 3.5배"), ["40", "10", "3.5"])

    def test_error_kind(self):
        cases = {"절 구성이 다르다: x": "구성", "12행: 태그 없는 문장: 'x'": "태그", "3행: [사실-p.9]의 쪽이 범위(1~2) 밖이다": "쪽",
                 "4행: [사실] 문장의 숫자 ['7']이(가) p.1 텍스트에": "숫자", "5행: '나의 메모'는 사용자 작성란": "메모",
                 "'1. 기본정보' 절에 태그 붙은 문장이 없다": "구성", "알 수 없는 문장": "기타"}
        for msg, kind in cases.items():
            self.assertEqual(ec.error_kind(msg), kind, msg)


class RunBase(unittest.TestCase):
    """paper_run explain을 임시 폴더에서 돌린다(test_explain_check.ExplainRunTest와 같은 배치 + 임시 Vault)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.ws = t / "library"
        self.runs = self.ws / "records" / "runs"
        self.out = self.ws / "results" / "runs"
        cache, self.papers = self.ws / "records", self.ws / "papers"
        self.vault = self.ws / "notes" / "하위"
        self.log = cache / "exports" / "vault-export.jsonl"
        for d in (cache, self.papers, self.vault):
            d.mkdir(parents=True, exist_ok=True)
        tec.make_pdf(self.papers / f"{CK}.pdf")
        self.fake = tec.FakeClaude()
        for k, v in (("RUNS", self.runs), ("OUT_RUNS", self.out), ("CACHE", cache), ("PAPERS", self.papers),
                     ("REGISTRY", t / "no-registry.json"), ("tool_versions", lambda: {}), ("call_claude", self.fake),
                     ("EXPORT_DIR", self.vault), ("EXPORT_LOG", self.log), ("LIBRARY", self.ws)):
            p = mock.patch.object(pr, k, v)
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

    def log_lines(self):
        return [json.loads(l) for l in self.log.read_text("utf-8").splitlines()] if self.log.exists() else []


class AttemptLogTest(RunBase):
    """회차별 통과 여부·오류 종류·시간·비용 기록."""

    def test_first_try_logged(self):
        self.fake.outputs = [GOOD]
        code, out = self.main("explain", CK, "--no-export")
        self.assertEqual((code, out["attempts"]), (0, 1))
        self.assertEqual(len(out["attempts_log"]), 1)
        a = out["attempts_log"][0]
        self.assertEqual((a["attempt"], a["pass"], a["errors"], a["cost_usd"], a["model_seconds"]), (1, True, 0, 0.5, 2.0))
        self.assertIsInstance(a["wall_seconds"], float)
        self.assertEqual((out["cost_usd"], out["export"]), (0.5, None))
        st = self.state(out["run_id"])
        self.assertEqual(st["explain_attempts"][0]["error_kinds"], {})
        self.assertFalse(st["export_vault"])

    def test_retry_logged_with_error_kinds(self):
        bad = GOOD.replace("| 정확도 | 90% |", "| 정확도 | 91% |")
        self.fake.outputs = [bad, GOOD]
        code, out = self.main("explain", CK, "--no-export")
        self.assertEqual((code, [a["pass"] for a in out["attempts_log"]]), (0, [False, True]))
        self.assertEqual(out["cost_usd"], 1.0)
        st = self.state(out["run_id"])
        self.assertEqual([a["error_kinds"] for a in st["explain_attempts"]], [{"숫자": 1}, {}])

    def test_failed_run_keeps_attempts(self):
        bad = GOOD.replace(" [해석].\n\n## 2.", ".\n\n## 2.")
        self.fake.outputs = [bad, bad]
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "check_failed"))
        self.assertEqual([a["error_kinds"] for a in out["attempts_log"]], [{"태그": 1}, {"태그": 1}])
        self.assertEqual(list(self.vault.iterdir()), [])            # 불통과는 내보내지 않는다
        self.assertEqual(self.log_lines(), [])


class ExportTest(RunBase):
    """통과 노트만, 덮어쓰지 않음, 기록."""

    def test_auto_export_after_pass(self):
        self.fake.outputs = [GOOD]
        code, out = self.main("explain", CK)
        self.assertEqual(code, 0)
        ex = out["export"]
        self.assertEqual((ex["action"], Path(ex["path"]).name), ("exported", f"{CK}-explain.md"))
        copy = Path(ex["path"]).read_text("utf-8")
        orig = Path(out["note"]).read_text("utf-8")
        fm, body = pr.read_note(Path(ex["path"]))
        self.assertEqual(fm["source"], f"results/runs/{out['run_id']}/{CK}-explain.md")
        self.assertEqual((fm["source_run"], fm["check"]), (out["run_id"], "passed"))
        self.assertTrue(fm["pdf_link"].startswith("file://") and fm["pdf_link"].endswith(f"{CK}.pdf"))
        self.assertIn("#page=1)", body)
        self.assertIn("#page=2)", body)
        # 본문 문장·태그는 그대로(추가는 콜아웃 1줄과 frontmatter 3줄)
        added = [l for l in copy.splitlines() if l not in orig.splitlines()]
        self.assertEqual(len(added), 4)
        self.assertIn(ec.BANNER + "\n\n> [!note] 원문 PDF", copy)              # 안내 콜아웃과 따로 그려진다
        self.assertEqual(ec.TAG_RE.findall(copy), ec.TAG_RE.findall(orig))
        self.assertTrue(copy.rstrip().endswith("## 나의 메모"))
        st = self.state(out["run_id"])
        self.assertEqual(st["exports"][0]["action"], "exported")
        self.assertNotIn(ex["path"], [f["path"] for f in st["output_files"]])   # 사본은 무결성 대조 대상이 아니다
        self.assertEqual([l["action"] for l in self.log_lines()], ["exported"])
        self.assertEqual(self.log_lines()[0]["via"], "explain")

    def test_export_again_skips_same_run(self):
        self.fake.outputs = [GOOD]
        _, out = self.main("explain", CK)
        before = Path(out["export"]["path"]).read_bytes()
        code, res = self.main("export", out["run_id"])
        self.assertEqual((code, res["action"], res["path"]), (0, "skipped", out["export"]["path"]))
        self.assertEqual(Path(res["path"]).read_bytes(), before)
        self.assertEqual([l["action"] for l in self.log_lines()], ["exported", "skipped"])

    def test_user_memo_never_overwritten(self):
        self.fake.outputs = [GOOD]
        _, first = self.main("explain", CK)
        mine = Path(first["export"]["path"])
        mine.write_text(mine.read_text("utf-8") + "\n내가 쓴 메모다.\n", encoding="utf-8")   # 사용자가 나의 메모를 씀
        memo = mine.read_bytes()
        # 다른 run의 사본으로 꾸미기: 첫 사본이 사용자 파일이라도 다음 run은 새 이름을 쓴다
        self.fake.outputs = [GOOD]
        import time
        time.sleep(1.1)                                              # run-id(초 단위)가 겹치지 않게
        _, second = self.main("explain", CK)
        self.assertEqual((second["export"]["action"], Path(second["export"]["path"]).name),
                         ("exported", f"{CK}-explain-v2.md"))
        self.assertIn(f"{CK}-explain.md", second["export"]["reason"])
        self.assertEqual(mine.read_bytes(), memo)
        # 같은 이름의 무관한 파일(사용자 노트)이 있어도 덮어쓰지 않는다
        other = self.vault / f"{CK}-explain-v3.md"
        other.write_text("사용자 노트", encoding="utf-8")
        time.sleep(1.1)
        self.fake.outputs = [GOOD]
        _, third = self.main("explain", CK)
        self.assertEqual(Path(third["export"]["path"]).name, f"{CK}-explain-v4.md")
        self.assertEqual(other.read_text("utf-8"), "사용자 노트")

    def test_only_passed_notes(self):
        bad = GOOD.replace(" [해석].\n\n## 2.", ".\n\n## 2.")
        self.fake.outputs = [bad, bad]
        _, out = self.main("explain", CK)
        code, res = self.main("export", out["run_id"])
        self.assertEqual((code, res["action"]), (2, "refused"))
        self.assertIn("통과한 run이 아니다", res["error"])
        self.assertEqual(list(self.vault.iterdir()), [])

    def test_tampered_note_refused(self):
        self.fake.outputs = [GOOD]
        _, out = self.main("explain", CK, "--no-export")
        note = Path(out["note"])
        note.write_text(note.read_text("utf-8").replace("Toy Paper다", "Toy Paper이다"), encoding="utf-8")
        code, res = self.main("export", out["run_id"])
        self.assertEqual((code, res["action"]), (2, "refused"))
        self.assertIn("해시", res["error"])

    def test_missing_vault_does_not_change_verdict(self):
        self.fake.outputs = [GOOD]
        with mock.patch.object(pr, "EXPORT_DIR", self.vault / "없는 폴더"):
            code, out = self.main("explain", CK)
        self.assertEqual((code, out["status"], out["export"]["action"]), (0, "passed", "refused"))
        self.assertIn("노트 폴더가 없다", out["export"]["error"])

    def test_bad_run_id_rejected(self):
        with self.assertRaises(SystemExit):
            self.main("export", "../../etc")

    def test_file_url_encoding(self):
        if os.name == "nt":                                               # 드라이브 글자가 붙는다
            self.assertEqual(ee.file_url("C:/a b/논문.pdf", 3), "file:///C:/a%20b/%EB%85%BC%EB%AC%B8.pdf#page=3")
        else:
            self.assertEqual(ee.file_url("/a b/논문.pdf", 3), "file:///a%20b/%EB%85%BC%EB%AC%B8.pdf#page=3")


def make_paper_pdf(path=None, title="Robust Detection of Study Habits in Classes", meta=None,
                   lines=("Gildong Hong1, Jane Roe2", "1 Sample University, Nowhere", "hong@example.invalid", "Abstract",
                          "We study spaced repetition.", "Proceedings of the Workshop, July 2024")):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 90), title, fontsize=18)
    for i, line in enumerate(lines):
        page.insert_text((72, 130 + 16 * i), line, fontsize=10, fontname="korea" if any("가" <= c <= "힣" for c in line)
                         else "helv")
    doc.new_page().insert_text((72, 90), "Page two text 1999.", fontsize=10)
    if meta:
        doc.set_metadata(meta)
    data = doc.tobytes()
    if path:
        Path(path).write_bytes(data)
    return data


class CitekeySuggestTest(unittest.TestCase):
    """resolve_meta 규칙과 같은 조합, PDF 메타데이터·1쪽만, 외부 조회 없음."""

    def test_page1_only(self):
        r = cs.suggest(make_paper_pdf())
        self.assertEqual(r["citekey"], "hong2024robust")
        self.assertEqual((r["author"]["source"], r["year"]["source"], r["title"]["source"]),
                         ("page1:after-title", "page1:month-year", "page1:largest-font"))
        self.assertEqual(r["pages"], 2)

    def test_same_rule_as_resolve_meta(self):
        r = cs.suggest(make_paper_pdf())
        p = {"authors": [r["author"]["value"]], "year": r["year"]["value"], "title": r["title"]["value"]}
        self.assertEqual(r["citekey"], resolve_meta.base_citekey(p))
        r = cs.suggest(make_paper_pdf(title="How to Read a Sample"))      # how·to·a는 불용어
        self.assertEqual(r["citekey"], "hong2024read")

    def test_metadata_used_when_plausible_and_on_page(self):
        meta = {"title": "Robust Detection of Study Habits in Classes", "author": "Müller, Anna; Bob Kim",
                "creationDate": "D:20200101000000"}
        r = cs.suggest(make_paper_pdf(meta=meta))
        self.assertEqual((r["citekey"], r["author"]["source"], r["title"]["source"]),
                         ("muller2024robust", "metadata", "metadata"))

    def test_junk_metadata_ignored(self):
        r = cs.suggest(make_paper_pdf(meta={"title": "paper.dvi", "author": "Windows User", "creationDate": ""}))
        self.assertEqual((r["citekey"], r["title"]["source"], r["author"]["source"]),
                         ("hong2024robust", "page1:largest-font", "page1:after-title"))

    def test_korean_author_kept(self):
        r = cs.suggest(make_paper_pdf(title="Zero Trust Policy Review", lines=("홍길동, 김철수", "가나대학교",
                                                                          "Published online: 3 March 2025")))
        self.assertEqual(r["citekey"], "홍길동2025zero")
        self.assertEqual(r["year"]["source"], "page1:published")

    def test_year_priority_and_received_skipped(self):
        r = cs.suggest(make_paper_pdf(lines=("Gildong Hong", "arXiv:2205.99998v1 [cs.CL] 17 Nov 2022", "Abstract")))
        self.assertEqual((r["year"]["value"], r["year"]["source"]), ("2022", "page1:arxiv"))
        r = cs.suggest(make_paper_pdf(lines=("Gildong Hong", "Received: 9 September 2023 / Accepted: 1 May 2024",
                                             "Abstract", "In August 2025 we deployed it.")))
        self.assertEqual(r["year"]["value"], "2025")

    def test_missing_parts_fall_back(self):
        r = cs.suggest(make_paper_pdf(lines=("Abstract", "no names here")))
        self.assertTrue(r["citekey"].startswith("anon"))
        self.assertIn("첫 저자를 찾지 못했다(anon)", r["warnings"])
        self.assertIn(r["year"]["source"], ("none", "metadata:creationDate"))   # 1쪽에 연도가 없다(2쪽의 1999는 읽지 않음)
        self.assertNotIn("1999", r["citekey"])

    def test_rejects_non_pdf(self):
        with self.assertRaises(cs.SuggestError):
            cs.suggest(b"hello")
        with self.assertRaises(cs.SuggestError):
            cs.suggest(b"%PDF-1.4 broken")

    def test_no_network(self):
        def no_net(*a, **k):
            raise AssertionError("네트워크 호출")
        with mock.patch.object(socket, "socket", no_net), mock.patch.object(socket, "create_connection", no_net):
            self.assertEqual(cs.suggest(make_paper_pdf())["citekey"], "hong2024robust")

    def test_cli_stdin_and_path(self):
        data = make_paper_pdf()
        cmd = [sys.executable, str(pr.ROOT / "scripts" / "paper_run.py"), "citekey", "-"]
        p = subprocess.run(cmd, input=data, capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["citekey"], "hong2024robust")
        p = subprocess.run(cmd, input=b"not a pdf", capture_output=True, timeout=60)
        self.assertEqual(p.returncode, 2)
        self.assertIn("error", json.loads(p.stdout))
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.pdf"
            f.write_bytes(data)
            p = subprocess.run(cmd[:-1] + [str(f)], capture_output=True, timeout=60)
            self.assertEqual(json.loads(p.stdout)["citekey"], "hong2024robust")


class GateFixPipelineTest(RunBase):
    """A5 회차 기록, 내보내기 경로 경계."""

    def test_a5_model_failure_logs_elapsed_and_unknown_cost(self):
        def boom(*a, **k):
            raise pr.StageError("model_timeout", "claude 1800초 초과")
        with mock.patch.object(pr, "call_claude", boom):
            code, out = self.main("explain", CK, "--no-export")
        self.assertEqual((code, out["failure"]["code"]), (2, "model_timeout"))
        a = out["attempts_log"][0]
        self.assertEqual((a["attempt"], a["pass"], a["cost_usd"], a["cost_unknown"], a["stopped"]),
                         (1, None, None, True, "model_timeout"))
        self.assertIsInstance(a["wall_seconds"], float)

    def test_a5_cancel_logs_interrupted(self):
        def cancelled(*a, **k):
            raise KeyboardInterrupt                                  # SIGTERM → _sigterm → KeyboardInterrupt
        with mock.patch.object(pr, "call_claude", cancelled):
            code, out = self.main("explain", CK, "--no-export")
        self.assertEqual((code, out["status"]), (2, "interrupted"))
        self.assertEqual((out["attempts_log"][0]["stopped"], out["attempts_log"][0]["cost_unknown"]), ("interrupted", True))

    def test_s03_symlinked_vault_dir_refused(self):
        elsewhere = Path(self.tmp.name) / "elsewhere"
        elsewhere.mkdir()
        self.vault.rmdir()
        self.vault.symlink_to(elsewhere, target_is_directory=True)
        self.fake.outputs = [GOOD]
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["export"]["action"]), (0, "refused"))
        self.assertIn("심볼릭 링크", out["export"]["error"])
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_s03_symlink_at_target_name_not_followed(self):
        outside = Path(self.tmp.name) / "outside.md"
        outside.write_text("바깥 파일", encoding="utf-8")
        (self.vault / f"{CK}-explain.md").symlink_to(outside)
        self.fake.outputs = [GOOD]
        _, out = self.main("explain", CK)
        self.assertEqual(Path(out["export"]["path"]).name, f"{CK}-explain-v2.md")
        self.assertEqual(outside.read_text("utf-8"), "바깥 파일")

    def test_s03_run_id_and_citekey_must_be_single_segments(self):
        self.fake.outputs = [GOOD]
        _, out = self.main("explain", CK, "--no-export")
        run_dir = self.runs / out["run_id"]
        st = json.loads((run_dir / "state.json").read_text("utf-8"))
        for bad in ({"citekey": "../x"}, {"citekey": "a/b"}, {"run_id": "20261125-000000-other-explain"}):
            with self.subTest(bad=bad):
                with self.assertRaises(ee.ExportError):
                    ee._check_passed_note(run_dir, st | bad, self.out)
        res = ee.export_run(run_dir, self.vault, self.log, self.out, workspace=self.ws)
        self.assertEqual(res["action"], "exported")


class GateFix2PipelineTest(RunBase):
    """잔여(기록 폴더 링크·dir_fd 기준 생성)."""

    def test_symlinked_log_dir_refused_before_vault_write(self):
        outside = Path(self.tmp.name) / "outside-logs"
        outside.mkdir()
        self.log.parent.parent.mkdir(parents=True, exist_ok=True)
        self.log.parent.symlink_to(outside, target_is_directory=True)      # cache/exports → 바깥 폴더
        self.fake.outputs = [GOOD]
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["export"]["action"]), (0, "refused"))
        self.assertIn("링크이거나" if os.name == "nt" else "심볼릭 링크", out["export"]["error"])   # Windows는 요소마다 링크·폴더를 본다(open_dir_chain)
        self.assertEqual(list(outside.iterdir()), [])                       # 바깥에 아무것도 안 씀
        self.assertEqual(list(self.vault.iterdir()), [])                    # Vault에도 쓰기 전에 멈춤

    def test_log_dir_created_via_dir_fd(self):
        self.fake.outputs = [GOOD]
        code, out = self.main("explain", CK)
        self.assertEqual((code, out["export"]["action"]), (0, "exported"))
        self.assertTrue(self.log.is_file() and not self.log.parent.is_symlink())
        self.assertEqual(json.loads(self.log.read_text("utf-8").splitlines()[-1])["action"], "exported")

    @unittest.skipIf(os.name == "nt", "Windows에는 dir_fd가 없어 open_dir_chain이 fd 대신 None을 돌려준다")
    def test_open_dir_chain_refuses_symlink_component(self):
        real = Path(self.tmp.name) / "real"
        (real / "sub").mkdir(parents=True)
        (Path(self.tmp.name) / "link").symlink_to(real, target_is_directory=True)
        fd = ee.open_dir_chain(Path(self.tmp.name), ["real", "sub"])
        os.close(fd)
        with self.assertRaises(ee.ExportError):
            ee.open_dir_chain(Path(self.tmp.name), ["link", "sub"])


class SuggestLimitsTest(unittest.TestCase):
    """이미지 추출 안 함, 입력 크기·줄·글자 상한, CPU 제한."""

    def pdf_with_image(self):
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 90), "Robust Detection of Study Habits in Classes", fontsize=18)
        page.insert_text((72, 130), "Gildong Hong, Jane Roe", fontsize=10)
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 64, 64), False)
        pix.clear_with(200)
        page.insert_image(pymupdf.Rect(72, 150, 200, 278), pixmap=pix)
        page.insert_text((72, 300), "Proceedings of the Workshop, July 2024", fontsize=10)
        return doc.tobytes()

    def test_no_image_extraction(self):
        calls = []
        orig = pymupdf.Page.get_text

        def spy(page, option="text", **kw):
            res = orig(page, option, **kw)
            calls.append((option, kw.get("flags"), res))
            return res
        with mock.patch.object(pymupdf.Page, "get_text", spy):
            r = cs.suggest(self.pdf_with_image())
        self.assertEqual(r["citekey"], "hong2024robust")
        dict_calls = [c for c in calls if c[0] == "dict"]
        self.assertTrue(dict_calls)
        for _, flags, res in dict_calls:
            self.assertFalse(flags & pymupdf.TEXT_PRESERVE_IMAGES)
            self.assertFalse([b for b in res["blocks"] if b.get("type") == 1])      # 이미지 블록 없음
        for opt, flags, _ in calls:
            self.assertFalse((flags or 0) & pymupdf.TEXT_PRESERVE_IMAGES, opt)

    def test_input_size_and_text_caps(self):
        data = make_paper_pdf()
        with mock.patch.object(cs, "MAX_INPUT_BYTES", len(data) - 1):
            with self.assertRaises(cs.SuggestError):
                cs.suggest(data)
        with mock.patch.object(cs, "MAX_TEXT_CHARS", 20), mock.patch.object(cs, "MAX_LINES", 1):
            r = cs.suggest(data)
        self.assertTrue(any("글자가 20자" in w for w in r["warnings"]))
        self.assertTrue(any("줄이 1개" in w for w in r["warnings"]))

    def test_line_cap_inside_single_block(self):
        """한 블록에 줄이 MAX_LINES보다 많아도 멈추고 경고한다."""
        class FakePage:
            rect = pymupdf.Rect(0, 0, 600, 800)

            def get_text(self, option, flags=None, clip=None):
                lines = [{"dir": (1, 0), "bbox": (72, 10 + i * 0.1, 500, 12 + i * 0.1),
                          "spans": [{"text": f"line {i}", "size": 10}]} for i in range(5001)]
                return {"blocks": [{"type": 0, "lines": lines}]}
        warnings = []
        rows = cs.page_lines(FakePage(), warnings)
        self.assertEqual(len(rows), cs.MAX_LINES)
        self.assertEqual(len(warnings), 1)
        self.assertIn(str(cs.MAX_LINES), warnings[0])

    def test_cli_applies_cpu_limit(self):
        cmd = [sys.executable, str(pr.ROOT / "scripts" / "paper_run.py"), "citekey", "-"]
        p = subprocess.run(cmd, input=make_paper_pdf(), capture_output=True, timeout=60)
        out = json.loads(p.stdout)
        self.assertEqual(out["limits"]["cpu"], "set")
        self.assertIn("memory" if os.name == "nt" else "as", out["limits"])   # macOS는 as가 unsupported로 기록된다. Windows는 Job의 메모리 제한


class LockFileTests(unittest.TestCase):
    """requirements.lock.txt가 지금 가상환경에 설치된 판과 같고(직접 의존성도 잠금 안에 있다) 모두 해시가 있다."""

    def test_lock_matches_installed(self):
        import importlib.metadata as md
        root = pr.REPO
        lock = {}
        for block in (root / "requirements.lock.txt").read_text("utf-8").replace("\\\n", " ").splitlines():
            if block.strip() and not block.startswith("#"):
                spec, *rest = block.split()
                name, ver = spec.split("==")
                lock[name.lower().replace("_", "-")] = ver
                self.assertTrue([r for r in rest if r.startswith("--hash=sha256:")], name)
                if "platform_system" in block and os.name != "nt":
                    continue
                self.assertEqual(md.version(name), ver, name)
        for line in (root / "requirements.txt").read_text("utf-8").splitlines():
            if "==" in line and not line.startswith("#"):
                name, ver = line.split("==")
                self.assertEqual(lock[name.strip().lower().replace("_", "-")], ver.strip(), name)


if __name__ == "__main__":
    unittest.main()
