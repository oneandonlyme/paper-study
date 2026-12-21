"""설정 화면의 엔진 고르기(claude↔codex, 7줄): 판 2 파일, 작성자·검증자 분리 거절, 주간 준비 고정, 엔진별 호출 경로.

진짜 claude·codex는 부르지 않는다. 하위 프로세스 자리(run_cmd·run_cmd_bounded)를 가짜 CLI로 바꿔 실제로 만든 argv와 흐름을 본다.
"""
import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import paper_models as pm
import paper_run as pr
import test_explain_check as tec
import test_model_prefs as tmp_
import test_paper_run as tpr
import test_translate as ttr
import test_ideas as tid
import test_tutor as ttu
import test_ask as tas

put = tmp_.put
V1 = "paper-model-settings/1"


def codex_cli(reply, seen):
    """call_codex_bounded 자리의 가짜 codex(run_cmd_bounded): 경계값 줄 앞의 프롬프트를 reply에 주고 답을 -o 파일에 쓴다.
    stderr는 실제 codex처럼 머리·프롬프트 되풀이·tokens used. fake.commands가 있으면 exec 줄을 더한다(도구 사용 시험)."""
    def fake(argv, cwd, stdin_text, log_path, timeout, max_out, max_err):
        seen.append({"argv": list(argv), "prompt": stdin_text, "max_err": max_err, "cwd": cwd})
        prompt = re.sub(r"\n\n<<<프롬프트 끝 [0-9a-f]+>>>\n$", "", stdin_text)
        Path(argv[argv.index("-o") + 1]).write_bytes(reply(prompt).encode("utf-8"))      # 텍스트 모드면 Windows에서 \n이 \r\n이 된다
        ran = "".join(f"exec\n{c} in {cwd}\n" for c in getattr(fake, "commands", ()))
        return 0, "", f"model: {argv[argv.index('-m') + 1]}\nsandbox: read-only\nuser\n{stdin_text}\n{ran}codex\n…\ntokens used\n1,234\n"
    return fake


# 07be1ec(엔진 선택 전) 템플릿 바이트의 SHA-256. 기본 경로는 이 바이트 그대로 보낸다(Codex 검토 M1). 템플릿을 일부러 바꾸면 여기도 고친다.
BASE_TEMPLATES = {
    "pass1.md": "d09b8d0a7c146d0c6a4dc3a27eeec559f0ed0d3d0b3df405458086cc3c327421",
    "pass2-reader.md": "29b95bc8b8085ff3be5e5459092c1baf79932d2b2e449f0d656232929db007ae",
    "spin-check.md": "e87b0b6525f07d8e42ed0c9b9d8fa9023167170541c208f61492fc954a77bcd1",
    "spin-recheck.md": "0b767fbd91199ecae6b6fe99e80dec4dadc57c509bdc8ecefd0bc6d4318254a6",
    "verifier.md": "246cde6072a7cf0eb634dee0671e892eb18c33faf6d004d9bd57b79bca10eb82",
}
# 07be1ec의 STAGE1_WINDOWS_NOTE(Windows 1단계 stdin 끝에 붙던 절, 98afcb1부터) 글자의 SHA-256
STAGE1_WINDOWS_NOTE_SHA = "4412ab21e74157644606480aa041153a9decfe79e711c68cd40a7d94e4c0b3dc"


class WindowsView:
    """paper_run이 보는 플랫폼만 Windows로(paper_os 자체 동작은 진짜 그대로). Windows CI에서만 드러나던 분기를 macOS·Linux에서도 본다(#102)."""
    IS_WINDOWS, real = True, pr.paper_os

    def __getattr__(self, name):
        return getattr(self.real, name)


def platforms():
    """(이름, 패치): 이 컴퓨터 그대로 + paper_run만 Windows로 본 것."""
    return (("this-os", contextlib.nullcontext()), ("windows-view", mock.patch.object(pr, "paper_os", WindowsView())))


class DefaultPromptBytes(unittest.TestCase):
    """Codex 검토 M1: 엔진을 고르지 않은 기본 경로(Claude 작성·Codex 검증)는 07be1ec 템플릿 그대로의 stdin을 보낸다.
    stage1·stage2(Codex)는 verifier.md 바이트 그대로, read·spin(Claude)은 템플릿 + 입력 값(fill, 이 기능에서 바꾸지 않음)."""
    setUp, main = tmp_.ReadArgv.setUp, tmp_.ReadArgv.main

    def fake_cli(self, argv, cwd, stdin_text, log_path, timeout):
        res = tmp_.ReadArgv.fake_cli(self, argv, cwd, stdin_text, log_path, timeout)
        self.stdins = getattr(self, "stdins", []) + [(self.models.calls[-1], stdin_text)]
        return res

    def test_templates_are_07be1ec_bytes(self):
        for name, digest in BASE_TEMPLATES.items():
            with self.subTest(name=name):
                self.assertEqual(pr.sha(pr.PROMPTS / name), digest)

    def test_default_read_stdin_is_template_bytes(self):
        self.check_default_stdins(pr.paper_os.IS_WINDOWS)

    def test_default_read_stdin_on_windows_adds_only_the_07be1ec_stage1_note(self):
        """Windows 1단계는 07be1ec 때처럼 템플릿 + 같은 Windows 절, 2단계는 템플릿 그대로(#102 Windows CI)."""
        self.assertEqual(pr.sha_text(pr.STAGE1_WINDOWS_NOTE), STAGE1_WINDOWS_NOTE_SHA)
        self.models.stage1_commands = ["Get-Content -Encoding utf8 -LiteralPath pages.txt"]      # Windows 1단계 읽기 꼴
        with platforms()[1][1]:
            self.check_default_stdins(True)

    def check_default_stdins(self, windows):
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, self.models.calls), (0, ["stage1", "read", "stage2", "spin"]), out)
        tpl = {n: (pr.PROMPTS / n).read_text("utf-8") for n in BASE_TEMPLATES}
        head = "\n\n---\n\n# 입력 값 (scripts/paper_run.py가 채움. 위 \"입력\"의 {…} 자리다)\n\n"
        for stage, text in self.stdins:
            with self.subTest(stage=stage):
                if stage in ("stage1", "stage2"):                    # Windows는 1단계 끝에 "## Windows에서 지킬 것" 절이 붙는다(그 밖은 같은 바이트)
                    win = pr.STAGE1_WINDOWS_NOTE if windows and stage == "stage1" else ""
                    self.assertEqual(text, tpl["verifier.md"] + win)
                else:
                    want = tpl["pass2-reader.md" if stage == "read" else "spin-check.md"].rstrip() + head
                    self.assertEqual(text[:len(want)], want)
                    self.assertNotIn("Codex 세션", text)
        self.assertEqual([s for s, _ in self.stdins], ["stage1", "read", "stage2", "spin"])

    def test_heads_change_only_on_the_new_engine_paths(self):
        run = mock.Mock()
        for engine, want in (("claude", "새 Claude 세션"), ("codex", "새 Codex 세션(읽기 전용 샌드박스, 셸·도구 끔)")):
            run.role.return_value = {"engine": engine}
            for name in ("pass1.md", "pass2-reader.md", "spin-check.md", "spin-recheck.md"):
                with self.subTest(engine=engine, name=name):
                    text = (pr.PROMPTS / name).read_text("utf-8")
                    got = pr.writer_head(run, text)
                    self.assertEqual(got.splitlines()[2].count(want), 1)
                    self.assertEqual(got.splitlines()[3:], text.splitlines()[3:])     # 머리 줄 밖은 그대로
                    if engine == "claude":
                        self.assertEqual(got, text)
        v = (pr.PROMPTS / "verifier.md").read_text("utf-8")
        self.assertIn("검증 줄을 Claude로 고르면", pr.swap_head(v, *pr.CLAUDE_CHECK_HEAD))
        with self.assertRaises(pr.StageError):
            pr.swap_head("머리 없음", *pr.CODEX_WRITER_HEAD)


