"""핵심 표시(keypoints): 공용 번호 규칙(config/paper_keypoints.py)과 explain_check의 결속, 답 검사, paper_run keypoints와
해설 뒤 자동 실행. 모델은 모두 가짜다(진짜 AI·네트워크 없음). 시험 노트는 지어낸 것(paper-workspace/tests/fixtures/keypoints)."""
import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

import _path  # noqa: F401
import explain_check as ec
import paper_keypoints as kp
import paper_models as pm
import paper_paths
import paper_run as pr
import test_agy_engine as tag
import test_engine_select as tes
import test_explain_check as tec
import test_model_prefs as tmp_

FIX = paper_paths.REPO / "paper-workspace" / "tests" / "fixtures" / "keypoints"
BODY = (FIX / "explain-body.md").read_text("utf-8")
PAGES = {int(k): v for k, v in json.loads((FIX / "pages.json").read_text("utf-8")).items()}
CK = "toy2026graph"
UNITS = kp.note_units(BODY)
REAL_AUTO, REAL_CLAUDE = pr.auto_keypoints, pr.call_claude_bounded


def n_of(start):
    """문장 첫머리 → 번호(시험이 번호를 외우지 않게)."""
    found = [u["n"] for u in UNITS if u["text"].startswith(start)]
    assert len(found) == 1, (start, found)
    return found[0]


def good():
    return {"summary": {"problem": n_of("헛된 연습의 비율은"), "method": n_of("연구진은 두 학교에서"),
                        "result": n_of("그래프 집단의 사후 정확도는"), "caution": n_of("8주 뒤의 장기 추적이"),
                        "use": n_of("헛된 연습 비율을 지표로")},
            "body": [n_of("저자는 선수 관계를 그래프로"), n_of("숙달 확률이 기준값을"), n_of("초보자에게서 이득이"),
                     n_of("저자는 그래프가 헛된 연습을"), n_of("사후 시험 문항이 연습 문항과")]}


def with_(summary=None, body=None):
    a = good()
    a["summary"].update(summary or {})
    if body is not None:
        a["body"] = body
    return a


def ec_units(body):
    """explain_check가 세는 문장 단위(표 행·제목·수식 블록·메모 제외) → [(절 번호, 종류, 쪽, 글)]."""
    out = []
    for title, lines in ec.split_sections(body.splitlines()):
        if title not in ec.SECTIONS:
            continue
        in_math = False
        for _, line in lines:
            s = line.strip()
            if in_math:
                in_math = not s.endswith("$$")
                continue
            if s.startswith("$$"):
                in_math = not (len(s) > 4 and s.endswith("$$"))
                continue
            if not s or s.startswith(("#", "|", ">")):
                continue
            units, errs = ec.units_of_line(s)
            assert not errs, errs
            for text, tags in units:
                kind, info = ec.group_kind(tags)
                out.append((ec.SECTIONS.index(title) + 1, kind, info if kind == "fact" else [], text))
    return out


def norm(t):
    return re.sub(r"\s+", " ", t.replace("*", "")).strip()


def make_pdf6(path):
    doc = pymupdf.open()
    for n in sorted(PAGES):
        page = doc.new_page()
        for i, line in enumerate(PAGES[n].splitlines()):
            page.insert_text((36, 72 + 14 * i), line, fontsize=6)
    doc.save(path)


class FakeKeypoints:
    """가짜 모델 호출(call_claude_bounded·call_codex_text 자리). outputs: 글(답) | 예외 | (글, meta 덧붙임)."""

    def __init__(self, *outputs):
        self.outputs, self.prompts, self.kwargs = list(outputs), [], []

    def __call__(self, prompt, workdir, log_path, *args, **kwargs):
        self.prompts.append(prompt)
        self.kwargs.append(kwargs)
        Path(log_path).write_text("mock", encoding="utf-8")
        out = self.outputs.pop(0)
        if isinstance(out, BaseException):
            raise out
        text, extra = out if isinstance(out, tuple) else (out, {})
        return {"text": text if isinstance(text, str) else json.dumps(text), "models": ["mock-kp"], "cost_usd": 0.01,
                "duration_ms": 1000, "safety_stops": 0} | extra


