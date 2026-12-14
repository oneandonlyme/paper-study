"""설정 화면의 AI 모델·강도(config/paper_models.py)와 paper_run의 우선순위(명시한 CLI 인자 > 화면 파일 > settings.yaml).

진짜 claude·codex는 부르지 않는다. 독해 흐름은 하위 프로세스 자리(run_cmd)를 가짜 CLI로 바꿔 실제로 만든 argv를 기록하고,
해설·번역은 모델 호출 함수를 가짜로 바꿔 넘긴 강도를 본다. 화면 파일 자리(MODEL_PREFS)는 임시 폴더로 바꾼다.
"""
import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import paper_models as pm
import paper_run as pr
import paper_settings
import test_explain_check as tec
import test_paper_run as tpr
import test_translate as ttr

PAGE = {"format": pm.FORMAT, "features": {"read": {"model": "sonnet", "effort": "high"},
                                          "read_check": {"model": "gpt-6.2-sol", "effort": "xhigh"},
                                          "explain": {"model": "fable", "effort": "max"},
                                          "translate": {"model": "haiku", "effort": "low"}}}


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode("utf-8"))


class FileRules(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.f = self.root / "settings" / "models.json"

    def test_lists_follow_the_decision(self):
        big, small = pm.lists("explain", "claude"), pm.lists("tutor", "claude")
        for k in ("explain", "translate", "read"):                            # 달러 상한이 없거나 큰 작성 줄의 Claude
            self.assertEqual((pm.lists(k, "claude")["models"], pm.lists(k, "claude")["efforts"]),
                             (("opus", "sonnet", "haiku", "fable"), ("low", "medium", "high", "xhigh", "max")))
        self.assertEqual((pm.lists("read_check", "claude")["models"], pm.lists("read_check", "claude")["efforts"]),   # 검증 줄(Codex 검토 M2)
                         (("opus", "sonnet", "haiku"), ("low", "medium", "high", "xhigh")))
        for k in ("tutor", "ideas", "tutor_verify"):                          # 1회 달러 상한이 있는 줄의 Claude
            self.assertEqual((pm.lists(k, "claude")["models"], pm.lists(k, "claude")["efforts"]), (("opus", "sonnet", "haiku"), ("low", "medium", "high")))
        for k in pm.FEATURES:                                                 # Codex는 모든 줄이 같은 목록
            self.assertEqual((pm.lists(k, "codex")["models"], pm.lists(k, "codex")["efforts"]),
                             (("gpt-6.1-sol", "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6-luna"), paper_settings.EFFORTS))
            self.assertEqual(set(pm.FEATURES[k]["engines"]), {"claude", "codex", "agy"})
            self.assertEqual((pm.lists(k, "agy")["models"], pm.lists(k, "agy")["efforts"]),   # agy: Gemini만, low~high(2026.12.07. 결정)
                             (("gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen"), ("low", "medium", "high")))
        self.assertEqual({k for k, v in pm.FEATURES.items() if v["engine"] == "claude"}, {"explain", "translate", "tutor", "ideas", "read"})
        self.assertEqual({k for k, v in pm.FEATURES.items() if v["engine"] == "codex"}, {"tutor_verify", "read_check"})
        self.assertNotIn("fable", small["models"])
        self.assertIn("max", big["efforts"])

    def test_missing_file_changes_nothing(self):
        self.assertEqual(pm.load(self.f), ({}, []))
        self.assertEqual(pm.read(self.f), ({}, []))

    def test_broken_file_is_not_used_at_all(self):
        for name, raw in (("빈 파일", b""), ("깨진 JSON", b"{"), ("UTF-8 아님", b"\xff\xfe"), ("배열", b"[]"),
                          ("형식 다름", {"format": "x", "features": {}}), ("features가 목록", {"format": pm.FORMAT, "features": []}),
                          ("너무 큼", b" " * (pm.MAX_BYTES + 1)), ("너무 깊음", b"[" * 100000)):
            with self.subTest(name):
                put(self.f, raw)
                with self.assertRaises(pm.Broken):
                    pm.load(self.f)
                prefs, warns = pm.read(self.f)
                self.assertEqual(prefs, {})
                self.assertEqual(len(warns), 1)
                self.assertIn("기본값", warns[0])

    def test_links_are_refused(self):
        put(self.f, PAGE)
        outside = self.root / "outside.json"
        put(outside, PAGE)
        self.f.unlink()
        try:
            self.f.symlink_to(outside)
        except OSError:
            self.skipTest("심볼릭 링크를 만들 수 없음")
        with self.assertRaises(pm.Broken):
            pm.load(self.f)
        self.f.unlink()
        self.f.parent.rmdir()
        real = self.root / "real"
        put(real / "models.json", PAGE)
        self.f.parent.symlink_to(real, target_is_directory=True)
        with self.assertRaises(pm.Broken):
            pm.load(self.f)

    def test_out_of_list_field_only_falls_back(self):
        put(self.f, {"format": pm.FORMAT, "features": {"tutor": {"model": "fable", "effort": "high"}, "ideas": {"effort": "max"},
                                                       "read": "sonnet", "engine_swap": {"model": "opus"},
                                                       "read_check": {"model": "gpt-6.2-astra", "effort": 3}}})
        prefs, warns = pm.load(self.f)
        self.assertEqual(prefs, {"tutor": {"engine": None, "model": None, "effort": "high"}, "ideas": {"engine": None, "model": None, "effort": None},
                                 "read_check": {"engine": None, "model": "gpt-6.2-astra", "effort": None}})
        self.assertEqual(len(warns), 5, warns)

    def test_check_is_strict(self):
        self.assertEqual(pm.check({"tutor": {"model": "haiku", "effort": None}, "explain": {"model": None, "effort": None}}),
                         {"tutor": {"engine": None, "model": "haiku", "effort": None}})
        for bad in ({"tutor": {"model": "fable"}}, {"ideas": {"effort": "max"}}, {"read_check": {"effort": "max"}},
                    {"read_check": {"model": "claude-opus"}}, {"tutor_verify": {"effort": "ultra"}}, {"nope": {"model": "opus"}},
                    {"explain": {"model": "opus", "engine": "codex"}}, {"explain": "opus"}, {"explain": {"model": " opus"}},
                    {"explain": {"model": ["opus"]}}, []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pm.check(bad)

    def test_pick_marks_the_source(self):
        d = {"claude": ("opus", None), "codex": ("gpt-6.1-sol", "high")}
        prefs = {"read": {"engine": None, "model": None, "effort": "high"}}
        self.assertEqual(pm.pick(prefs, "read", d), ("claude", "opus", "high", {"engine": "default", "model": "default", "effort": "page"}))
        self.assertEqual(pm.pick({}, "read_check", d), ("codex", "gpt-6.1-sol", "high", {"engine": "default", "model": "default", "effort": "default"}))
        self.assertEqual(pm.pick({"read": {"engine": "codex", "model": None, "effort": None}}, "read", d),
                         ("codex", "gpt-6.1-sol", "high", {"engine": "page", "model": "default", "effort": "default"}))


class Resolve(unittest.TestCase):
    """main → run을 만들 때 받은 args(명령마다 우선순위)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f = Path(tmp.name) / "settings" / "models.json"
        self.seen = []
        keep = lambda target, args, *a, **k: self.seen.append(args) or "run"     # noqa: E731
        for k, v in (("MODEL_PREFS", self.f), ("start_read", keep), ("start_verify", keep), ("start_explain", keep),
                     ("start_translate", keep), ("execute", lambda run: 0)):
            p = mock.patch.object(pr, k, v)
            p.start()
            self.addCleanup(p.stop)

    def resolve(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(pr.main(list(argv)), 0)
        return self.seen[-1], err.getvalue()

    def models(self, a):
        """→ (작성 모델, 작성 강도, 검증 모델, 검증 강도). 검증자가 없는 명령은 뒤 둘이 None."""
        c = a.check or {}
        return (a.write["model"], a.write["effort"], c.get("model"), c.get("effort"))

    def test_no_file_is_settings_yaml_and_no_effort(self):
        S = pr.SETTINGS
        a, err = self.resolve("read", "toy")
        self.assertEqual(self.models(a), (S["claude_model"], None, S["codex_model"], S["codex_effort"]))
        self.assertEqual(a.model_source, {"write": {"engine": "default", "model": "default", "effort": "default"},
                                          "check": {"engine": "default", "model": "default", "effort": "default"}})
        self.assertEqual((a.write["engine"], a.check["engine"]), ("claude", "codex"))
        self.assertEqual((err, a.model_warnings), ("", []))
        self.assertEqual(self.models(self.resolve("explain", "toy")[0])[:2], (S["claude_model"], None))

    def test_read_without_args_uses_the_page(self):
        put(self.f, PAGE)
        for cmd in ("read", "verify"):
            a, err = self.resolve(cmd, "toy")
            self.assertEqual(self.models(a), ("sonnet", "high", "gpt-6.2-sol", "xhigh"), cmd)
            self.assertEqual(a.model_source["check"], {"engine": "default", "model": "page", "effort": "page"})
        self.assertEqual(self.models(self.resolve("explain", "toy")[0])[:2], ("fable", "max"))
        self.assertEqual(self.models(self.resolve("translate", "toy")[0])[:2], ("haiku", "low"))

    def test_explicit_args_win(self):
        put(self.f, PAGE)
        a, _ = self.resolve("read", "toy", "--claude-model", "opus", "--claude-effort", "low", "--codex-model", "gpt-6-luna",
                            "--codex-effort", "medium")
        self.assertEqual(self.models(a), ("opus", "low", "gpt-6-luna", "medium"))
        self.assertEqual(a.model_source, {"write": {"engine": "cli", "model": "cli", "effort": "cli"}, "check": {"engine": "cli", "model": "cli", "effort": "cli"}})
        a, _ = self.resolve("explain", "toy", "--claude-model", "sonnet")
        self.assertEqual((a.write["model"], a.write["effort"], a.model_source["write"]), ("sonnet", "max", {"engine": "cli", "model": "cli", "effort": "page"}))
        a, _ = self.resolve("explain", "toy", "--claude-model", "opus", "--model-source", "page")   # 웹 작업이 화면 값을 넘긴 경우
        self.assertEqual(a.model_source["write"], {"engine": "page", "model": "page", "effort": "page"})

    def test_models_outside_the_row_are_refused_before_any_call(self):
        """Codex 검토 R1: 명시 인자도 그 줄의 목록이나 settings.yaml의 그 엔진 기본값만(입력 오류, 모델을 부르지 않음)."""
        put(self.f, PAGE)
        for argv in (["read", "toy", "--claude-model", "invented-model", "--codex-model", "opus"], ["read", "toy", "--claude-model", "invented-model"],
                     ["read", "toy", "--codex-model", "opus"], ["verify", "n.md", "--claude-model", "gpt-6.2-sol"],
                     ["explain", "toy", "--claude-model", "gpt-6.2-sol"], ["translate", "toy", "--claude-model", "claude-opus-5-5"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                pr.main(argv)
            self.assertIn("고를 수 없다", str(cm.exception.code))
            self.assertIn("settings.yaml", str(cm.exception.code))
        self.assertEqual(self.seen, [])

    def test_settings_yaml_full_name_still_works(self):
        """settings.yaml 기본값이 전체 이름이어도 '기본값 따름'·파일 없음·그 값을 직접 준 경우가 지금처럼 돈다."""
        with mock.patch.dict(pr.DEFAULTS, {"claude_model": "claude-opus-5-5", "codex_model": "gpt-6.1-sol-2026"}):
            a, err = self.resolve("read", "toy")
            self.assertEqual(self.models(a)[::2], ("claude-opus-5-5", "gpt-6.1-sol-2026"))
            a, _ = self.resolve("read", "toy", "--claude-model", "claude-opus-5-5", "--codex-model", "gpt-6.1-sol-2026")
            self.assertEqual(self.models(a)[::2], ("claude-opus-5-5", "gpt-6.1-sol-2026"))
            self.assertEqual(pr.tutor_request(b'{"op":"map","model":"claude-opus-5-5"}')["model"], "claude-opus-5-5")
        self.assertEqual(err, "")

    def test_weekly_prepare_args_keep_curriculum_model_and_take_page_effort_and_codex(self):
        """주간 준비(weekly_paper.py prepare, 보호 파일)는 read <citekey> --claude-model <커리큘럼 모델>만 넘긴다(test_weekly_paper가 고정)."""
        put(self.f, PAGE)
        a, _ = self.resolve("read", "toyA", "--claude-model", "opus")
        self.assertEqual(self.models(a), ("opus", "high", "gpt-6.2-sol", "xhigh"))
        self.assertEqual(a.model_source, {"write": {"engine": "cli", "model": "cli", "effort": "page"}, "check": {"engine": "cli", "model": "page", "effort": "page"}})

    def test_broken_file_uses_defaults_and_says_so(self):
        put(self.f, b"{not json")
        a, err = self.resolve("read", "toy")
        self.assertEqual(self.models(a), (pr.SETTINGS["claude_model"], None, pr.SETTINGS["codex_model"], pr.SETTINGS["codex_effort"]))
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("기본값", err)
        self.assertEqual(len(a.model_warnings), 1)

    def test_bad_args_stop_before_any_model_call(self):
        for argv in (["read", "toy", "--claude-model=--foo"], ["read", "toy", "--claude-effort", "ultra"],
                     ["read", "toy", "--codex-effort", "max"], ["read", "toy", "--codex-model", "a b"],
                     ["explain", "toy", "--claude-model", "x;rm"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                pr.main(argv)
            self.assertEqual(cm.exception.code, 2)
        self.assertEqual(self.seen, [])


class CallArgv(unittest.TestCase):
    """call_claude·call_claude_bounded가 만드는 argv(가짜 하위 프로세스)."""
    OUT = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok", "session_id": "s",
                      "modelUsage": {}, "total_cost_usd": 0, "usage": {}, "duration_ms": 1, "num_turns": 1})
    BEFORE = ["claude", "-p", "--safe-mode", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
              "--disable-slash-commands", "--output-format", "json", "--model", "opus"]     # 이 기능 전과 글자 그대로 같은 argv

    def run_both(self, **kw):
        seen = []
        fake = lambda argv, *a: seen.append(argv) or (0, self.OUT, "")                    # noqa: E731
        with mock.patch.dict(pr.SETTINGS, {"claude_command": "claude"}), mock.patch.object(pr, "run_cmd", fake), \
                mock.patch.object(pr, "run_cmd_bounded", fake):
            pr.call_claude("p", ".", "l.log", "opus", 10, **kw)
            pr.call_claude_bounded("p", ".", "l.log", "opus", 10, **kw)
        return seen

    def test_no_effort_argv_is_unchanged(self):
        self.assertEqual(self.run_both(), [self.BEFORE, self.BEFORE])
        self.assertEqual(self.run_both(effort=None), [self.BEFORE, self.BEFORE])

    def test_effort_added_only_when_chosen(self):
        self.assertEqual(self.run_both(effort="max"), [self.BEFORE + ["--effort", "max"]] * 2)

    def test_model_unavailable_points_to_the_settings_page(self):
        e = pr.call_error("claude rc=1, model fable not found", "claude", "fable")
        self.assertEqual(e.code, "model_unavailable")
        self.assertIn("/settings", e.detail)
        self.assertIn("기본값 따름", e.detail)


class ReadArgv(unittest.TestCase):
    """독해 흐름 전체를 가짜 CLI(run_cmd)로: 엔진을 고르지 않으면(파일 없음·모델·강도만·명시 인자) 작성 claude, 검증 codex.
    고른 값·출처가 state·report.md에 남고 이어 하기는 처음 값. 엔진을 바꾼 흐름은 test_engine_select."""

    def setUp(self):
        tpr.PaperRunTest.setUp(self)                         # 임시 기록 폴더·PDF·가짜 모델(Models)
        self.addCleanup(self.tmp.cleanup)
        self.f = Path(self.tmp.name) / "web" / "settings" / "models.json"
        self.argvs = []
        for k, v in (("call_claude", tpr.REAL_CALL_CLAUDE), ("call_codex", tpr.REAL_CALL_CODEX), ("run_cmd", self.fake_cli),
                     ("MODEL_PREFS", self.f)):
            p = mock.patch.object(pr, k, v)
            p.start()
            self.addCleanup(p.stop)

    def fake_cli(self, argv, cwd, stdin_text, log_path, timeout):
        """claude·codex 자리의 가짜 실행 파일: 받은 argv를 적고 Models(test_paper_run)의 답을 CLI 출력 모양으로 돌려준다."""
        self.argvs.append((Path(log_path).name, list(argv)))
        if argv[0] == pr.SETTINGS["claude_command"]:
            meta = self.models.claude(stdin_text, cwd, log_path, argv[argv.index("--model") + 1], timeout)
            return 0, json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": meta["text"], "session_id": "s",
                                  "modelUsage": {"fake-model": {"inputTokens": 1, "outputTokens": 1}}, "total_cost_usd": 0,
                                  "usage": {}, "duration_ms": 1, "num_turns": 1, "safety_stops": meta["safety_stops"],
                                  "permission_denials": []}), ""
        self.assertEqual(argv[0], pr.SETTINGS["codex_command"])
        meta = self.models.codex(argv[argv.index("-C") + 1], argv[-1], stdin_text, None, argv[argv.index("-o") + 1], log_path,
                                 argv[argv.index("-m") + 1], None, timeout)
        log = "".join(f"exec\n{c['command']} in {c['cwd']}\n" for c in meta["commands"])
        return 0, "", f"model: {argv[argv.index('-m') + 1]}\nsandbox: read-only\n{log}tokens used\n1\n"

    def write_stage(self):
        return [a for name, a in self.argvs if not name.startswith("codex")]

    def check_stage(self):
        return [a for name, a in self.argvs if name.startswith("codex")]

    def test_engines_stay_fixed_under_every_setting(self):
        S = pr.SETTINGS
        cases = ((None, (), (S["claude_model"], None, S["codex_model"], S["codex_effort"])),
                 (PAGE, (), ("sonnet", "high", "gpt-6.2-sol", "xhigh")),
                 (PAGE, ("--claude-model", "haiku", "--claude-effort", "low", "--codex-model", "gpt-6-luna", "--codex-effort", "low"),
                  ("haiku", "low", "gpt-6-luna", "low")))
        runs, outs = self.runs, self.out
        for i, (prefs, extra, (cm, ce, xm, xe)) in enumerate(cases):
            self.runs, self.out = runs / str(i), outs / str(i)                 # run-id는 초 단위라 같은 초에 두 번 만들 수 없다
            with self.subTest(prefs=bool(prefs), extra=extra), mock.patch.object(pr, "RUNS", self.runs), mock.patch.object(pr, "OUT_RUNS", self.out):
                if prefs:
                    put(self.f, prefs)
                self.argvs.clear()
                self.models.calls.clear()
                code, out = self.main("read", tpr.CK, *extra)
                self.assertEqual(code, 0, out)
                self.assertEqual(self.models.calls, ["stage1", "read", "stage2", "spin"])
                writes, checks = self.write_stage(), self.check_stage()
                self.assertEqual(len(writes) + len(checks), len(self.argvs))
                self.assertTrue(writes and checks)
                self.assertTrue(all(a[0] == S["claude_command"] for a in writes), writes)      # spin 검토까지 작성 엔진
                self.assertTrue(all(a[0] == S["codex_command"] for a in checks), checks)
                for a in writes:
                    self.assertEqual(a[a.index("--model") + 1], cm)
                    self.assertEqual(a[a.index("--effort") + 1] if "--effort" in a else None, ce)
                for a in checks:
                    self.assertEqual(a[a.index("-m") + 1], xm)
                    self.assertIn(pr.codex_opt("model_reasoning_effort", xe)[1], a)
                st = self.state(out["run_id"])
                self.assertEqual((st["models"]["write"]["engine"], st["models"]["write"]["model"], st["models"]["write"]["effort"],
                                  st["models"]["check"]["engine"], st["models"]["check"]["model"], st["models"]["check"]["effort"]),
                                 ("claude", cm, ce, "codex", xm, xe))
                report = Path(out["report"]).read_text("utf-8")
                self.assertIn(f"강도 {ce or '기본'}", report)
                self.assertIn("출처 모델", report)

    def test_broken_file_is_recorded_in_state_report_and_stdout(self):
        put(self.f, b"[]")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = self.main("read", tpr.CK)
        self.assertEqual(code, 0)
        self.assertIn("기본값", err.getvalue())
        st = self.state(out["run_id"])
        self.assertEqual(len(st["model_warnings"]), 1)
        self.assertEqual(out["model_warnings"], st["model_warnings"])
        self.assertEqual(st["models"]["write"]["source"], {"engine": "default", "model": "default", "effort": "default"})
        self.assertIn("모델 설정 경고", Path(out["report"]).read_text("utf-8"))
        self.assertTrue(all("--effort" not in a for a in self.write_stage()))

    def test_resume_keeps_the_first_values(self):
        put(self.f, PAGE)
        self.models.fail_on = ("stage2", pr.StageError("model_call_failed", "가짜 실패"))
        code, out = self.main("read", tpr.CK)
        self.assertEqual(code, 2)
        put(self.f, {"format": pm.FORMAT, "features": {"read": {"model": "opus", "effort": "low"},
                                                       "read_check": {"model": "gpt-6-luna", "effort": "low"}}})
        self.models.fail_on = None
        self.argvs.clear()
        code, res = self.main("resume", out["run_id"])
        self.assertEqual(code, 0, res)
        self.assertTrue(self.argvs)
        for a in self.write_stage():
            self.assertEqual((a[a.index("--model") + 1], a[a.index("--effort") + 1]), ("sonnet", "high"))
        for a in self.check_stage():
            self.assertEqual(a[a.index("-m") + 1], "gpt-6.2-sol")

    main = tpr.PaperRunTest.main
    state = tpr.PaperRunTest.state


class ExplainTranslateEffort(unittest.TestCase):
    """해설·번역도 화면 값의 강도를 넘긴다(고르지 않으면 강도 인자 자체가 없다)."""

    def capture(self, name, fake):
        seen = []

        def wrapped(*a, **k):
            seen.append(k.get("effort"))
            return fake(*a, **{x: y for x, y in k.items() if x != "effort"})
        p = mock.patch.object(pr, name, wrapped)
        p.start()
        self.addCleanup(p.stop)
        return seen

    def prefs(self, data=None):
        f = Path(self.tmp.name) / "web" / "settings" / "models.json"
        if data:
            put(f, data)
        p = mock.patch.object(pr, "MODEL_PREFS", f)
        p.start()
        self.addCleanup(p.stop)

    def test_explain(self):
        for data, want in ((None, [None]), (PAGE, ["max"])):
            with self.subTest(page=bool(data)):
                tec.ExplainRunTest.setUp(self)
                self.addCleanup(self.tmp.cleanup)
                self.prefs(data)
                self.fake.outputs = ["```markdown\n" + tec.GOOD + "```"]
                seen = self.capture("call_claude", self.fake)
                code, out = tec.ExplainRunTest.main(self, "explain", tec.CK, "--no-export")
                self.assertEqual((code, seen), (0, want), out)
                st = tec.ExplainRunTest.state(self, out["run_id"])
                self.assertEqual(st["models"]["write"]["model"], "fable" if data else pr.SETTINGS["claude_model"])

    def test_translate(self):
        for data, want in ((None, None), (PAGE, "low")):
            with self.subTest(page=bool(data)):
                ttr.TranslateRunTest.setUp(self)
                self.addCleanup(self.tmp.cleanup)
                self.prefs(data)
                seen = self.capture("call_claude_bounded", self.fake)
                code, out = ttr.TranslateRunTest.main(self, "translate", ttr.CK, "--chunk-pages", "1")
                self.assertEqual(code, 0, out)
                self.assertTrue(seen)
                self.assertEqual(set(seen), {want})


class RequestEffort(unittest.TestCase):
    """아이디어·읽은 논문·튜터 요청 JSON의 effort: 그 기능 목록만, 없으면 칸 자체가 없다(지금과 같은 호출)."""

    def test_lists(self):
        self.assertEqual(pr.request_effort({}, "ideas", "claude"), {})
        self.assertEqual(pr.request_effort({"effort": "high"}, "tutor", "claude"), {"effort": "high"})
        self.assertEqual(pr.request_effort({"effort": "xhigh"}, "tutor", "codex"), {"effort": "xhigh"})   # Codex 목록은 xhigh까지
        for engine, bad in (("claude", "xhigh"), ("claude", "max"), ("claude", 3), ("claude", ""), ("claude", ["high"]),
                            ("codex", "max"), ("codex", None)):                                       # Codex는 강도가 꼭 있어야 한다
            with self.subTest(engine=engine, bad=bad), self.assertRaises(pr.AskError) as cm:
                pr.request_effort({"effort": bad}, "tutor", engine)
            self.assertEqual(cm.exception.code, "input")

    def test_ask_engine_passes_effort_only_when_set(self):
        seen = []

        def fake(*a, **k):
            seen.append(k.get("effort", "없음"))
            return {"text": "t", "safety_stops": 0}
        with mock.patch.object(pr, "call_claude_bounded", fake), tempfile.TemporaryDirectory() as d:
            for a in ({"engine": "claude", "model": "opus"}, {"engine": "claude", "model": "opus", "effort": None},
                      {"engine": "claude", "model": "opus", "effort": "high"}):
                pr._ask_engine({"assistant": a}, "p", "n", d, d, 10)
        self.assertEqual(seen, ["없음", "없음", "high"])

    def test_request_models_follow_the_row(self):
        """Codex 검토 R1: 튜터·아이디어 요청 JSON의 model도 그 줄 목록(+ settings.yaml 기본값)만. fable은 튜터·아이디어에 없다."""
        for raw in (b'{"op":"map","model":"fable"}', b'{"op":"map","model":"invented-model"}', b'{"op":"map","model":"gpt-6.2-sol"}',
                    b'{"op":"verify","model":"opus","effort":"low","items":[]}',
                    b'{"papers":[{"citekey":"toy"}],"model":"fable"}', b'{"papers":[{"citekey":"toy"}],"model":"invented-model"}'):
            fn = pr.ideas_request if b"papers" in raw else pr.tutor_request
            with self.subTest(raw=raw), self.assertRaises(pr.AskError) as cm:
                fn(raw)
            self.assertEqual(cm.exception.code, "input")
            self.assertIn("model", str(cm.exception))
        self.assertEqual(pr.tutor_request(b'{"op":"map","model":"haiku"}')["model"], "haiku")
        self.assertEqual(pr.ideas_request(b'{"papers":[{"citekey":"toy"}],"model":"sonnet"}')["model"], "sonnet")

    def test_source_does_not_reach_the_note(self):
        """강도는 해설 노트 형식(explain_check 계약)에 넣지 않는다: paper_run 해설 노트 머리에 effort 칸이 없다."""
        self.assertIsNone(re.search(r"^effort:", tec.GOOD, re.M))


if __name__ == "__main__":
    unittest.main()