class EngineFallbackWarning(unittest.TestCase):
    """Codex 검토 M3(기각, #94 결정대로 대체): 파일의 목록 밖 엔진은 그 칸만 기본값이고, 경고는 표준 오류만이 아니라
    state model_warnings와 report.md에도 남는다(주간 준비 고정 경고와 같은 자리). 짝 검사는 대체한 뒤의 값으로 한다."""
    setUp, main, fake_cli, state = tmp_.ReadArgv.setUp, tmp_.ReadArgv.main, tmp_.ReadArgv.fake_cli, tmp_.ReadArgv.state

    def test_bad_engine_in_file_falls_back_with_state_and_report_warning(self):
        put(self.f, {"format": pm.FORMAT, "features": {"read": {"engine": "--bad\nユニコード"}}})
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = self.main("read", tpr.CK)
        self.assertEqual(code, 0, out)
        want = "read.engine: 목록 밖 값이라 기본값을 씀"
        st = self.state(out["run_id"])
        self.assertEqual((st["models"]["write"]["engine"], st["models"]["check"]["engine"]), ("claude", "codex"))
        self.assertIn(want, st["model_warnings"])
        self.assertIn(want, err.getvalue())
        self.assertIn(f"| 모델 설정 경고 | {want}", Path(out["report"]).read_text("utf-8"))
        self.assertTrue(all("--bad" not in a for _, argv in self.argvs for a in argv))      # 받은 글자는 argv로 가지 않는다