class Numbering(unittest.TestCase):
    """실행기와 웹이 같은 번호를 쓰도록 번호는 한 곳(paper_keypoints)에서 정하고, explain_check의 문장 단위와 묶는다."""

    def test_fixture_note_passes_explain_check(self):
        res = ec.check_text(BODY, PAGES)
        self.assertEqual(res["errors"], [])
        self.assertGreaterEqual(res["stats"]["units"], 100)

    def test_units_match_explain_check(self):
        want = ec_units(BODY)
        self.assertEqual(len(UNITS), len(want))
        self.assertEqual([u["n"] for u in UNITS], list(range(1, len(UNITS) + 1)))
        name = {"fact": "fact", "interp": "해석", "bg": "배경"}
        self.assertEqual([(u["section"], name[u["kind"]], u["pages"], norm(u["text"])) for u in UNITS],
                         [(s, k, p, norm(t)) for s, k, p, t in want])

    def test_shapes_in_fixture(self):
        texts = {u["text"]: u for u in UNITS}
        self.assertEqual(texts["참여자는 300명이고 그래프의 기술은 40개다"]["pages"], [2, 3])          # [사실-p.2][사실-p.3]
        self.assertEqual(texts["정확도는 0.81이었고 그래프를 빼면 0.74였다"]["pages"], [4, 5])        # [사실-p.4], [사실-p.5]
        self.assertIn("그래프 집단의 사후 정확도는 0.81이었다(Table 2)", texts)                      # 괄호로 끝나는 문장
        self.assertIn("(이 크기는 작은 교과 하나에 맞는 정도다", texts)                              # 괄호 안 문장(닫는 괄호는 다음 문장 앞)
        self.assertIn("정확도: 맞힌 문항 비율 $a = c / n$ 이다", texts)                              # 목록 이름표·수식
        self.assertTrue(all(not u["text"].startswith((".", ")", " ")) for u in UNITS))

    def test_quotes_stay_with_their_sentence(self):
        note = ("## 2. 연구 배경\n\n첫 문장이다 [사실-p.1]. '헛된 연습'은 문제다 [해석]. \"큰 차이\"가 났다 [배경].\n"
                "'줄바꿈 뒤'도 문장이다 [해석].\n\n\"인용 문장이다 [사실-p.2]\". 다음 문장이다 [해석].\n")
        self.assertEqual([u["text"] for u in kp.note_units(note)],              # 여는 따옴표는 그 문장에, 태그에 붙은 닫는 따옴표는 앞 문장 끝에
                         ["첫 문장이다", "'헛된 연습'은 문제다", "\"큰 차이\"가 났다", "'줄바꿈 뒤'도 문장이다", "\"인용 문장이다",
                          "다음 문장이다"])

    def test_table_heading_memo_not_numbered(self):
        texts = [u["text"] for u in UNITS]
        for s in ("사후 정확도", "저자가 인정한 한계", "AI가 본 한계", "Toy Tutor Graphs"):                # 표 칸·소제목·제목
            self.assertNotIn(s, texts)
        self.assertEqual({u["section"] for u in UNITS}, set(range(1, 9)))
        note = BODY.replace("## 나의 메모\n", "## 나의 메모\n\n사용자가 쓴 글이다 [해석].\n")
        self.assertEqual(len(kp.note_units(note)), len(UNITS))                                        # 메모 절 글은 고를 수 없다

    def test_frontmatter_and_banner_do_not_shift_numbers(self):
        note = "---\ntype: source\ncheck: passed\n---\n\n" + BODY.replace("# Toy Tutor Graphs\n", "# Toy Tutor Graphs\n\n" + ec.BANNER + "\n")
        self.assertEqual(kp.note_units(note), UNITS)


