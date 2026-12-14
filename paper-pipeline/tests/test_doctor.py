"""환경 점검(paper-run doctor): 가짜 claude·codex로 판·로그인·옵션·없음을 가린다. 모델을 부르지 않는다(가짜 CLI가 받은 인자를 기록해 확인)."""
import io
import contextlib
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path
import doctor
import paper_paths

SCRIPTS = _path.SCRIPTS
FAKE = """#!/bin/sh
echo "$@" >> "{log}"
case "$1 $2" in
  "--version "*) echo "{version}";;
  "auth status"|"login status") exit {login};;
  "--help "*|"exec --help") cat "{help}";;
  *) echo "모델을 부르는 인자: $@" >&2; exit 9;;
esac
"""
FAKE_PY = """import sys
a = sys.argv[1:]
open({log!r}, "a", encoding="utf-8").write(" ".join(a) + "\\n")
if a[:1] == ["--version"]:
    print({version!r})
elif a[:2] in (["auth", "status"], ["login", "status"]):
    sys.exit({login})
elif a[:1] == ["--help"] or a[:2] == ["exec", "--help"]:
    print(open({help!r}, encoding="utf-8").read())
else:
    print("모델을 부르는 인자: " + " ".join(a), file=sys.stderr)
    sys.exit(9)
"""                                                  # Windows: 같은 가짜를 .cmd(npm으로 설치한 claude.cmd 꼴)가 부른다


class DoctorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="점검 시험 ")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.log = self.dir / "args.log"

    def fake(self, name, version, login=0, options=None):
        help_file = self.dir / f"{name}-help.txt"
        help_file.write_text("\n".join(f"  {o}, 설명" for o in (doctor.OPTIONS[name] if options is None else options)), encoding="utf-8")
        if os.name == "nt":
            if not sys.executable.isascii():
                self.skipTest("Python 경로에 ASCII 밖 글자가 있어 .cmd 가짜를 만들 수 없음")
            (self.dir / f"{name}.py").write_text(FAKE_PY.format(log=str(self.log), version=version, login=login, help=str(help_file)), encoding="utf-8")
            exe = self.dir / f"{name}.cmd"                              # 글자는 ASCII만(cmd.exe는 .cmd를 OEM 코드 페이지로 읽는다). 폴더는 %~dp0
            exe.write_bytes(f'@"{sys.executable}" "%~dp0{name}.py" %*\r\n'.encode("ascii"))
            return str(exe)
        exe = self.dir / name
        exe.write_text(FAKE.format(log=self.log, version=version, login=login, help=help_file), encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        return str(exe)

    def test_all_good_and_no_model_call(self):
        res = doctor.check(self.fake("claude", "2.1.333 (Claude Code)"), self.fake("codex", "codex-cli 0.172.0"))
        self.assertTrue(res["ok"], res)
        self.assertEqual([(c["version"], c["logged_in"], c["missing_options"], c["problems"]) for c in res["clis"]],
                         [("2.1.333", True, [], []), ("0.172.0", True, [], [])])
        calls = self.log.read_text("utf-8").splitlines()
        self.assertEqual(calls, ["--version", "auth status", "--help", "--version", "login status", "exec --help"])   # -p·exec 실행은 없다
        self.assertIn("Claude를 쓸 수 있다", doctor.show(res))
        self.assertIn(str(paper_paths.WEB), res["places"])

    def test_problems_are_named(self):
        res = doctor.check(self.fake("claude", "2.1.110", login=1, options=[o for o in doctor.CLAUDE_OPTIONS if o != "--safe-mode"]),
                           str(self.dir / "없는-codex"))
        self.assertFalse(res["ok"])
        c, x = res["clis"]
        self.assertEqual((c["old"], c["logged_in"], c["missing_options"]), (True, False, ["--safe-mode"]))
        self.assertTrue(any("시험한 판 2.1.333보다 낮다" in p for p in c["problems"]))
        self.assertTrue(any("찾지 못함" in p for p in x["problems"]))
        text = doctor.show(res)
        self.assertIn("문제: claude에 실행기가 쓰는 옵션이 없다: --safe-mode", text)
        self.assertIn("Codex(선택): 없음", text)

    def test_codex_problem_is_only_a_warning(self):
        res = doctor.check(self.fake("claude", "2.1.400"), self.fake("codex", "codex-cli 0.100.0", login=1))
        self.assertTrue(res["ok"])
        self.assertIn("경고: codex에 로그인돼 있지 않거나", doctor.show(res))

    def test_effort_option_and_env_are_warnings_only(self):
        with mock.patch.dict(os.environ, {doctor.EFFORT_ENV: ""}):
            res = doctor.check(self.fake("claude", "2.1.335"), self.fake("codex", "codex-cli 0.172.0"))
        c = res["clis"][0]
        self.assertTrue(res["ok"])
        self.assertEqual(c["problems"], [])
        self.assertEqual(len(c["warnings"]), 1)
        self.assertIn("--effort", c["warnings"][0])
        with mock.patch.dict(os.environ, {doctor.EFFORT_ENV: "low"}):
            res = doctor.check(self.fake("claude", "2.1.335", options=doctor.CLAUDE_OPTIONS + doctor.CLAUDE_OPTIONAL),
                               self.fake("codex", "codex-cli 0.172.0"))
        c = res["clis"][0]
        self.assertTrue(res["ok"])
        self.assertEqual(len(c["warnings"]), 1)
        self.assertIn(doctor.EFFORT_ENV, c["warnings"][0])
        self.assertNotIn("low", c["warnings"][0])                                    # 값은 보이지 않는다
        text = doctor.show(res)
        self.assertIn(f"경고: 환경변수 {doctor.EFFORT_ENV}", text)
        self.assertIn("모델 설정 화면: 고른 줄 없음(settings.yaml 값)", text)

    def test_model_settings_file_is_summarised(self):
        import paper_models
        f = paper_paths.MODEL_PREFS
        f.parent.mkdir(exist_ok=True)
        self.addCleanup(f.unlink, missing_ok=True)
        f.write_text(json.dumps({"format": paper_models.FORMAT, "features": {"read": {"effort": "high"}, "tutor": {"model": "fable"}}}), encoding="utf-8")
        mp = doctor.model_prefs()
        self.assertEqual((mp["rows"], len(mp["warnings"])), (["read"], 1))
        f.write_text("{", encoding="utf-8")
        mp = doctor.model_prefs()
        self.assertEqual(mp["rows"], [])
        self.assertIn("기본값", mp["warnings"][0])

    def test_main_exit_code_and_json(self):
        with mock.patch.object(doctor, "SETTINGS", dict(doctor.SETTINGS, claude_command=str(self.dir / "없음"), codex_command=str(self.dir / "없음"))):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(doctor.main(["--json"]), 1)
            self.assertFalse(json.loads(out.getvalue())["ok"])

    def test_temp_file_failure_is_a_failed_check_not_a_crash(self):
        """Codex 재검토 F5 재현: 출력용 임시 파일을 만들지 못해도(디스크 가득) doctor --json은 JSON을 내고 그 점검은 사유와 함께 실패다.
        두 번째 임시 파일만 실패해도 같고 먼저 만든 파일은 닫힌다(agy 꺼짐). 출력을 읽지 못해도 같은 반환이고, 취소는 그대로 올라간다."""
        claude, codex = self.fake("claude", "2.1.333 (Claude Code)"), self.fake("codex", "codex-cli 0.172.0")
        real = tempfile.TemporaryFile
        for fail_at in (1, 2):
            with self.subTest(fail_at=fail_at):
                made, n, out = [], [0], io.StringIO()

                def temp(*a, **kw):
                    n[0] += 1
                    if fail_at == 1 or n[0] % 2 == 0:                       # 1: 매번 첫 파일부터, 2: 두 번째 파일만
                        raise OSError(28, "No space left on device")
                    made.append(real(*a, **kw))
                    return made[-1]
                with mock.patch.object(doctor, "SETTINGS", dict(doctor.SETTINGS, claude_command=claude, codex_command=codex, agy_command="")), \
                        mock.patch.object(doctor.tempfile, "TemporaryFile", temp), contextlib.redirect_stdout(out):
                    self.assertEqual(doctor.main(["--json"]), 1)
                res = json.loads(out.getvalue())
                self.assertFalse(res["ok"])
                self.assertTrue(res["agy"]["off"])
                for c in res["clis"]:
                    self.assertIn(f"{c['name']} --version 실패(None): OSError: [Errno 28] No space left on device", c["problems"])
                self.assertEqual(bool(made), fail_at == 2)
                self.assertTrue(all(f.closed for f in made))
                self.assertFalse(self.log.exists())                             # CLI는 실행하지 않았다
        with mock.patch.object(doctor, "_text", side_effect=OSError(5, "Input/output error")):
            self.assertEqual(doctor._run3([sys.executable, "-c", "pass"]), (None, "", "OSError: [Errno 5] Input/output error"))

        class Cancelled:                                                        # 첫 wait에서 취소, 끝낸 뒤 wait는 바로 끝남
            def __init__(self, *a, **kw):
                self.waits = 0

            def wait(self, timeout=None):
                self.waits += 1
                if self.waits == 1:
                    raise KeyboardInterrupt
                return -9

            def kill(self):
                pass
        got = {}
        with mock.patch.object(doctor.subprocess, "Popen", Cancelled), \
                mock.patch.object(doctor, "_text", side_effect=OSError(5, "Input/output error")), self.assertRaises(KeyboardInterrupt):
            doctor._run3([sys.executable, "-c", "pass"], partial=got)
        self.assertEqual(got, {})                                               # 읽기 실패가 취소를 덮지 않는다

    def test_env_keys_are_names_only(self):
        env = paper_paths.config_file(".env")
        self.assertFalse(env.exists())
        self.addCleanup(env.unlink, missing_ok=True)
        env.write_text("NOTION_TOKEN=secret_value_x\nKCI_API_KEY=\nOTHER=1\n", encoding="utf-8")
        res = doctor.check(self.fake("claude", "2.1.333"), self.fake("codex", "codex-cli 0.172.0"))
        self.assertEqual(res["env_keys"], ["NOTION_TOKEN"])
        self.assertNotIn("secret_value_x", json.dumps(res) + doctor.show(res))
        self.assertEqual(res["features"], {"weekly": False, "collect": False, "notion": False})       # 받는 분 기본값: 선택 기능 꺼짐
        env.write_text("export NOTION_TOKEN=x\nKCI_API_KEY = y\nOPENALEX_API_KEY=''\n", encoding="utf-8")   # notion_sync.load_token이 읽지 않는 꼴은 '있음'이 아니다
        self.assertEqual(doctor.env_keys(), [])

    def test_broken_curriculum_is_reported_not_a_crash(self):
        cur = paper_paths.config_file("curriculum.yaml")
        self.addCleanup(cur.unlink, missing_ok=True)
        cur.write_text("notion: [\n", encoding="utf-8")
        f = doctor.features()
        self.assertEqual(f["weekly"], True)
        self.assertIn("커리큘럼을 읽지 못함", f["notion"])
        self.assertIn("Notion 꺼짐(커리큘럼을 읽지 못함", doctor.show({"settings_version": 2, "notice": "", "places": "p", "clis": [], "features": f, "env_keys": [], "ok": True}))


class OptionListTests(unittest.TestCase):
    def test_options_match_what_paper_run_uses(self):
        """실행기가 claude·codex에 넘기는 옵션이 모두 점검 목록에 있다(옵션을 더하면 점검도 더한다)."""
        src = (SCRIPTS / "paper_run.py").read_text("utf-8")
        used = {"claude": set(), "codex": set()}
        for m in re.finditer(r'argv(?: \+)?= \[SETTINGS\["(claude|codex)_command"\](.*?)\]\n', src, re.S):
            used[m.group(1)] |= set(re.findall(r'"(-{1,2}[A-Za-z][\w-]*)"', m.group(2)))
        for m in re.finditer(r'argv \+= \[(.*?)\]', src, re.S):
            opts = set(re.findall(r'"(-{1,2}[A-Za-z][\w-]*)"', m.group(1)))
            used["claude" if "--max-budget-usd" in opts else "codex"] |= opts
        used["codex"] |= set(re.findall(r'return \["(-c)"', src))
        used["claude"] |= set(re.findall(r'\+ \(\["(-{1,2}[A-Za-z][\w-]*)", effort\]', src))   # 강도를 고른 줄만 붙이는 옵션
        self.assertIn("--effort", used["claude"])
        self.assertTrue(used["claude"] and used["codex"])
        self.assertLessEqual(used["claude"], set(doctor.CLAUDE_OPTIONS + doctor.CLAUDE_OPTIONAL))
        self.assertLessEqual(used["codex"], set(doctor.CODEX_OPTIONS))


if __name__ == "__main__":
    unittest.main()