class FileV2(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.f = Path(tmp.name) / "settings" / "models.json"

    def test_v1_file_keeps_the_default_engine(self):
        put(self.f, {"format": V1, "features": {"read": {"engine": "codex", "model": "sonnet"}, "tutor_verify": {"model": "gpt-6.2-sol"}}})
        prefs, warns = pm.load(self.f)
        self.assertEqual(prefs, {"read": {"engine": None, "model": "sonnet", "effort": None},
                                 "tutor_verify": {"engine": None, "model": "gpt-6.2-sol", "effort": None}})
        self.assertEqual(warns, [])

    def test_engine_then_lists_of_that_engine(self):
        put(self.f, {"format": pm.FORMAT, "features": {
            "tutor": {"engine": "codex", "model": "gpt-6.2-sol", "effort": "xhigh"},          # Codex 목록이라 xhigh 받음
            "ideas": {"engine": "codex", "model": "opus"},                                     # Claude 모델은 Codex 줄에서 목록 밖
            "explain": {"engine": "gemini", "model": "opus"},                                  # 모르는 엔진 → 기본(Claude) + 경고
            "tutor_verify": {"engine": "claude", "model": "fable"}}})                          # 튜터 검증 Claude 목록에 fable 없음
        prefs, warns = pm.load(self.f)
        self.assertEqual(prefs["tutor"], {"engine": "codex", "model": "gpt-6.2-sol", "effort": "xhigh"})
        self.assertEqual(prefs["ideas"], {"engine": "codex", "model": None, "effort": None})
        self.assertEqual(prefs["explain"], {"engine": None, "model": "opus", "effort": None})
        self.assertEqual(prefs["tutor_verify"], {"engine": "claude", "model": None, "effort": None})
        self.assertEqual(sorted(w.split(":")[0] for w in warns), ["explain.engine", "ideas.model", "tutor_verify.model"])

    def test_check_refuses_same_engine_pairs_after_defaults(self):
        for bad, names in (({"tutor_verify": {"engine": "claude"}}, "튜터·튜터 표본 검증"),         # 튜터 = 기본값 따름(Claude)
                           ({"read": {"engine": "codex"}}, "독해 작성·독해 검증"),                 # 검증 = 기본값 따름(Codex)
                           ({"tutor": {"engine": "codex", "model": "gpt-6.1-sol"},
                             "tutor_verify": {"engine": "codex", "model": "gpt-6.2-astra"}}, "튜터"),   # 모델이 달라도 같은 엔진
                           ({"read": {"engine": "claude", "model": "opus"}, "read_check": {"engine": "claude", "model": "haiku"}}, "독해")):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                pm.check(bad)
            self.assertIn(names, str(cm.exception))
            self.assertIn("같은 엔진", str(cm.exception))
        ok = pm.check({"read": {"engine": "codex"}, "read_check": {"engine": "claude", "model": "opus", "effort": "xhigh"},
                       "tutor": {"engine": "codex", "effort": "medium"}, "tutor_verify": {"engine": "claude"}})
        self.assertEqual((ok["read"]["engine"], ok["read_check"]["model"], ok["tutor_verify"]["engine"]), ("codex", "opus", "claude"))
        self.assertIsNone(pm.pair_problem({"tutor": "claude"}))                       # 짝 한쪽만이면 보지 않는다

    def test_check_refuses_values_outside_the_chosen_engine(self):
        for bad in ({"tutor": {"engine": "codex", "effort": "max"}}, {"tutor": {"engine": "codex", "model": "opus"}},
                    {"explain": {"engine": "codex", "model": "fable"}}, {"tutor_verify": {"engine": "claude", "effort": "xhigh"}},
                    {"explain": {"engine": "gemini"}}, {"explain": {"engine": "Claude"}}, {"explain": {"engine": ["codex"]}},
                    {"read": {"engine": "codex"}, "read_check": {"engine": "claude", "model": "fable"}},       # Codex 검토 M2: 검증 줄에 fable·max 없음
                    {"read": {"engine": "codex"}, "read_check": {"engine": "claude", "effort": "max"}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pm.check(bad)


class Resolve(unittest.TestCase):
    """main → args.write·args.check(엔진·모델·강도). 준비는 test_model_prefs.Resolve와 같다(그 시험은 다시 돌리지 않음)."""
    setUp, resolve, models = tmp_.Resolve.setUp, tmp_.Resolve.resolve, tmp_.Resolve.models

    def engines(self, a):
        return a.write["engine"], (a.check or {}).get("engine")

    def test_page_engines_codex_writer_claude_checker(self):
        S = pr.SETTINGS
        put(self.f, {"format": pm.FORMAT, "features": {"read": {"engine": "codex"}, "read_check": {"engine": "claude", "effort": "high"}}})
        a, err = self.resolve("read", "toy")
        self.assertEqual(self.engines(a), ("codex", "claude"))
        self.assertEqual(self.models(a), (S["codex_model"], S["codex_effort"], S["claude_model"], "high"))
        self.assertEqual((err, a.model_warnings), ("", []))
        self.assertEqual(a.model_source["write"]["engine"], "page")

    def test_same_engine_file_is_refused_before_any_call(self):
        """손으로 고친 파일(저장 검사를 거치지 않음): '기본값 따름'을 푼 뒤 같은 엔진이면 run을 만들기 전에 거절."""
        for features in ({"read": {"engine": "codex"}}, {"read_check": {"engine": "claude"}},
                         {"read": {"engine": "codex", "model": "gpt-6.1-sol"}, "read_check": {"engine": "codex", "model": "gpt-6-luna"}}):
            put(self.f, {"format": pm.FORMAT, "features": features})
            for cmd in ("read", "verify"):
                with self.subTest(features=features, cmd=cmd), contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit) as cm:
                    pr.main([cmd, "toy"])
                self.assertIn("같은 엔진", str(cm.exception.code))
                self.assertIn("모델을 부르지 않았다", str(cm.exception.code))
        self.assertEqual(self.seen, [])

    def test_weekly_claude_model_pins_claude_writer_and_codex_checker(self):
        """주간 준비(read <ck> --claude-model <커리큘럼>, 보호 파일): 화면이 Codex 작성·Claude 검증이어도 고정하고 경고를 남긴다."""
        S = pr.SETTINGS
        put(self.f, {"format": pm.FORMAT, "features": {"read": {"engine": "codex", "model": "gpt-6.2-sol", "effort": "low"},
                                                       "read_check": {"engine": "claude", "model": "opus", "effort": "xhigh"}}})
        a, err = self.resolve("read", "toyA", "--claude-model", "opus")
        self.assertEqual(self.engines(a), ("claude", "codex"))
        self.assertEqual(self.models(a), ("opus", None, S["codex_model"], S["codex_effort"]))   # 다른 엔진의 화면 값은 쓰지 않음
        self.assertEqual(len(a.model_warnings), 2)
        self.assertTrue(all("고정" in w for w in a.model_warnings), a.model_warnings)
        self.assertEqual(len(err.strip().splitlines()), 2)
        self.assertEqual(a.model_source["write"], {"engine": "cli", "model": "cli", "effort": "default"})

    def test_explain_translate_engine_rules(self):
        S = pr.SETTINGS
        put(self.f, {"format": pm.FORMAT, "features": {"explain": {"engine": "codex", "model": "gpt-6.2-astra"}}})
        a, _ = self.resolve("explain", "toy")
        self.assertEqual((a.write, a.check), ({"engine": "codex", "model": "gpt-6.2-astra", "effort": S["codex_effort"]}, None))
        a, err = self.resolve("explain", "toy", "--engine", "claude")          # 명시한 엔진: 화면의 Codex 값은 쓰지 않는다
        self.assertEqual(a.write, {"engine": "claude", "model": S["claude_model"], "effort": None})
        self.assertIn("고정", err)
        a, _ = self.resolve("translate", "toy", "--codex-model", "gpt-6-luna", "--codex-effort", "low")
        self.assertEqual(a.write, {"engine": "codex", "model": "gpt-6-luna", "effort": "low"})
        for argv in (["explain", "toy", "--engine", "codex", "--claude-model", "opus"],
                     ["explain", "toy", "--claude-model", "opus", "--codex-model", "gpt-6-luna"],
                     ["translate", "toy", "--engine", "codex", "--codex-model", "opus"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                pr.main(argv)
            self.assertNotEqual(cm.exception.code, 0)
        for argv in (["explain", "toy", "--engine", "gemini"], ["explain", "toy", "--codex-effort", "max"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                pr.main(argv)
            self.assertEqual(cm.exception.code, 2)


class CodexWriterClaudeChecker(unittest.TestCase):
    """독해 흐름 전체: 작성 = Codex(call_codex_text), 검증 = Claude(도구 없음, 원문은 프롬프트 블록). 가짜 CLI.
    준비는 test_model_prefs.ReadArgv와 같다(그 시험은 다시 돌리지 않음)."""
    main, state, check_stage = tmp_.ReadArgv.main, tmp_.ReadArgv.state, tmp_.ReadArgv.check_stage
    FEATURES = {"read": {"engine": "codex", "model": "gpt-6.2-sol", "effort": "high"},
                "read_check": {"engine": "claude", "model": "sonnet", "effort": "high"}}

    def setUp(self):
        tmp_.ReadArgv.setUp(self)
        self.codex_seen = []
        p = mock.patch.object(pr, "run_cmd_bounded", codex_cli(lambda prompt: self.models.claude(prompt, None, self.tmp_log(), "m", 1)["text"],
                                                                self.codex_seen))
        p.start()
        self.addCleanup(p.stop)
        put(self.f, {"format": pm.FORMAT, "features": self.FEATURES})

    def tmp_log(self):
        return Path(self.tmp.name) / "fake-codex.log"

    def fake_cli(self, argv, cwd, stdin_text, log_path, timeout):
        """run_cmd 자리: 이 조합에서는 Claude 검증만 온다(작성은 run_cmd_bounded)."""
        self.argvs.append((Path(log_path).name, list(argv)))
        self.assertEqual(argv[0], pr.SETTINGS["claude_command"])
        self.assertTrue(stdin_text.startswith("# 독립 검증 지시문"), stdin_text[:80])
        stage = "stage1" if "- 수행 단계: [1단계]만" in stdin_text else "stage2"
        self.models.calls.append(stage)
        self.prompts = getattr(self, "prompts", []) + [stdin_text]
        if stage == "stage1":
            data = tpr.EXTRACT
        else:
            note = re.search(r"\n<note>\n(.*?)\n</note>", stdin_text, re.S).group(1)
            data = {"citekey": tpr.CK, "compared_refs": pr.note_refs(note)[0], "mismatches": list(getattr(self, "mismatches", []))}
        text = json.dumps(data)
        if getattr(self, "fence", False):                                     # 앞 글·코드 울타리(Claude는 --json-schema 없이 부른다)
            text = f"검증 결과입니다.\n```json\n{text}\n```"
        return 0, json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": text,
                              "session_id": f"v{len(self.models.calls)}", "modelUsage": {"fake-claude": {"inputTokens": 3, "outputTokens": 2}},
                              "total_cost_usd": 0.01, "usage": {}, "duration_ms": 1, "num_turns": 1, "safety_stops": 0,
                              "permission_denials": []}), ""

    def test_full_read_flow(self):
        code, out = self.main("read", tpr.CK)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.get("pipeline", out.get("status")), "verified", out)
        self.assertEqual(self.models.calls, ["stage1", "read", "stage2", "spin"])
        writes = [c["argv"] for c in self.codex_seen]
        self.assertEqual(len(writes), 2)                                      # read-r0·spin-r0
        for a in writes:
            self.assertEqual((a[0], a[a.index("-m") + 1], a[a.index("-s") + 1], a[-1]), (pr.SETTINGS["codex_command"], "gpt-6.2-sol", "read-only", "-"))
            self.assertIn(pr.codex_opt("model_reasoning_effort", "high")[1], a)
            self.assertEqual([a[i + 1] for i, x in enumerate(a) if x == "--disable"], list(pr.ASK_CODEX_DISABLE))
        for c in self.codex_seen:                                             # 프롬프트 되풀이만큼 stderr 받는 상한을 늘린다
            self.assertGreater(c["max_err"], len(c["prompt"].encode("utf-8")))
            self.assertEqual(list(Path(c["cwd"]).iterdir()), [])              # 빈 작업 폴더
        checks = self.check_stage()
        self.assertEqual(len(checks), 2)
        for a in checks:
            self.assertEqual((a[0], a[a.index("--tools") + 1], a[a.index("--model") + 1], a[a.index("--effort") + 1]),
                             (pr.SETTINGS["claude_command"], "", "sonnet", "high"))
            self.assertNotIn("--json-schema", a)
        self.assertIn("\n<pages>\n", self.prompts[0])
        self.assertNotIn("\n<note>\n", self.prompts[0])                       # 1단계는 노트를 보지 않는다
        self.assertIn("\n<schema>\n", self.prompts[0])
        self.assertIn("\n<note>\n", self.prompts[1])
        for p in self.prompts:                                                # Claude 검증 경로에만 블록 안내(M1)
            self.assertEqual(p.count("검증 줄을 Claude로 고르면"), 1)
        for c in self.codex_seen:                                             # Codex 작성 경로에만 바꾼 머리(M1)
            self.assertIn("새 Codex 세션(읽기 전용 샌드박스, 셸·도구 끔)", c["prompt"])
            self.assertNotIn("새 Claude 세션", c["prompt"])
        st = self.state(out["run_id"])
        self.assertEqual((st["models"]["write"]["engine"], st["models"]["check"]["engine"]), ("codex", "claude"))
        ind = st["independence"]
        self.assertEqual((ind["engine"], ind["writer_engine"], ind["command_rule"], ind["workdir_files"]), ("claude", "codex", "tools_none", []))
        self.assertEqual([p["block"] for p in ind["prompt_parts"]], ["pages", "schema"])
        self.assertEqual((ind["tools"]["argv"], ind["tools"]["permission_denials"]), ('--tools ""', []))
        self.assertEqual(ind["session"]["verifier_session_id"], "v1")
        report = Path(out["report"]).read_text("utf-8")
        for want in ("| Codex(작성) | gpt-6.2-sol", "| Claude(검증) | 요청 sonnet", "독립 Claude 검증", "검증 엔진 Claude(작성 codex)",
                     "1단계 프롬프트 구성"):
            self.assertIn(want, report)
        note = Path(out["note"]).read_text("utf-8")
        self.assertIn("Claude sonnet 도구 없음", note)
        usage = out["usage"] if "usage" in out else st["result"]["usage"]
        self.assertEqual((usage["codex_calls"], usage["codex_tokens"], usage["claude_calls"]), (2, 2468, 2))

    def test_codex_writer_that_runs_a_command_stops(self):
        pr.run_cmd_bounded.commands = ("cat ../../secret",)
        self.addCleanup(lambda: delattr(pr.run_cmd_bounded, "commands"))
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "tool_used"), out)
        self.assertIn("명령을 실행했다", out["failure"]["detail"])

    def test_fenced_verifier_json_is_normalized_for_evidence(self):
        """ECC 검토(python HIGH): 울타리·앞 글이 있는 Claude 답도 통과하고, evidence가 다시 읽는 raw는 순수 JSON, 원문은 .txt로 남는다."""
        self.fence = True
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out.get("pipeline", out.get("status"))), (0, "verified"), out)
        raws = sorted(Path(self.tmp.name).rglob("raw/codex-*.json"))
        self.assertEqual(len(raws), 2)
        for r in raws:
            json.loads(r.read_text("utf-8"))
            self.assertIn("```json", r.with_suffix(".txt").read_text("utf-8"))

    def out_of_schema_type(self, fence):
        """Codex 검토 H1: 필수 키·note_ref·원문 그대로의 근거를 다 채우고 type만 스키마 enum 밖(condition-mismach)이면
        형식 오류로 1회 다시 부른 뒤 invalid_output이다(verified가 되지 않는다)."""
        self.mismatches, self.fence = [{**tpr.MISMATCH, "type": "condition-mismach"}], fence
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "invalid_output"), out)
        self.assertNotEqual(out.get("status"), "verified")
        self.assertEqual(self.models.calls.count("stage2"), 2)
        self.assertIn("허용 값 밖 'condition-mismach'", out["failure"]["detail"])

    def test_out_of_schema_mismatch_type_pure_json(self):
        self.out_of_schema_type(False)

    def test_out_of_schema_mismatch_type_fenced_json(self):
        self.out_of_schema_type(True)

    def test_note_with_an_exec_code_example_reads_to_the_end(self):
        """Codex 재검토 R1 재현과 같은 입력: 정상 문헌노트 뒤에 exec 코드 예시를 덧붙인 답이 -o 파일·stdout·stderr 마지막 답 구간에
        모두 있어도 명령 0개로 읽고 read 전체가 종료 0이다."""
        base = pr.run_cmd_bounded

        def fake(argv, cwd, stdin_text, log_path, timeout, max_out, max_err):
            rc, out, err = base(argv, cwd, stdin_text, log_path, timeout, max_out, max_err)
            o = Path(argv[argv.index("-o") + 1])
            answer = o.read_text("utf-8")
            if stdin_text.startswith("# Pass2"):
                answer = answer.rstrip("\n") + "\n\n" + EXEC_EXAMPLE
                o.write_text(answer, "utf-8")
            self.assertIn("codex\n…\n", err)                                   # setUp의 가짜 꼴: 답 구간을 실제로 바꾼다
            return rc, answer, err.replace("codex\n…\n", f"codex\n{answer}\n")
        p = mock.patch.object(pr, "run_cmd_bounded", fake)
        p.start()
        self.addCleanup(p.stop)
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out.get("pipeline", out.get("status"))), (0, "verified"), out)
        self.assertEqual(self.models.calls, ["stage1", "read", "stage2", "spin"])
        st = self.state(out["run_id"])
        raws = sorted(Path(self.tmp.name).rglob("raw/read-r0*.txt"))
        self.assertTrue(raws and EXEC_EXAMPLE in raws[0].read_text("utf-8"))
        self.assertEqual(st["models"]["write"]["engine"], "codex")

    def codex_variant(self, change):
        """작성 Codex의 가짜 출력만 바꿔 다시 건다(setUp의 가짜 위에)."""
        base = pr.run_cmd_bounded

        def fake(argv, cwd, stdin_text, log_path, timeout, max_out, max_err):
            rc, out, err = base(argv, cwd, stdin_text, log_path, timeout, max_out, max_err)
            return change(argv, rc, out, err)
        p = mock.patch.object(pr, "run_cmd_bounded", fake)
        p.start()
        self.addCleanup(p.stop)

    def test_codex_writer_without_answer_stops(self):
        """ECC 검토(silent HIGH): -o 파일에 빈 답이면 형식 오류로 두 번째 시도를 쓰지 않고 model_call_failed로 멈춘다."""
        self.codex_variant(lambda a, rc, out, err: (Path(a[a.index("-o") + 1]).write_text("", "utf-8"), (rc, out, err))[1])
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "model_call_failed"), out)
        self.assertEqual(len(self.codex_seen), 1)

    def test_codex_writer_without_read_only_header_stops(self):
        """ECC 검토(silent MEDIUM): 머리에 sandbox: read-only가 없으면 명령 0개를 믿지 않고 tool_used로 멈춘다."""
        self.codex_variant(lambda a, rc, out, err: (rc, out, err.replace("sandbox: read-only\n", "")))
        code, out = self.main("read", tpr.CK)
        self.assertEqual((code, out["failure"]["code"]), (2, "tool_used"), out)
        self.assertIn("read-only", out["failure"]["detail"])

    def test_old_run_state_is_read_with_role_keys(self):
        """이 기능 전에 만든 run(state models가 claude·codex 키)도 이어 하기에서 같은 엔진·값으로 읽는다."""
        d = Path(self.tmp.name) / "old"
        d.mkdir()
        (d / "state.json").write_text(json.dumps({"run_id": "old", "out_dir": str(d), "models": {
            "claude": {"requested": "opus", "effort": "high", "source": None, "seen": ["x"]},
            "codex": {"model": "gpt-6-luna", "reasoning_effort": "low", "source": None}}}), "utf-8")
        run = pr.Run(d)
        self.assertEqual(run.role("write"), {"engine": "claude", "model": "opus", "effort": "high", "source": None, "seen": ["x"]})
        self.assertEqual((run.role("check")["engine"], run.role("check")["model"], run.role("check")["effort"]), ("codex", "gpt-6-luna", "low"))