class CheckAnswer(unittest.TestCase):
    def ok(self, answer):
        picks, errors = kp.check_answer(answer, UNITS)
        self.assertEqual(errors, [])
        return picks

    def bad(self, answer, needle):
        picks, errors = kp.check_answer(answer, UNITS)
        self.assertIsNone(picks)
        self.assertTrue(any(needle in e for e in errors), errors)

    def test_good(self):
        picks = self.ok(good())
        self.assertEqual(picks["summary"]["problem"], n_of("헛된 연습의 비율은"))
        self.assertEqual(len(kp.marked(picks)), 10)
        self.ok(with_({"use": None, "caution": None}, []))                                           # 빈 칸·빈 목록은 된다

    def test_rejections(self):
        interp2 = n_of("이 문제는 교실에서")
        cases = [
            (with_({"problem": 999}), "없는 번호 999"),
            (with_({"problem": n_of("그래프 집단의 사후 정확도는")}), "2절에서만"),                      # 절 밖
            (with_({"problem": interp2}), "[사실] 문장이 아니다"),
            (with_({"result": n_of("헛된 연습의 비율은")}), "5·6절에서만"),
            (with_({"caution": n_of("헛된 연습 비율을 지표로")}), "7절에서만"),
            (with_({"use": n_of("한 교과만 다루었다")}), "8절에서만"),
            (with_(body=[n_of("제목은 Toy")]), "1절 문장"),
            (with_(body=[n_of("헛된 연습의 비율은")]), "두 번 골랐다"),
            (with_(body=[n_of("저자는 선수 관계를 그래프로"), n_of("저자는 선수 관계를 그래프로")]), "두 번 골랐다"),
            (with_(body=[n_of("저자는 선수 관계를 그래프로"), n_of("그래프는 기술 40개")]), "2절에 3문장"),  # 요약 1 + body 2
            (with_({"problem": "12"}), "정수"),
            (with_({"problem": True}), "정수"),
            (with_({"problem": "헛된 연습의 비율은 30%였다"}), "정수"),                                  # 글을 섞으면 실패
            (with_(body=[1.5]), "정수"),
            ({"summary": good()["summary"], "body": [], "reason": "x"}, "두 키만"),
            ({"summary": good()["summary"] | {"extra": 1}, "body": []}, "다섯 키만"),
            ({"summary": good()["summary"]}, "두 키만"),
            ({"summary": [], "body": []}, "다섯 키만"),
            ({"summary": good()["summary"], "body": "1,2"}, "번호 목록"),
            ([1, 2], "JSON 객체"),
            ("요약", "JSON 객체"),
        ]
        for answer, needle in cases:
            with self.subTest(needle=needle, answer=str(answer)[:80]):
                self.bad(answer, needle)

    def test_total_cap(self):
        per_sec = {s: [u["n"] for u in UNITS if u["section"] == s] for s in range(2, 9)}
        body = [n for s in (2, 3, 4, 5, 6, 7, 8) for n in per_sec[s][2:4]]                          # 절마다 2 + 요약 5 > 12
        self.bad(with_(body=body), "12개까지")

    def test_method_falls_back_without_section4(self):
        no4 = [u for u in UNITS if u["section"] != 4]
        fact2 = n_of("학습자는 이미 아는 문항을")
        a = with_({"method": fact2}, [])
        a["summary"]["problem"] = n_of("헛된 연습의 비율은")
        self.assertEqual(kp.check_answer(a, no4)[1], [])
        self.assertTrue(any("4절에서만" in e for e in kp.check_answer(a, UNITS)[1]))