# Codex 재검토 R1의 재현 입력: 명령을 실행하지 않은 정상 답 본문의 코드 예시
EXEC_EXAMPLE = "명령어 이름 예시:\n```sh\nexec\n```\n"


def codex_streams(argv, cwd, stdin_text, after, answer, out=""):
    """가짜 codex 출력: -o 답 파일에 answer, stdout에 out, stderr는 머리 + 프롬프트 되풀이 + after + tokens used.
    after의 {nonce}·{work}·{answer}는 이번 호출 값으로 바꾼다."""
    nonce = re.search(r"<<<프롬프트 끝 ([0-9a-f]+)>>>", stdin_text)
    Path(argv[argv.index("-o") + 1]).write_bytes(answer.encode("utf-8"))           # 텍스트 모드면 Windows에서 \n이 \r\n이 된다
    after = after.replace("{nonce}", nonce.group(1) if nonce else "").replace("{work}", str(cwd)).replace("{answer}", answer)
    return 0, out, f"model: gpt-6.1-sol\nsandbox: read-only\nuser\n{stdin_text}\n{after}tokens used\n12\n"


class CodexWriterAudit(unittest.TestCase):
    """Codex 검토 M4·재검토 R1: 작성 줄 Codex(call_codex_text → 공통 call_codex_bounded)의 명령 감사. stderr의 프로토콜 부분만 보고
    exec 이벤트를 모두 센다(되풀이된 프롬프트, -o 답과 같은 마지막 답 구간은 뺀다). 답 본문(stdout·답 파일·stderr 마지막 답 구간)의
    exec 예시는 세지 않는다. 경계값으로 자르지 않고 --json도 쓰지 않는다(argv 그대로)."""
    PROMPT = "지시문\n원문에 이런 줄이 있다:\nexec\n/bin/echo paper in /tmp/paper\n끝"
    ANSWER = "## 요약\n정상 답이다.\n\n" + EXEC_EXAMPLE

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work, self.log = Path(tmp.name) / "work", Path(tmp.name) / "w.log"
        self.work.mkdir()

    def call(self, after, answer="답", out=""):
        seen = []

        def fake(argv, cwd, stdin_text, log_path, timeout, max_out, max_err):
            seen.append(argv)
            return codex_streams(argv, cwd, stdin_text, after, answer, out)
        with mock.patch.object(pr, "run_cmd_bounded", fake):
            try:
                return pr.call_codex_text(self.PROMPT, self.work, self.log, "gpt-6.1-sol", "low", 10)
            finally:
                self.assertNotIn("--json", seen[0])

    def refused(self, after, answer="답", out="", word=""):
        with self.assertRaises(pr.StageError) as cm:
            self.call(after, answer, out)
        self.assertEqual(cm.exception.code, "tool_used")
        self.assertIn(word, cm.exception.detail)
        return cm.exception.detail

    # 통과해야 하는 정상 대조군
    def test_zero_commands_pass_even_if_the_prompt_quotes_exec_lines(self):
        meta = self.call("codex\n답\n")
        self.assertEqual((meta["commands"], meta["text"]), ([], "답"))

    def test_exec_example_in_stdout_and_answer_file_passes(self):
        meta = self.call("codex\n…\n", self.ANSWER, out=self.ANSWER)
        self.assertEqual((meta["commands"], meta["text"]), ([], self.ANSWER))

    def test_exec_example_in_the_final_stderr_answer_passes(self):
        meta = self.call("codex\n{answer}\n", self.ANSWER, out=self.ANSWER)
        self.assertEqual(meta["commands"], [])
        meta = self.call("codex\n{answer}", self.ANSWER.replace("\n", "\r\n"))     # 줄 끝 \r\n 답 파일·끝 줄바꿈 하나 차이
        self.assertEqual(meta["commands"], [])

    def test_crlf_answer_or_stderr_passes_and_text_comes_back_with_lf(self):
        """#102 Windows CI: 답 파일·stdout·stderr 중 어느 쪽이 CRLF여도 줄 끝만 다르면 같은 답이다. 돌려주는 글은 LF."""
        crlf = self.ANSWER.replace("\n", "\r\n")
        cases = (("답 파일·stdout CRLF, stderr LF", "codex\n" + self.ANSWER, crlf, crlf),
                 ("stderr CRLF, 답 파일 LF", ("codex\n" + self.ANSWER).replace("\n", "\r\n"), self.ANSWER, self.ANSWER),
                 ("셋 다 CRLF, 답 구간 뒤 줄바꿈 없음", "codex\n{answer}", crlf, crlf))
        for (os_name, view), (name, after, answer, out) in [(p, c) for p in platforms() for c in cases]:
            with self.subTest(os_name, case=name), view:
                meta = self.call(after, answer, out)
                self.assertEqual((meta["commands"], meta["text"]), ([], self.ANSWER))

    def test_difference_beyond_line_endings_is_still_counted(self):
        """줄 끝 CRLF/LF 말고 다른 차이(줄 끝의 CR 하나 더, 텍스트 모드로 CRLF를 다시 쓴 꼴)는 같게 보지 않는다(안전한 쪽)."""
        for os_name, view in platforms():
            with self.subTest(os_name), view:
                self.refused("codex\n" + self.ANSWER, self.ANSWER.replace("\n", "\r\r\n"), word="알아보지 못한 명령")
                self.refused("exec\n/bin/cat secret in {work}\ncodex\n" + self.ANSWER, self.ANSWER.replace("\n", "\r\n"),
                             word="/bin/cat secret")                                  # CRLF 답 파일이어도 실제 exec는 센다

    # 실패해야 하는 경우(수정 1에서 막은 것 포함)
    def test_real_exec_event_is_caught_even_with_an_exact_final_answer(self):
        self.refused("exec\n/bin/cat secret in {work}\ncodex\n{answer}\n", self.ANSWER, self.ANSWER, "명령을 실행했다")

    def test_command_before_a_re_emitted_boundary_is_caught(self):
        self.refused("exec\n/bin/sh -c 'echo one' in {work}\ncodex\n<<<프롬프트 끝 {nonce}>>>\n답\n", word="echo one")

    def test_multi_line_command_is_caught(self):
        detail = self.refused("exec\n/bin/sh -c 'echo one\necho two' in {work}\ncodex\n답\n", word="알아보지 못한 명령")
        self.assertIn("실행 여부를 확인하지 못해", detail)                      # 실행했다고 단정하지 않는다
        self.assertEqual(len(pr.codex_exec_events("exec\nls in /w\nexec\nbash -c 'a\nb' in /w\n")), 2)   # 알아본 것 + 못 알아본 것

    def test_unparsed_exec_outside_the_final_answer_is_caught(self):
        self.refused("exec\n뭔가 다른 모양\ncodex\n{answer}\n", self.ANSWER, self.ANSWER, "알아보지 못한 명령")
        self.refused("codex\n{answer}\nexec\n", self.ANSWER, self.ANSWER, "알아보지 못한 명령")     # 마지막 답 구간 뒤의 exec

    def test_exec_in_a_stderr_answer_that_differs_from_the_file_is_caught(self):
        self.refused("codex\n다른 답\n" + EXEC_EXAMPLE, "답", "답", "알아보지 못한 명령")
        self.refused("codex\n" + self.ANSWER + "덧붙인 줄\n", self.ANSWER, self.ANSWER, "알아보지 못한 명령")
        self.refused("codex\n…\n", "답", "답\nexec\n/bin/ls in /w\n", "/bin/ls")            # stdout이 답과 다르면 stdout도 센다

    def test_only_the_last_answer_block_is_left_out(self):
        """ECC 검토: 최종 답과 같은 중간 메시지 뒤의 실제 exec, 빈 답·공백 답과 함께 온 exec는 그대로 센다."""
        self.refused("codex\n{answer}\nexec\n/bin/ls in {work}\ncodex\n{answer}\n", self.ANSWER, self.ANSWER, "/bin/ls")
        for blank in ("", "  \n"):
            with self.subTest(blank=blank):
                self.refused("exec\n/bin/ls in {work}\ncodex\n{answer}\n", blank, blank, "/bin/ls")


# (이름, stderr의 프롬프트 뒤, 답에 exec 예시를 덧붙임, stdout에 답) — 조교·튜터 정상 대조군(Codex 재검토 R1)
NORMAL_STREAMS = (("도구 0개", "codex\n{answer}\n", False, True), ("stdout·답 파일의 exec 예시", "codex\n…\n", True, True),
                  ("stderr 마지막 답 구간의 exec 예시", "codex\n{answer}\n", True, False))


def streams_patch(answer, after, out):
    return mock.patch.object(pr, "run_cmd_bounded", side_effect=lambda argv, cwd, stdin_text, *a: codex_streams(argv, cwd, stdin_text, after, answer, out))


class AskCodexAudit(unittest.TestCase):
    """Codex 재검토 R1: 같은 공통 감사를 쓰는 조교 Codex. 답 본문의 exec 예시는 통과, 실제 exec 이벤트는 tool_used."""
    setUp, run_ask, codex_req = tas.AskRunTests.setUp, tas.AskRunTests.run_ask, tas.AskRunTests.codex_req

    def test_normal_answers_pass_and_real_exec_fails(self):
        for name, after, example, in_out in NORMAL_STREAMS:
            answer = tas.GOOD + ("\n" + EXEC_EXAMPLE if example else "")
            with self.subTest(name), streams_patch(answer, after, answer if in_out else ""):
                rc, out = self.run_ask(self.codex_req())
                self.assertEqual((rc, out["status"], out["answer"]), (0, "answered", answer.strip()), out)
        answer = tas.GOOD + "\n" + EXEC_EXAMPLE
        with streams_patch(answer, "exec\n/bin/ls in {work}\ncodex\n{answer}\n", answer):
            rc, out = self.run_ask(self.codex_req())
        self.assertEqual((rc, out["failure"]["code"]), (2, "tool_used"), out)
        self.assertNotIn("answer", out)

    def test_crlf_answer_file_comes_back_with_lf(self):
        """#102 Windows CI: 답 파일·stdout이 CRLF(stderr는 LF)여도 정상 답이고, 조교 답의 줄 끝은 LF."""
        answer = tas.GOOD + "\n" + EXEC_EXAMPLE
        crlf = answer.replace("\n", "\r\n")
        for os_name, view in platforms():
            with self.subTest(os_name), view, streams_patch(crlf, "codex\n" + answer, crlf):
                rc, out = self.run_ask(self.codex_req())
                self.assertEqual((rc, out["status"], out["answer"]), (0, "answered", answer.strip()), out)