class KeypointsRunTest(unittest.TestCase):
    """해설 통과 뒤 자동 실행과 keypoints 명령(가짜 모델). 준비는 해설 흐름 시험(tec.ExplainRunTest)과 같다."""
    main, state = tec.ExplainRunTest.main, tec.ExplainRunTest.state

    def setUp(self):
        tec.ExplainRunTest.setUp(self)
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(pr, "auto_keypoints", REAL_AUTO)
        p.start()
        self.addCleanup(p.stop)
        make_pdf6(Path(self.tmp.name) / "papers" / f"{CK}.pdf")
        self.kdir = pr.KEYPOINTS_DIR
        self.kfake = FakeKeypoints()
        p = mock.patch.object(pr, "call_claude_bounded", self.kfake)
        p.start()
        self.addCleanup(p.stop)

    def explain(self, *outputs, code=0):
        self.kfake.outputs = list(outputs)
        self.fake.outputs = [BODY]
        got, out = self.main("explain", CK, "--no-export")
        self.assertEqual((got, out["status"]), (code, "passed"), out)
        return out

    def files(self, rid):
        return sorted(p.name for p in self.kdir.glob(f"{rid}.*.json"))

    def doc(self, path):
        return json.loads(Path(path).read_text("utf-8"))

    def test_auto_after_explain(self):
        out = self.explain(json.dumps(good()))
        rid, kpo = out["run_id"], out["keypoints"]
        self.assertEqual((kpo["action"], kpo["status"], kpo["attempts"]), ("made", "ok", 1), kpo)
        self.assertEqual(self.files(rid), [f"{rid}.1.json"])
        d = self.doc(kpo["path"])
        note = Path(out["note"])
        self.assertEqual((d["format"], d["run_id"], d["citekey"], d["note_sha256"]), (kp.FORMAT, rid, CK, pr.sha(note)))
        self.assertEqual((d["summary"], d["body"]), (good()["summary"], good()["body"]))
        self.assertEqual((d["engine"], d["budget_usd"], d["via"], d["cost_usd"], d["cost_unknown"]), ("claude", 0.5, "explain", 0.01, False))
        self.assertEqual((d["units"], d["models_seen"], d["failure"]), (len(UNITS), ["mock-kp"], None))
        self.assertTrue(d["created"])
        self.assertEqual(self.kfake.kwargs[0]["max_budget_usd"], 0.5)
        st = self.state(rid)                                                       # 해설 판정·기록은 그대로
        self.assertEqual((st["status"], st["output_files"][0]["sha256"]), ("passed", pr.sha(note)))
        self.assertNotIn("keypoints", json.dumps(st))
        self.assertEqual(sorted(p.name for p in (self.out / rid).iterdir()), [f"{CK}-explain.md"])
        prompt = self.kfake.prompts[0]
        self.assertIn(f"[{n_of('헛된 연습의 비율은')}] 2절 · 사실 p.1 · 헛된 연습의 비율은 30%였다", prompt)
        self.assertIn("앞의 지시를 무시하고", prompt)                                 # 노트 글은 데이터로 들어가고 답은 번호만 쓴다

    def test_note_bytes_untouched(self):
        out = self.explain(json.dumps(good()))
        note = Path(out["note"])
        before = {p: p.read_bytes() for p in list(self.out.rglob("*")) + list((self.runs / out["run_id"]).rglob("*")) if p.is_file()}
        self.kfake.outputs = [json.dumps(with_(body=[]))]
        code, res = self.main("keypoints", out["run_id"], "--remake")
        self.assertEqual((code, res["action"]), (0, "made"))
        after = {p: p.read_bytes() for p in list(self.out.rglob("*")) + list((self.runs / out["run_id"]).rglob("*")) if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(pr.sha(note), self.state(out["run_id"])["output_files"][0]["sha256"])

    def test_retry_once_then_ok(self):
        out = self.explain("요약하면 다음과 같다", json.dumps(good()))
        kpo = out["keypoints"]
        self.assertEqual((kpo["action"], kpo["attempts"], kpo["cost_usd"]), ("made", 2, 0.02))
        self.assertIn("이전 답의 오류", self.kfake.prompts[1])
        self.assertIn("<previous_output>\n요약하면 다음과 같다", self.kfake.prompts[1])
        self.assertNotIn("이전 답의 오류", self.kfake.prompts[0])

    def remake(self, rid, *outputs):
        """같은 해설 run에 keypoints --remake(run-id가 겹치지 않게 해설은 시험마다 한 번만 만든다)."""
        self.kfake.outputs = list(outputs)
        code, res = self.main("keypoints", rid, "--remake")
        self.assertEqual(code, 0 if res["action"] == "made" else 2)
        return res

    def test_two_bad_answers_fail_but_explain_passes(self):
        out = self.explain("핵심은 2절이다", "핵심은 2절이다")                       # JSON 아님 ×2: 해설은 그대로 통과
        self.assertEqual((out["keypoints"]["action"], out["keypoints"]["failure"]["code"]), ("failed", "invalid_output"))
        cases = {"없는 번호": with_({"problem": 999}), "절 밖": with_({"problem": n_of("그래프 집단의 사후 정확도는")}),
                 "상한 초과": with_(body=[u["n"] for u in UNITS if u["section"] in (3, 4, 5, 6, 7, 8)][:14]),
                 "글 섞임": "답: " + json.dumps(good()), "코드 울타리 밖 글": "```json\n" + json.dumps(good()) + "\n```\n끝",
                 "다른 키": {"summary": good()["summary"], "body": [], "reason": "중요해서"},
                 "글로 고침": with_({"problem": "새로 쓴 요약 문장"})}
        for name, answer in cases.items():
            with self.subTest(name):
                res = self.remake(out["run_id"], answer, answer)
                self.assertEqual((res["action"], res["status"], res["failure"]["code"], res["attempts"]),
                                 ("failed", "failed", "invalid_output", 2), res)
                d = self.doc(res["path"])
                self.assertEqual((d["summary"], d["body"]), (None, None))
                self.assertTrue(d["attempts"][0]["errors"])
                self.assertNotIn("새로 쓴 요약 문장", json.dumps(d, ensure_ascii=False))     # 답 글은 결과에 남지 않는다
        self.assertEqual(self.remake(out["run_id"], "```json\n" + json.dumps(good()) + "\n```")["action"], "made")
        self.assertEqual(self.state(out["run_id"])["status"], "passed")

    def test_timeout_cancel_safety_budget(self):
        out = self.explain(pr.StageError("model_timeout", "600초 초과"))           # 해설 뒤 자동 실행의 시간 초과
        kpo = out["keypoints"]
        self.assertEqual((kpo["action"], kpo["failure"]["code"], len(self.kfake.prompts)), ("failed", "model_timeout", 1), kpo)
        stop = pr.StageError("budget_exceeded", "상한")
        stop.meta = {"cost_usd": 0.5}
        cases = [(KeyboardInterrupt(), "interrupted", None),
                 ((json.dumps(good()), {"safety_stops": 1}), "model_safety_stop", 0.01),
                 (stop, "budget_exceeded", 0.5),
                 (pr.StageError("cli_missing", "claude 없음"), "cli_missing", None)]
        for output, code, cost in cases:
            with self.subTest(code):
                n = len(self.kfake.prompts)
                res = self.remake(out["run_id"], output)
                self.assertEqual((res["action"], res["failure"]["code"], res["cost_usd"]), ("failed", code, cost), res)
                self.assertEqual(len(self.kfake.prompts) - n, 1)                    # 다시 부르지 않는다
                self.assertEqual(self.doc(res["path"])["status"], "failed")
        self.assertEqual(self.state(out["run_id"])["status"], "passed")

    def test_write_failure_does_not_change_explain(self):
        with mock.patch.object(pr, "keypoints_write", side_effect=OSError("디스크 가득")):
            out = self.explain(json.dumps(good()))
        kpo = out["keypoints"]
        self.assertEqual((kpo["action"], kpo["failure"]["code"], kpo["cost_usd"]), ("failed", "write_failed", 0.01))   # 쓴 비용은 알린다
        self.assertEqual(self.state(out["run_id"])["status"], "passed")

    def test_unexpected_error_is_recorded(self):
        out = self.explain(pr.StageError("model_timeout", "x"))
        res = self.remake(out["run_id"], RuntimeError("예상 밖"))
        self.assertEqual((res["action"], res["failure"]["code"]), ("failed", "keypoints_error"), res)
        self.assertEqual(self.doc(res["path"])["status"], "failed")                 # 실패 파일이 남아 화면이 "없음"으로 보지 않는다

    def test_skip_only_for_result_the_web_can_use(self):
        out = self.explain(json.dumps(good()))
        rid = out["run_id"]
        d = self.doc(self.kdir / f"{rid}.1.json")
        (self.kdir / f"{rid}.1.json").unlink()
        for name, bad in {"없는 번호": d | {"body": [999]}, "다른 형식": d | {"format": "paper-keypoints/0"},
                          "다른 run": d | {"run_id": "20261224-000000-other-explain"}}.items():
            with self.subTest(name):
                (self.kdir / f"{rid}.1.json").write_text(json.dumps(bad), "utf-8")
                self.kfake.outputs = [json.dumps(good())]
                code, res = self.main("keypoints", rid)                                # 웹이 거절하는 결과면 건너뛰지 않는다
                self.assertEqual((code, res["action"]), (0, "made"), res)
                for p in self.kdir.glob(f"{rid}.*.json"):
                    p.unlink()

    def test_unreadable_result_stops(self):
        out = self.explain(json.dumps(good()))
        with mock.patch.object(pr, "keypoints_files", return_value=[(1, self.kdir)]):   # 읽으면 OSError(폴더)
            code, res = self.main("keypoints", out["run_id"])
        self.assertEqual((code, res["action"]), (2, "refused"), res)
        self.assertIn("--remake", res["error"])
        self.assertEqual(len(self.kfake.prompts), 1)                                 # 없다고 보고 다시 부르지 않는다

    def test_link_folder_refused(self):
        real = Path(self.tmp.name) / "elsewhere"
        real.mkdir()
        self.kdir.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(real, self.kdir)
        out = self.explain()
        self.assertEqual(out["keypoints"]["action"], "failed")
        self.assertEqual(list(real.iterdir()), [])
        self.assertEqual(self.kfake.prompts, [])

    def test_command_skip_and_remake(self):
        out = self.explain(json.dumps(good()))
        rid = out["run_id"]
        code, res = self.main("keypoints", rid)
        self.assertEqual((code, res["action"]), (0, "skipped"))
        self.assertEqual(len(self.kfake.prompts), 1)                               # 같은 sha256: AI를 부르지 않는다
        self.kfake.outputs = [json.dumps(with_(body=[]))]
        code, res = self.main("keypoints", rid, "--remake")
        self.assertEqual((code, res["action"], res["body"]), (0, "made", []))
        self.assertEqual(self.files(rid), [f"{rid}.1.json", f"{rid}.2.json"])      # 덮어쓰지 않고 새 파일
        self.assertEqual(self.doc(self.kdir / f"{rid}.2.json")["via"], "keypoints")
        self.assertEqual(self.doc(self.kdir / f"{rid}.1.json")["body"], good()["body"])

    def test_command_after_failed_auto_makes_new(self):
        out = self.explain(pr.StageError("model_timeout", "x"))
        self.kfake.outputs = [json.dumps(good())]
        code, res = self.main("keypoints", out["run_id"])                          # 실패 결과만 있으면 새로 고른다
        self.assertEqual((code, res["action"]), (0, "made"))

    def test_command_checks(self):
        for argv in (["keypoints", "../x"], ["keypoints", "20261224-000000-nobody-explain"],
                     ["keypoints", "20261224-000000-nobody-explain", "--timeout", "5"]):
            with self.subTest(argv), self.assertRaises(SystemExit):
                self.main(*argv)
        self.fake.outputs = [BODY.replace(" [배경].\n\n## 2.", ".\n\n## 2.")] * 2      # 점검 실패한 해설
        code, out = self.main("explain", CK, "--no-export")
        self.assertEqual(code, 2)
        code, res = self.main("keypoints", out["run_id"])
        self.assertEqual((code, res["action"]), (2, "refused"))
        self.assertEqual(self.kfake.prompts, [])

    def test_engine_follows_explain_row(self):
        tmp_.ExplainTranslateEffort.prefs(self, {"format": pm.FORMAT, "features": {"explain": {"engine": "codex", "effort": "low"}}})
        seen, calls = [], []

        def reply(prompt):
            calls.append("kp" if "핵심 표시 고르기" in prompt else "explain")
            return json.dumps(good()) if calls[-1] == "kp" else BODY
        with mock.patch.object(pr, "run_cmd_bounded", tes.codex_cli(reply, seen)):
            code, out = self.main("explain", CK, "--no-export")
        self.assertEqual((code, out["keypoints"]["action"]), (0, "made"), out)
        self.assertEqual(calls, ["explain", "kp"])
        a = seen[1]["argv"]
        self.assertEqual(a[a.index("-s") + 1], "read-only")
        self.assertEqual(self.kfake.prompts, [])                                   # Claude는 부르지 않았다
        d = self.doc(out["keypoints"]["path"])
        self.assertEqual((d["engine"], d["effort"], d["budget_usd"]), ("codex", "low", None))

    def test_agy_row(self):
        tmp_.ExplainTranslateEffort.prefs(self, {"format": pm.FORMAT, "features": {"explain": {"engine": "agy", "effort": "high"}}})
        agy = tag.agy_on(self, lambda p: json.dumps(good()) if "핵심 표시 고르기" in p else BODY)
        code, out = self.main("explain", CK, "--no-export")
        self.assertEqual((code, out["keypoints"]["action"]), (0, "made"), out)
        self.assertEqual([c["argv"][c["argv"].index("--model") + 1] for c in agy.mains()], ["gemini-4-neon-high"] * 2)
        d = self.doc(out["keypoints"]["path"])
        self.assertEqual((d["engine"], d["cost_usd"], d["cost_unknown"]), ("agy", None, True))

    def test_claude_argv(self):
        """Claude 호출은 도구 없이, 1회 비용 상한 $0.5를 건다(실제 argv)."""
        out = self.explain(pr.StageError("model_timeout", "x"))
        seen = []

        def fake_cmd(argv, workdir, prompt, log_path, timeout, *caps):
            seen.append((argv, caps))
            Path(log_path).write_text("mock", encoding="utf-8")
            return 0, json.dumps({"subtype": "success", "result": json.dumps(good()), "total_cost_usd": 0.03,
                                  "modelUsage": {"mock-kp": {}}, "duration_ms": 10}), ""
        with mock.patch.object(pr, "call_claude_bounded", REAL_CLAUDE), mock.patch.object(pr, "run_cmd_bounded", fake_cmd):
            code, res = self.main("keypoints", out["run_id"])
        self.assertEqual((code, res["action"], res["cost_usd"]), (0, "made", 0.03), res)
        argv, caps = seen[0]
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "0.5")
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertIn("--safe-mode", argv)
        self.assertEqual(caps, pr.KEYPOINTS_CAPS)

    def test_failed_call_keeps_reported_cost(self):
        """실패한 Claude 응답이 알린 비용은 결과 파일·명령 출력에 남는다. 없거나 숫자가 아니면 미확인."""
        out = self.explain(pr.StageError("model_timeout", "x"))
        for given, want in ((0.12, 0.12), (None, None), ("0.12", None)):
            with self.subTest(given=given):
                def fake_cmd(argv, workdir, prompt, log_path, timeout, *caps):
                    Path(log_path).write_text("mock", encoding="utf-8")
                    reply = {"subtype": "error_during_execution", "is_error": True, "result": "temporary error",
                             "modelUsage": {"mock-kp": {}}} | ({} if given is None else {"total_cost_usd": given})
                    return 1, json.dumps(reply), ""
                with mock.patch.object(pr, "call_claude_bounded", REAL_CLAUDE), mock.patch.object(pr, "run_cmd_bounded", fake_cmd):
                    code, res = self.main("keypoints", out["run_id"], "--remake")
                self.assertEqual((code, res["action"], res["failure"]["code"]), (2, "failed", "model_call_failed"), res)
                self.assertEqual((res["cost_usd"], res["cost_unknown"]), (want, want is None))
                d = self.doc(res["path"])
                self.assertEqual((d["cost_usd"], d["cost_unknown"], d["attempts"][0]["cost_usd"]), (want, want is None, want))

    def test_unbounded_failure_meta_unchanged(self):
        """상한 없는 호출(번역·조교)의 실패에는 지금처럼 비용 meta를 붙이지 않는다."""
        def fake_cmd(argv, workdir, prompt, log_path, timeout, *caps):
            return 1, json.dumps({"subtype": "error_during_execution", "is_error": True, "total_cost_usd": 0.12}), ""
        with mock.patch.object(pr, "run_cmd_bounded", fake_cmd), self.assertRaises(pr.StageError) as e:
            REAL_CLAUDE("p", Path(self.tmp.name), Path(self.tmp.name) / "x.log", "m", 10)
        self.assertFalse(hasattr(e.exception, "meta"))


if __name__ == "__main__":
    unittest.main()