class TutorCodexAudit(ttu.Base):
    """Codex 재검토 R1: 같은 공통 감사를 쓰는 튜터 Codex(개념 지도). 답 본문의 exec 예시는 통과, 실제 exec 이벤트는 tool_used."""
    run_tutor = ttu.TutorRunTests.run_tutor
    REQ = dict(ttu.REQ["map"], engine="codex", model="gpt-6.2-sol", effort="medium")

    def test_normal_answers_pass_and_real_exec_fails(self):
        for name, after, example, in_out in NORMAL_STREAMS:
            answer = json.dumps(ttu.map_reply(), ensure_ascii=False) + ("\n\n" + EXEC_EXAMPLE if example else "")
            with self.subTest(name), streams_patch(answer, after, answer if in_out else ""):
                code, out = self.run_tutor(self.REQ)
                self.assertEqual((code, out["status"], out["engine"]), (0, "done", "codex"), out)
        answer = json.dumps(ttu.map_reply(), ensure_ascii=False) + "\n\n" + EXEC_EXAMPLE
        with streams_patch(answer, "codex\n중간 메시지\nexec\n/bin/sh -c 'a\nb' in {work}\ncodex\n{answer}\n", answer):
            code, out = self.run_tutor(self.REQ)
        self.assertEqual((code, out["failure"]["code"]), (2, "tool_used"), out)


class ExplainTranslateCodex(unittest.TestCase):
    """해설·번역 줄을 Codex로: 비용 미확인(cost_usd None)·토큰 기록·도구 끈 argv. 달러 상한은 걸리지 않고 호출 수 상한만."""

    def test_explain(self):
        tec.ExplainRunTest.setUp(self)
        self.addCleanup(self.tmp.cleanup)
        tmp_.ExplainTranslateEffort.prefs(self, {"format": pm.FORMAT, "features": {"explain": {"engine": "codex", "effort": "low"}}})
        seen = []
        replies = ["```markdown\n" + tec.GOOD + "```"]
        with mock.patch.object(pr, "run_cmd_bounded", codex_cli(lambda p: replies.pop(0), seen)):
            code, out = tec.ExplainRunTest.main(self, "explain", tec.CK, "--no-export")
        self.assertEqual((code, out["status"]), (0, "passed"), out)
        self.assertEqual(self.fake.prompts, [])                               # Claude는 부르지 않았다
        a = seen[0]["argv"]
        self.assertEqual((a[a.index("-m") + 1], a[a.index("-s") + 1]), (pr.SETTINGS["codex_model"], "read-only"))
        self.assertIn(pr.codex_opt("model_reasoning_effort", "low")[1], a)
        fm, _ = pr.read_note(Path(out["note"]))
        self.assertEqual(fm["agent"], "codex")
        st = tec.ExplainRunTest.state(self, out["run_id"])
        self.assertEqual(st["models"]["write"]["engine"], "codex")
        self.assertEqual((st["explain_attempts"][0]["cost_usd"], out["usage"]["codex_calls"], out["usage"]["codex_tokens"]), (None, 1, 1234))

    def test_translate(self):
        ttr.TranslateRunTest.setUp(self)
        self.addCleanup(self.tmp.cleanup)
        tmp_.ExplainTranslateEffort.prefs(self, {"format": pm.FORMAT, "features": {"translate": {"engine": "codex", "model": "gpt-6-luna"}}})
        seen = []
        log = self.t / "fake.log"
        with mock.patch.object(pr, "run_cmd_bounded", codex_cli(lambda p: self.fake(p, None, log, "m", 1)["text"], seen)), \
                mock.patch.object(pr, "call_claude_bounded") as claude:
            code, out = ttr.TranslateRunTest.main(self, "translate", ttr.CK, "--chunk-pages", "1")
        claude.assert_not_called()
        self.assertEqual((code, out["status"]), (0, "passed"), out)
        self.assertEqual({c["argv"][c["argv"].index("-m") + 1] for c in seen}, {"gpt-6-luna"})
        st = ttr.TranslateRunTest.state(self, out["run_id"])
        att = st["translate_attempts"]
        self.assertEqual(len(att), len(seen))
        self.assertTrue(all(x["cost_unknown"] and x["cost_usd"] is None and x["tokens_used"] == "1,234" for x in att), att)
        self.assertEqual(st["translate_limits"]["max_calls"], 3 * 3 + 3)       # 호출 수 상한은 그대로(덩어리 × 3 + 3)
        doc = json.loads(Path(st["result"]["json"] if "json" in st["result"] else
                              next((self.out / out["run_id"]).glob("*-ko.json"))).read_text("utf-8"))
        self.assertEqual(doc["agent"], "codex")

    def test_budget_check_counts_codex_calls_not_dollars(self):
        run = mock.Mock(state={"translate_attempts": [{"cost_usd": None}] * 5, "translate_limits": {"max_calls": 5, "max_cost_usd": 10.0}})
        with mock.patch.object(pr, "_limits", lambda r: r.state["translate_limits"]), self.assertRaises(pr.StageError) as cm:
            pr._budget_check(run)
        self.assertIn("호출", cm.exception.detail)


class TutorEngines(ttu.Base):
    """튜터 줄·튜터 표본 검증 줄의 엔진. 검증 Claude는 1회 $1.0, 같은 엔진이면 부르기 전에 거절."""
    run_tutor, claude = ttu.TutorRunTests.run_tutor, ttu.TutorRunTests.claude

    def test_verify_with_claude_has_its_own_budget_and_needs_a_codex_tutor(self):
        req = dict(ttu.REQ["verify"], engine="claude", model="sonnet", author_engine="codex")
        req.pop("effort")                                                     # Claude 강도는 '기본값 따름'(None) 허용
        reply = {"items": [{"n": 1, "score": 2, "evidence": [ttu.QUOTE]}, {"n": 3, "score": 8, "evidence": [ttu.QUOTE]}]}
        code, out = self.claude(req, reply)
        self.assertEqual((code, out["engine"], self.seen["budget"], self.seen["model"]), (0, "claude", 1.0, "sonnet"), out)
        self.assertEqual(pr.TUTOR_OPS["verify"]["budget_usd"], 1.0)
        for bad in (dict(req, author_engine="claude"), {k: v for k, v in req.items() if k != "author_engine"},   # 없으면 옛 웹 = Claude 튜터
                    dict(ttu.REQ["verify"], engine="codex", author_engine="codex"), dict(req, author_engine="gemini")):
            with self.subTest(bad=bad), mock.patch.object(pr, "call_claude_bounded") as c, mock.patch.object(pr, "call_codex_bounded") as x:
                code, out = self.run_tutor(bad)
            c.assert_not_called()
            x.assert_not_called()
            self.assertEqual((code, out["failure"]["code"], out["model_called"]), (2, "input", False), out)
        self.assertIn("같은 엔진", self.run_tutor(dict(req, author_engine="claude"))[1]["failure"]["detail"])

    def test_tutor_with_codex_records_tokens_and_no_dollars(self):
        seen = []
        reply = json.dumps(ttu.map_reply(), ensure_ascii=False)

        def fake(prompt, workdir, out_path, log, model, effort, timeout, caps, nonce=""):
            seen.append((model, effort))
            return {"text": reply, "tokens_used": "2,000", "header": {"sandbox": "read-only"}, "commands": [], "models": [model], "argv": []}
        with mock.patch.object(pr, "call_codex_bounded", side_effect=fake), mock.patch.object(pr, "call_claude_bounded") as claude:
            code, out = self.run_tutor(dict(ttu.REQ["map"], engine="codex", model="gpt-6.2-sol", effort="medium"))
        claude.assert_not_called()
        self.assertEqual(seen, [("gpt-6.2-sol", "medium")])
        self.assertEqual((out["engine"], out["cost_usd"], out["cost_unknown"], out["tokens"]), ("codex", None, True, {"tokens_used": "2,000"}), out)
        for bad in (dict(ttu.REQ["map"], engine="codex", model="gpt-6.2-sol"), dict(ttu.REQ["map"], engine="codex", model="opus", effort="low"),
                    dict(ttu.REQ["map"], engine="gemini")):
            with self.subTest(bad=bad):
                code, out = self.run_tutor(bad)
                self.assertEqual((out["failure"]["code"], out["model_called"]), ("input", False))

    def test_default_requests_are_unchanged(self):
        """엔진 칸이 없는 요청(이 기능 전 웹·기본값) = 튜터 Claude, 검증 Codex."""
        self.assertEqual(pr.tutor_request(json.dumps(ttu.REQ["map"]).encode())["engine"], "claude")
        self.assertEqual(pr.tutor_request(json.dumps(ttu.REQ["verify"]).encode())["engine"], "codex")
        r = pr.ideas_request(b'{"papers":[{"citekey":"toy"}]}')
        self.assertEqual((r["engine"], r["model"], "effort" in r), ("claude", pr.DEFAULTS["claude_model"], False))
        r = pr.ideas_request(b'{"papers":[{"citekey":"toy"}],"engine":"codex","effort":"medium"}')
        self.assertEqual((r["engine"], r["model"], r["effort"]), ("codex", pr.DEFAULTS["codex_model"], "medium"))


class IdeasCodex(unittest.TestCase):
    """아이디어 줄을 Codex로: 조교와 같은 Codex 경로(call_codex_bounded), Claude는 부르지 않음, 비용 미확인·토큰 기록."""
    setUp, req2, run_ideas = tid.IdeasRunTests.setUp, tid.IdeasRunTests.req2, tid.IdeasRunTests.run_ideas

    def test_codex_engine(self):
        seen = {}

        def fake(prompt, workdir, out_path, log, model, effort, timeout, caps, nonce=""):
            seen.update(model=model, effort=effort, files=list(Path(workdir).iterdir()))
            return {"text": tid.GOOD, "tokens_used": "2,345", "header": {"sandbox": "read-only", "model": model}, "commands": [],
                    "models": [model], "argv": ["codex"]}
        with mock.patch.object(pr, "call_codex_bounded", side_effect=fake), mock.patch.object(pr, "call_claude_bounded") as claude:
            code, out = self.run_ideas(self.req2(engine="codex", model=pr.DEFAULTS["codex_model"], effort="medium"))
        self.assertEqual(code, 0, out)
        claude.assert_not_called()
        self.assertEqual((seen["model"], seen["effort"], seen["files"]), (pr.DEFAULTS["codex_model"], "medium", []))
        self.assertEqual((out["status"], out["engine"], out["cost_usd"]), ("generated", "codex", None))
        self.assertEqual(out["tokens"], {"tokens_used": "2,345"})


class CodexMissing(unittest.TestCase):
    def test_codex_writer_without_cli_is_cli_missing(self):
        """작성 줄을 Codex로 골랐는데 codex가 없으면(시험 PATH에도 없다) 고칠 칸(codex_command)을 알리고 멈춘다."""
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(pr.SETTINGS, codex_command="no-such-codex-cli"):
            with self.assertRaises(pr.StageError) as cm:
                pr.call_codex_text("p", d, Path(d) / "w.log", pr.DEFAULTS["codex_model"], "low", 5)
        self.assertEqual(cm.exception.code, "cli_missing")
        self.assertIn("codex_command", cm.exception.detail)


if __name__ == "__main__":
    unittest.main()
