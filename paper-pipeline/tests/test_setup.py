"""설치·켜기 스크립트(setup/, install.bat·start.bat). 가상환경을 만들거나 부품을 받지 않고 나머지를 본다."""
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import paper_paths as paths

SETUP = paths.REPO / "setup"


def load(name):
    spec = importlib.util.spec_from_file_location(f"study_{name}", SETUP / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "path", [str(SETUP), *sys.path]):
        spec.loader.exec_module(mod)
    return mod


class Console(io.StringIO):
    """화면 대역. install.main은 Windows에서 화면을 UTF-8로 바꾼다(reconfigure)."""

    def reconfigure(self, **kw):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="설치 시험 ")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.install = load("install")
        p = mock.patch.object(self.install.slog, "LOG", self.dir / "support-log.txt")
        p.start()
        self.addCleanup(p.stop)

    def log(self):
        return self.install.slog.LOG.read_text("utf-8")


SECRETS = ("FAKE_REVIEW_TOKEN", "packages.example", "NamedProject", "Research", "비밀", "논문 제목", "hong", "홍길동", "sk-", "toy2026", "/Users", "C:\\", "library", "@")


class LogTests(Base):
    """기록에는 시각·단계·정해 둔 코드·판·종료 코드·고정 목록의 부품만 있다."""

    LINE = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d (?:install|start|OTHER) [A-Z_]+(?: (?:[a-z]+|OTHER)=[A-Za-z0-9_.=-]+)*")

    def check(self):
        text = self.log()
        for line in text.splitlines():
            self.assertRegex(line, f"^{self.LINE.pattern}$")
            self.assertIn(line.split()[3], self.install.slog.CODES)
        for s in SECRETS:
            self.assertNotIn(s, text)
        return text

    def test_only_allowed_values(self):
        s = self.install.slog
        s.write("install", "BEGIN", **s.system())
        s.write("비밀 단계", "비밀 코드", python="3.14.3 비밀", exit="비밀", part="비밀==1", machine="홍길동", op="비밀", status="/Users/hong", failure="C:\\x", claude="sk-1", 비밀="1", windows="1.2.3.4.5")
        s.write("start", "LAST_JOB", op="translate", status="failed", failure="cli_missing")
        s.write("install", "PIP_FAILED", exit=1, part="blinker==1.9.0")
        s.write("install", "CLI", claude="2.1.3", codex="none")
        text = self.log()
        self.assertEqual(text.splitlines()[1].split(" ", 2)[2], "OTHER OTHER python=OTHER exit=OTHER part=OTHER machine=OTHER op=OTHER status=OTHER failure=OTHER claude=OTHER OTHER=OTHER windows=OTHER")
        self.assertIn("part=blinker==1.9.0", self.check())
        self.assertIn(f"program={s.VERSION}", text)

    def test_pip_output_is_not_logged(self):
        bad = "ERROR: https://user:pw@packages.example.invalid/simple?token=FAKE_REVIEW_TOKEN refused\nERROR: Could not find D:\\Research\\NamedProject\\x for blinker==1.9.0"
        r = types.SimpleNamespace(returncode=1, stdout="", stderr=bad)
        for text, code in ((bad, "PIP_FAILED"), (bad + "\nNo matching distribution found", "PIP_NO_MATCH"), (bad + "\nTHESE PACKAGES DO NOT MATCH THE HASHES", "PIP_HASH")):
            r.stderr = text
            with mock.patch.object(self.install, "run", return_value=r), mock.patch("sys.stderr", Console()) as err, mock.patch.object(self.install, "check_system"), \
                    mock.patch.object(self.install, "make_venv"), mock.patch("builtins.print", lambda *a, **k: err.write(" ".join(map(str, a)))):
                self.assertEqual(self.install.main([]), 1)
            self.assertIn("FAKE_REVIEW_TOKEN", err.getvalue())                         # 화면에는 원문이 보인다
            self.assertIn(f"install {code} exit=1 part=blinker==1.9.0", self.check())

    def test_settings_error_and_venv_output_are_not_logged(self):
        r = types.SimpleNamespace(returncode=1, stdout="", stderr="RuntimeError: 설정 파일 D:\\Research\\NamedProject\\settings.yaml: 읽지 못했다(ScannerError: 비밀 논문 제목 @hong)")
        with mock.patch.object(self.install, "check_system"), mock.patch.object(self.install, "make_venv"), mock.patch.object(self.install, "install_packages"), \
                mock.patch.object(self.install, "make_library"), mock.patch.object(self.install, "run", return_value=r), mock.patch("builtins.print"):
            self.assertEqual(self.install.main([]), 1)
        self.assertIn("install SETTINGS", self.check())
        with mock.patch.object(self.install, "check_system"), mock.patch.object(self.install, "run", return_value=r), mock.patch.object(self.install, "ROOT", self.dir / "Research"), \
                mock.patch("builtins.print"), mock.patch.dict(os.environ, {"PAPER_STUDY_LIBRARY": ""}):
            self.assertEqual(self.install.main([]), 1)
        self.assertIn("install VENV_FAILED exit=1", self.check())

    def test_cli_version_text_is_reduced_to_a_number(self):
        s = self.install.slog
        for text, want in (("2.1.3 (Claude Code)", "2.1.3"), ("codex-cli 0.80.0", "0.80.0"), ("2.1.3", "2.1.3"), ("2.1.3 (비밀 논문 제목)", "unknown"), ("010.1234.5678 hong", "unknown"),
                           ("hong@x 2.1.3", "unknown"), ("", "unknown"), (None, "unknown"), ("2.1.3\nsk-x", "unknown")):
            self.assertEqual(s.cli_number(text), want, text)
        with mock.patch.object(self.install.shutil, "which", return_value="/x"), mock.patch.object(self.install.paper_os, "cli_version", return_value="9.9.9 C:\\Users\\홍길동 비밀"), \
                mock.patch("builtins.print"), mock.patch.dict(os.environ):
            self.install.check_clis("claude", "codex")
        self.assertIn("install CLI claude=unknown codex=unknown", self.check())

    def test_unexpected_error_keeps_only_a_code(self):
        for e, code in ((ValueError("논문 제목"), "E_VALUE"), (PermissionError(13, "x", "/Users/hong/비밀"), "E_PERMISSION"), (FileNotFoundError(2, "x", "C:\\x"), "E_FILE"),
                        (ModuleNotFoundError("비밀"), "E_IMPORT"), (KeyError("비밀"), "E_OTHER"), (RecursionError("비밀"), "E_OTHER")):
            self.install.slog.error(e, "start")
            self.assertTrue(self.check().splitlines()[-1].endswith(f"start {code}"))

    def test_log_is_bounded_and_never_follows_a_link(self):
        s = self.install.slog
        s.LOG.write_bytes(b"x" * (s.MAX_BYTES + 1))
        s.write("install", "DONE")
        self.assertLess(s.LOG.stat().st_size, s.MAX_BYTES)
        if os.name != "nt":
            s.LOG.unlink()
            other = self.dir / "other"
            other.write_text("그대로", encoding="utf-8")
            s.LOG.symlink_to(other)
            with mock.patch("builtins.print") as shown:
                s.write("install", "DONE")
            self.assertTrue(shown.called)
            self.assertEqual(other.read_text("utf-8"), "그대로")

    def test_last_jobs_have_no_paper_names(self):
        start = load("start")
        f = self.dir / "web" / "jobs" / "jobs.json"
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps([{"op": "translate", "status": "failed", "citekey": "비밀논문", "failure": {"code": "cli_missing", "detail": "비밀"}}, {"status": "passed"},
                                 {"op": "비밀", "status": "/Users/hong", "failure": {"code": "비밀 논문 제목"}}]), encoding="utf-8")
        for j in start.last_jobs(self.dir / "web"):                                  # 웹 상태 폴더(설정 web_dir)
            start.slog.write("start", "LAST_JOB", **j)
        self.assertEqual([l.split(" ", 3)[3] for l in self.check().splitlines()], ["LAST_JOB op=translate status=failed failure=cli_missing", "LAST_JOB op=explain status=passed",
                                                                                      "LAST_JOB op=OTHER status=OTHER failure=OTHER"])
        f.write_text("{", encoding="utf-8")
        self.assertIsNone(start.last_jobs(self.dir / "web"))
        self.assertEqual(start.last_jobs(self.dir / "x"), [])

    def test_codes_cover_what_is_written(self):
        """적는 코드가 모두 목록에 있고, 실행기·웹의 실패 코드도 목록에 있다."""
        s = self.install.slog
        used = {c for n in ("install", "start", "support_log") for c in re.findall(r'(?:Stop|log|write|error)\((?:"(?:install|start)", )?"([A-Z][A-Z_]+)"', (SETUP / f"{n}.py").read_text("utf-8"))}
        used |= set(re.findall(r"echo install ([A-Z_]+)", (paths.REPO / "install.bat").read_text("ascii")))
        self.assertEqual(used - set(s.CODES), set())
        self.assertGreater(len(used), 20)
        self.assertEqual(s.parts()["blinker"], "1.9.0")


class LibraryTests(Base):
    def test_second_run_changes_nothing(self):
        lib = self.dir / "내 자료"
        self.install.make_library(lib)
        self.assertEqual({p.name for p in (lib / "config").iterdir()}, set(self.install.SETTINGS_FILES))
        self.assertEqual(json.loads((lib / "records" / "registry.json").read_text("utf-8"))["papers"], [])
        (lib / "config" / "research.md").write_text("내가 고친 글", encoding="utf-8")
        (lib / "config" / "settings.yaml").write_text("", encoding="utf-8")
        (lib / "records" / "registry.json").write_text('{"papers": [1]}', encoding="utf-8")
        (lib / "papers" / "a.pdf").write_bytes(b"%PDF-x")
        before = {p: p.read_bytes() for p in lib.rglob("*") if p.is_file()}
        self.install.make_library(lib)
        self.assertEqual({p: p.read_bytes() for p in lib.rglob("*") if p.is_file()}, before)
        if os.name != "nt":
            self.assertEqual(lib.stat().st_mode & 0o777, 0o700)

    def test_set_places_are_not_made(self):
        """설정에 위치를 적은 칸의 기본 폴더는 만들지 않고, 등록부도 records_dir가 비었을 때만 자료 폴더 안에 만든다."""
        lib = self.dir / "내 자료"
        (lib / "config").mkdir(parents=True)
        (lib / "config" / "settings.yaml").write_text('settings_version: 2\npapers_dir: "/x/PDF"\nrecords_dir: "~/기록"\nweb_dir: ""\n', encoding="utf-8")
        with mock.patch.object(self.install, "venv_python", return_value=Path(sys.executable)):
            self.install.make_library(lib)
        self.assertEqual(sorted(p.name for p in lib.iterdir()), ["config", "notes", "results", "web"])
        self.assertEqual({p.name for p in (lib / "config").iterdir()}, set(self.install.SETTINGS_FILES))
        with mock.patch.object(self.install, "venv_python", return_value=Path(sys.executable)):
            (lib / "config" / "settings.yaml").write_text("- 틀린 형식", encoding="utf-8")       # 읽지 못하면 기본 폴더를 만든다(설정 검사가 뒤에서 멈춘다)
            self.install.make_library(lib)
        self.assertTrue((lib / "records" / "registry.json").is_file())

    def test_test_library_copies_what_install_copies(self):
        """시험 자료 폴더(config/test_library.py)는 설치와 같은 설정 파일만 복사한다: 선택 기능(커리큘럼·수집)은 기본 꺼짐."""
        self.assertEqual({p.name for p in paths.CONFIG.iterdir() if p.name in {*self.install.SETTINGS_FILES, "curriculum.yaml", "sources"}},
                         set(self.install.SETTINGS_FILES))
        self.assertTrue({"curriculum.yaml", "sources"} <= {p.name for p in paths.EXAMPLES.iterdir()})

    @unittest.skipIf(os.name == "nt", "Windows는 링크 권한이 없을 수 있고, node와 claude가 보통 다른 폴더에 있다")
    def test_test_library_hides_ai_clis_but_keeps_node(self):
        """시험 PATH: claude·codex와 같은 폴더(nvm bin)에 있는 node는 찾고, claude·codex는 찾지 못한다(#101)."""
        bin_dir = self.dir / "bin"
        bin_dir.mkdir()
        for name in ("claude", "codex", "node"):
            (bin_dir / name).write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            (bin_dir / name).chmod(0o755)
        code = ("import json, os, shutil, sys; sys.path.insert(0, sys.argv[1]); import test_library; "   # 대역 폴더는 끝날 때 지워지니 안에서 따라간다
                "w = [shutil.which(n) for n in ('claude', 'codex', 'node')]; print(json.dumps(w + [w[2] and os.path.realpath(w[2])]))")
        for path in (str(bin_dir), "bin"):                    # 절대 경로, 상대 경로(작업 폴더 기준) PATH 칸
            with self.subTest(path=path):
                r = subprocess.run([sys.executable, "-I", "-c", code, str(paths.REPO / "config")], capture_output=True, text=True,
                                   env={**os.environ, "PATH": path}, cwd=self.dir, timeout=60)
                self.assertEqual(r.returncode, 0, r.stderr)
                claude, codex, node, real = json.loads(r.stdout)
                self.assertEqual((claude, codex), (None, None))
                self.assertIsNotNone(node)
                self.assertEqual(real, str((bin_dir / "node").resolve()))
                self.assertNotEqual(os.path.dirname(node), str(bin_dir))   # 원래 폴더는 PATH에서 빠지고 대역 폴더로 찾는다

    def test_registry_is_made_in_the_set_records_dir(self):
        """records_dir를 정하면 설치가 그 폴더(이미 검사한 자리)에 빈 등록부를 새 파일로 만든다(있으면 그대로)."""
        lib, records = self.dir / "자료", self.dir / "밖 기록"
        for d in ("config", "papers", "results/runs", "notes", "web"):
            (lib / d).mkdir(parents=True)
        records.mkdir()
        (lib / "config" / "settings.yaml").write_text(f'settings_version: 2\nrecords_dir: "{records.as_posix()}"\n', encoding="utf-8")
        with mock.patch.object(self.install, "venv_python", return_value=Path(sys.executable)), mock.patch.object(self.install, "say"):
            self.install.records_registry(lib)
        self.assertEqual(json.loads((records / "registry.json").read_text("utf-8"))["papers"], [])
        (records / "registry.json").write_text('{"papers": [1]}', encoding="utf-8")
        with mock.patch.object(self.install, "venv_python", return_value=Path(sys.executable)), mock.patch.object(self.install, "say"):
            self.install.records_registry(lib)
        self.assertEqual(json.loads((records / "registry.json").read_text("utf-8"))["papers"], [1])

    def test_half_written_file_is_not_left(self):
        lib = self.dir / "자료"
        with mock.patch.object(self.install.json, "dumps", return_value="\ud800"), self.assertRaises(UnicodeEncodeError):   # 쓰다가 실패
            self.install.make_library(lib)
        self.assertFalse((lib / "records" / "registry.json").exists())
        self.install.make_library(lib)
        self.assertTrue((lib / "records" / "registry.json").stat().st_size)

    def test_file_in_the_way_is_explained(self):
        (self.dir / "자료").write_text("", encoding="utf-8")
        with self.assertRaises(self.install.Stop) as cm:
            self.install.make_library(self.dir / "자료")
        self.assertIn("같은 이름의 파일", str(cm.exception))

    def test_broken_cli_is_not_reported_as_missing(self):
        with mock.patch.object(self.install.shutil, "which", return_value="/x/claude"), \
                mock.patch.object(self.install.paper_os, "cli_version", side_effect=self.install.subprocess.TimeoutExpired("claude", 60)):
            text, number = self.install.cli_version("claude")
        self.assertIn("찾았으나 실행하지 못했습니다", text)
        self.assertEqual(number, "failed")
        with mock.patch.object(self.install.shutil, "which", return_value=None):
            self.assertEqual(self.install.cli_version("claude"), (None, "none"))

    def test_start_explains_and_hides_unexpected(self):
        import contextlib
        start = load("start")
        place = start.install.Stop("PLACE_LONG", "설치 폴더를 옮기세요")
        for server, patch, shown, logged in ((types.SimpleNamespace(main=lambda a: 1 / 0), None, "켜지 못했습니다(ZeroDivisionError)", "start E_OTHER"),
                                             (types.SimpleNamespace(main=mock.Mock(side_effect=RuntimeError("비밀 논문 제목"))), None, "RuntimeError", "start E_OTHER"),
                                             (types.SimpleNamespace(main=mock.Mock(side_effect=SystemExit("고칠 것"))), None, "고칠 것", "start STOPPED exit=1"),
                                             (types.SimpleNamespace(main=lambda a: 0), place, "옮기세요", "start PLACE_LONG")):
            app = types.ModuleType("app")
            app.server = server
            conf = types.ModuleType("app.config")
            conf.DATA = self.dir
            err, log = io.StringIO(), self.dir / f"log-{len(list(self.dir.iterdir()))}.txt"
            with mock.patch.dict(sys.modules, {"app": app, "app.config": conf}), mock.patch.object(start.os, "chdir"), mock.patch.object(sys, "path", list(sys.path)), \
                    mock.patch.object(start.slog, "LOG", log), mock.patch.object(start.install, "WINDOWS", patch is not None), mock.patch("builtins.print", lambda *a, **k: err.write(str(a))), \
                    mock.patch.object(start.install, "check_windows_place", side_effect=patch), contextlib.redirect_stderr(err):
                self.assertNotEqual(start.main([]), 0)
            self.assertIn(shown, err.getvalue())
            self.assertIn(logged, log.read_text("utf-8"))
            for word in ("비밀", "고칠 것", "옮기세요"):
                self.assertNotIn(word, log.read_text("utf-8"))

    def test_linux_without_matching_pdf_parts_stops_early(self):
        ok = self.install.check_linux(lambda: ("glibc", "2.35"), lambda: "x86_64")
        self.assertIsNone(ok)
        self.assertIsNone(self.install.check_linux(lambda: ("glibc", "2.28"), lambda: "aarch64"))
        for libc, machine in ((("", ""), "x86_64"), (("glibc", "2.27"), "x86_64"), (("glibc", "2.39"), "armv7l"), (("musl", "1.2"), "x86_64")):
            with self.assertRaises(self.install.Stop) as cm:
                self.install.check_linux(lambda: libc, lambda: machine)
            self.assertEqual(cm.exception.code, "LINUX_PARTS")
            self.assertIn("Alpine(musl)은 지원하지 않습니다", str(cm.exception))

    def test_doctor_result_is_shown_not_fatal(self):
        r = types.SimpleNamespace(returncode=1, stdout="Claude Code: 없음\n점검 결과: 고칠 것", stderr="")
        with mock.patch.object(self.install, "run", return_value=r) as run, mock.patch.object(self.install, "say") as say:
            self.install.doctor(self.dir / "자료")
        self.assertEqual(run.call_args[0][0][-1], "doctor")
        self.assertNotIn("-I", run.call_args[0][0])                                    # -I면 실행기가 옆 모듈을 못 찾는다
        self.assertIn("  점검 결과: 고칠 것", say.call_args[0][0])
        self.assertIn("install DOCTOR exit=1", self.log())
        with mock.patch.object(self.install, "run", side_effect=OSError("x")), mock.patch.object(self.install, "say") as say:
            self.install.doctor(self.dir / "자료")
        self.assertIn("./paper-run doctor로 확인", say.call_args[0][0])

    def test_doctor_really_runs_from_install(self):
        """가짜 없이: 설치가 부르는 점검이 실제로 실행기를 켜서 점검 결과 줄을 낸다(시험 자료 폴더, PATH에 claude 없음)."""
        with mock.patch.object(self.install, "venv_python", return_value=Path(sys.executable)), mock.patch.object(self.install, "say") as say:
            self.install.doctor(paths.LIBRARY)
        shown = say.call_args[0][0]
        self.assertIn("점검 결과:", shown)
        self.assertNotIn("Traceback", shown)

    def test_library_must_be_absolute(self):
        with mock.patch.dict(os.environ, {"PAPER_STUDY_LIBRARY": "x"}), self.assertRaises(self.install.Stop):
            self.install.library()

    def test_failure_is_one_clear_line_and_logged(self):
        with mock.patch.object(self.install, "check_system", side_effect=self.install.Stop("PYTHON_BITS", "고칠 것")), mock.patch("sys.stderr"):
            self.assertEqual(self.install.main([]), 1)
        self.assertTrue(self.log().endswith("install PYTHON_BITS\n"))


@unittest.skipIf(os.name == "nt", "심볼릭 링크를 만든다(Windows의 정션과 같은 자리)")
class LinkTests(Base):
    """기존 폴더에 겹쳐 설치할 때: 쓰거나 실행할 자리가 링크면 멈추고 밖에 아무것도 만들지 않는다."""

    def setUp(self):
        super().setUp()
        self.out = self.dir / "밖"
        self.out.mkdir()
        (self.out / "registry.json").write_text("내 것", encoding="utf-8")
        self.lib = self.dir / "library"

    def stopped(self, fn):
        before = {p: p.read_bytes() for p in self.out.rglob("*") if p.is_file()}
        with self.assertRaises(self.install.Stop) as cm:
            fn()
        self.assertEqual(cm.exception.code, "LINK")
        self.assertEqual({p: p.read_bytes() for p in self.out.rglob("*") if p.is_file()}, before)

    def test_library_places(self):
        self.lib.symlink_to(self.out, target_is_directory=True)
        self.stopped(lambda: self.install.make_library(self.lib))
        self.lib.unlink()
        for d in ("records", "papers", "results", "results/runs", "records/runs", "notes", "web", "config"):
            lib = self.dir / d.replace("/", "-")
            (lib / d).parent.mkdir(parents=True)
            (lib / d).symlink_to(self.out, target_is_directory=True)
            for _ in range(2):
                self.stopped(lambda: self.install.make_library(lib))
        for f in ("config/settings.yaml", "config/.env", "records/registry.json", "records/_logs", "records/registry.lock", "web/jobs"):
            lib = self.dir / ("f" + f.replace("/", "-"))
            (lib / f).parent.mkdir(parents=True)
            (lib / f).symlink_to(self.out / "registry.json")
            self.stopped(lambda: self.install.make_library(lib))

    def test_venv_is_not_run(self):
        for place in (".venv", ".venv/bin", ".venv/pyvenv.cfg"):
            root = self.dir / place.replace("/", "-").replace(".", "r")
            (root / place).parent.mkdir(parents=True)
            (root / place).symlink_to(self.out)
            with mock.patch.object(self.install, "ROOT", root), mock.patch.object(self.install, "run") as run:
                self.stopped(self.install.make_venv)
            self.assertFalse(run.called)


    def venv(self, windows):
        """실제 폴더로 된 기존 .venv(Python 판 확인은 3.14로 답한다)."""
        root = self.dir / f"설치{len(list(self.dir.iterdir()))}"
        lib = root / ".venv" / ("Lib" if windows else "lib/python3.14") / "site-packages"
        (lib / "flask").mkdir(parents=True)
        (root / ".venv" / "pyvenv.cfg").write_text(f"home = {os.path.dirname(sys.executable)}\n", encoding="utf-8")
        py = root / ".venv" / ("Scripts/python.exe" if windows else "bin/python")
        py.parent.mkdir(parents=True)
        if windows:
            py.write_bytes(b"MZ")
        else:
            py.symlink_to(sys.executable)                                   # macOS venv(Python 3.14)의 정상 링크들
            for alias in ("python3", "python3.14", "𝜋thon"):
                (py.parent / alias).symlink_to("python")
        return root, lib

    def test_links_inside_an_existing_venv(self):
        """검토자 재현(site-packages만 다른 폴더를 가리킴)과 그 안의 패키지 폴더 하나만 링크인 경우: Python·pip를 부르기 전에 멈춘다."""
        ok = types.SimpleNamespace(returncode=0, stdout="3.14\n", stderr="")
        for windows in (True, False):
            for where in ("site-packages", "package", "Scripts", "Include", "file"):
                root, lib = self.venv(windows)
                target = {"site-packages": lib, "package": lib / "flask", "Scripts": root / ".venv" / ("Scripts" if windows else "bin"),
                          "Include": root / ".venv" / "Include", "file": lib / "evil.pth"}[where]
                if target.exists():
                    shutil.move(str(target), str(self.dir / f"치움{len(list(self.dir.iterdir()))}"))
                target.symlink_to(self.out / "registry.json" if where == "file" else self.out, target_is_directory=where != "file")
                with self.subTest(windows=windows, where=where), mock.patch.object(self.install, "ROOT", root), mock.patch.object(self.install, "WINDOWS", windows), \
                        mock.patch.object(self.install, "run", return_value=ok) as run:
                    self.stopped(self.install.make_venv)
                    self.assertFalse(run.called)
            root, lib = self.venv(windows)
            with mock.patch.object(self.install, "ROOT", root), mock.patch.object(self.install, "WINDOWS", windows), mock.patch.object(self.install, "run", return_value=ok) as run, \
                    mock.patch("builtins.print"):
                self.install.make_venv()                                     # 링크 없는 venv(macOS의 bin/python 링크는 정상)
            self.assertTrue(run.called, windows)
        root, _ = self.venv(True)
        (root / ".venv" / "Scripts" / "python3.14").symlink_to(sys.executable)   # Windows에는 정상 링크가 없다
        with mock.patch.object(self.install, "ROOT", root), mock.patch.object(self.install, "WINDOWS", True), mock.patch.object(self.install, "run") as run:
            self.stopped(self.install.make_venv)
        self.assertFalse(run.called)
        root, _ = self.venv(False)
        (root / ".venv" / "bin" / "python9").symlink_to(self.out / "registry.json")         # bin 바로 아래라도 bin/python과 다른 파일이면 정상이 아니다
        with mock.patch.object(self.install, "ROOT", root), mock.patch.object(self.install, "WINDOWS", False), mock.patch.object(self.install, "run") as run:
            self.stopped(self.install.make_venv)
        self.assertFalse(run.called)
        for target, ok in (("lib", True), ("elsewhere", False)):                  # Linux venv의 lib64 -> lib만 정상
            root, _ = self.venv(False)
            (root / ".venv" / "lib64").symlink_to(target if ok else self.out, target_is_directory=True)
            with self.subTest(lib64=target), mock.patch.object(self.install, "ROOT", root), mock.patch.object(self.install, "WINDOWS", False), \
                    mock.patch.object(self.install, "run", return_value=types.SimpleNamespace(returncode=0, stdout="3.14\n", stderr="")) as run, mock.patch("builtins.print"):
                if ok:
                    self.install.make_venv()
                else:
                    self.stopped(self.install.make_venv)
            self.assertEqual(run.called, ok)

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "권한으로 막을 수 있는 POSIX 사용자")
    def test_folder_that_cannot_be_read_is_refused(self):
        root, lib = self.venv(False)
        (lib / "flask").chmod(0)
        self.addCleanup((lib / "flask").chmod, 0o755)
        with mock.patch.object(self.install, "ROOT", root), mock.patch.object(self.install, "run") as run:
            self.stopped(self.install.make_venv)
        self.assertFalse(run.called)

    def test_unreadable_venv_is_refused(self):
        root, _ = self.venv(False)

        def walk(top, onerror=None, **k):
            onerror(PermissionError(13, "막힘"))
            return iter(())
        with mock.patch.object(self.install, "ROOT", root), mock.patch.object(self.install.os, "walk", walk), mock.patch.object(self.install, "run") as run:
            self.stopped(self.install.make_venv)
        self.assertFalse(run.called)

    @unittest.skipIf(os.name == "nt", "셸 스크립트")
    def test_run_scripts_check_the_whole_venv(self):
        import subprocess
        for name in ("run.sh", "paper-run"):
            root, lib = self.venv(False)
            shutil.copy(paths.REPO / name, root / name)
            (root / "paper-workspace").mkdir()
            go = lambda: subprocess.run([str(root / name), "--help"], capture_output=True, text=True, encoding="utf-8", timeout=60)   # noqa: E731
            r = go()
            self.assertNotIn("링크", r.stderr, name)                          # bin/python 링크뿐인 정상 venv는 실행한다(Python이 돌아 그 다음에서 실패)
            self.assertRegex(r.stderr, r"No module named|can't open file", name)
            (root / ".venv" / "lib64").symlink_to("lib", target_is_directory=True)  # Linux venv의 정상 링크
            self.assertNotIn("링크", go().stderr, name)
            (root / ".venv" / "lib64").unlink()
            if os.geteuid() != 0:                                             # 읽을 수 없는 폴더가 있으면 훑지 못한 것이니 실행하지 않는다
                (root / ".venv" / "locked").mkdir(mode=0)
                r = go()
                (root / ".venv" / "locked").chmod(0o700)
                (root / ".venv" / "locked").rmdir()
                self.assertEqual((r.returncode, ".venv 안에 링크가 있거나 확인할 수 없어" in r.stderr), (2, True), name)
            (root / ".venv" / "bin" / "python-x").mkdir()                     # bin/python* 아래 폴더 안의 링크는 정상이 아니다
            (root / ".venv" / "bin" / "python-x" / "l").symlink_to(self.out)
            self.assertIn(".venv 안에 링크", go().stderr, name)
            shutil.rmtree(root / ".venv" / "bin" / "python-x")
            (root / ".venv" / "bin" / "python9").symlink_to(self.out / "registry.json")   # bin 바로 아래라도 다른 파일을 가리키면 정상이 아니다
            self.assertIn(".venv 안에 링크", go().stderr, name)
            (root / ".venv" / "bin" / "python9").unlink()
            (lib / "flask").rename(root / "치움")
            (lib / "flask").symlink_to(self.out, target_is_directory=True)
            r = go()
            self.assertEqual(r.returncode, 2, name)
            self.assertIn(".venv 안에 링크", r.stderr)

    @unittest.skipIf(os.name == "nt", "셸 스크립트")
    def test_run_scripts_do_not_use_a_linked_venv(self):
        import shutil
        import subprocess
        for name in ("run.sh", "paper-run"):
            shutil.copy(paths.REPO / name, self.dir / name)
            (self.dir / ".venv").symlink_to(self.out)
            (self.out / "bin").mkdir(exist_ok=True)
            (self.out / "bin" / "python").write_text("#!/bin/sh\necho 실행됨\n", encoding="utf-8")
            (self.out / "bin" / "python").chmod(0o755)
            r = subprocess.run([str(self.dir / name), "status"], capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual((r.returncode, r.stdout), (2, ""), name)
            self.assertIn("링크", r.stderr)
            (self.dir / ".venv").unlink()

    @unittest.skipIf(os.name == "nt", "셸 스크립트")
    def test_paper_run_passes_weekly_and_doctor_through(self):
        """./paper-run weekly …은 주간 학습 실행기로, 그 밖(doctor 등)은 paper_run으로 넘긴다(공백·한글 설치 폴더)."""
        import shutil
        import subprocess
        shutil.copy(paths.REPO / "paper-run", self.dir / "paper-run")
        (self.dir / ".venv" / "bin").mkdir(parents=True)
        (self.dir / ".venv" / "bin" / "python").write_text('#!/bin/sh\nfor a in "$@"; do echo "[$a]"; done\n', encoding="utf-8")
        (self.dir / ".venv" / "bin" / "python").chmod(0o755)
        go = lambda *a: subprocess.run([str(self.dir / "paper-run"), *a], capture_output=True, text=True, encoding="utf-8", timeout=30).stdout.split("\n")   # noqa: E731
        self.assertEqual(go("weekly", "status", "--today", "2027-01-04")[:4], [f"[{self.dir / 'paper-pipeline/scripts/weekly_paper.py'}]", "[status]", "[--today]", "[2027-01-04]"])
        self.assertEqual(go("doctor")[:2], [f"[{self.dir / 'paper-pipeline/scripts/paper_run.py'}]", "[doctor]"])

    def test_refused_write_is_explained(self):
        import errno
        with mock.patch.object(self.install, "check_system"), mock.patch.object(self.install, "make_venv", side_effect=OSError(errno.ELOOP, "폴더가 다른 곳을 가리킨다", "/Users/hong/비밀")), \
                mock.patch("builtins.print") as shown:
            self.assertEqual(self.install.main([]), 1)
        self.assertIn("폴더가 다른 곳을 가리킨다", str(shown.call_args_list))
        self.assertTrue(self.log().endswith("install LINK\n"))

    def test_skills_folder(self):
        """스킬 폴더는 사용자 자리라 링크여도 된다. 같은 이름의 스킬이 링크면 그대로 둔다."""
        base = self.dir / "claude"
        (self.dir / "dotfiles").mkdir()
        base.mkdir()
        (base / "skills").symlink_to(self.dir / "dotfiles", target_is_directory=True)
        (self.dir / "dotfiles" / "paper-read").symlink_to(self.out, target_is_directory=True)
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(base)}), mock.patch("builtins.print"):
            self.install.install_skills()
        self.assertFalse((self.out / "SKILL.md").exists())
        self.assertTrue((self.dir / "dotfiles" / "paper-verify" / "SKILL.md").is_file())

    def test_python_is_isolated_and_utf8(self):
        seen = []
        ok = types.SimpleNamespace(returncode=0, stdout="3.14\n", stderr="")
        with mock.patch.object(self.install, "run", side_effect=lambda argv, **k: (seen.append([str(a) for a in argv]), ok)[1]), mock.patch("builtins.print"):
            self.install.make_venv()
            self.install.install_packages()
            self.install.check_settings(self.lib)
        with mock.patch.object(self.install, "run", side_effect=lambda argv, **k: (seen.append([str(a) for a in argv]), ok)[1]), mock.patch("builtins.print"), \
                mock.patch.object(self.install, "ROOT", self.dir / "새 설치"):
            self.install.make_venv()
        self.assertGreaterEqual(len(seen), 4)
        for argv in seen:
            self.assertEqual(argv[1:4], ["-I", "-X", "utf8"], argv)


class WindowsPlaceTests(Base):
    """Windows에서 설치할 곳 검사(경로 글자만 본다)."""

    def check(self, path, **env):
        home = self.dir / "홍 길동"
        (home / "OneDrive").mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, {"USERPROFILE": str(home), "OneDrive": str(home / "OneDrive")} | env), mock.patch.object(self.install, "MAX_PATH_CHARS", len(str(home)) + 30):
            self.install.check_windows_place(home / path if isinstance(path, str) else path)

    def test_place(self):
        self.check("paper-study")
        self.check("논문 폴더")
        for path, word in ((self.dir / "밖", "사용자 폴더 안"), ("OneDrive/paper-study", "OneDrive"), ("x" * 60, "너무 깁니다"), ("R&D", "쓸 수 없는 글자"), ("a%b", "쓸 수 없는 글자"), ("a^b!", "쓸 수 없는 글자")):
            with self.subTest(path=str(path)), self.assertRaises(self.install.Stop) as cm:
                self.check(path)
            self.assertIn(word, str(cm.exception))


class SkillTests(Base):
    def test_copies_with_path_and_never_overwrites(self):
        base = self.dir / "claude"
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(base)}):
            self.install.install_skills()
            text = (base / "skills" / "paper-read" / "SKILL.md").read_text("utf-8")
            self.assertIn("paper-run", text)
            self.assertNotIn("{{", text)
            (base / "skills" / "paper-read" / "SKILL.md").write_text("내 것", encoding="utf-8")
            self.install.install_skills()
        self.assertEqual((base / "skills" / "paper-read" / "SKILL.md").read_text("utf-8"), "내 것")


class NoticeTests(unittest.TestCase):
    HOLDER = "Copyright (C) 2026 paper-study 작성자 (paper-study authors)"

    def test_same_holder_everywhere(self):
        for name in ("COPYRIGHT", "README.md", "설치안내.html", "install-guide.html", "paper-workspace/app/static/index.html", "paper-workspace/app/static/login.html"):
            t = (paths.REPO / name).read_text("utf-8")
            self.assertIn(self.HOLDER, t, name)
            self.assertIn("AGPL-3.0-only", t, name)
            self.assertIn("소스", t, name)
        self.assertIn("COPYRIGHT", (paths.REPO / "THIRD_PARTY.md").read_text("utf-8"))
        self.assertIn(f"판: {load('support_log').VERSION}\n", (paths.REPO / "COPYRIGHT").read_text("utf-8"))
        about = re.search(r'id="about">(.*?)</p>', (paths.REPO / "paper-workspace/app/static/index.html").read_text("utf-8")).group(1)
        self.assertNotIn("http", about)

    def test_license_text_is_untouched(self):
        import hashlib
        self.assertEqual(hashlib.sha256((paths.REPO / "LICENSE").read_bytes()).hexdigest(), "57c8ff33c9c0cfc3ef00e650a1cc910d7ee479a8bc509f6c9209a7c2a11399d6")

    def test_shared_computer_warning(self):
        for name in ("README.md", "설치안내.html", "paper-workspace/app/server.py"):
            t = (paths.REPO / name).read_text("utf-8")
            self.assertIn("혼자 쓰는 컴퓨터에서만", t, name)
            self.assertIn("공용 컴퓨터", t, name)
            self.assertIn("다른 계정", t, name)


class FingerprintTests(unittest.TestCase):
    def test_certutil_is_called_by_absolute_path(self):
        cmd = '"%SystemRoot%\\System32\\certutil.exe" -hashfile "'
        for name in ("README.md", "설치안내.html", "install-guide.html"):
            t = (paths.REPO / name).read_text("utf-8").replace("&quot;", '"')
            self.assertIn(cmd, t, name)
            self.assertIsNone(re.search(r"(?<![\\\w.])certutil(?:\.exe)? -hashfile", t.replace(cmd, "")), name)   # 이름만으로 부르는 곳이 없다
        t = (paths.REPO / "설치안내.html").read_text("utf-8")
        self.assertIn("명령 프롬프트", t)
        self.assertNotIn("주소 칸을 눌러 <code>cmd</code>", t)


@unittest.skipUnless(os.name == "nt" and (paths.REPO / ".venv" / "Scripts" / "python.exe").is_file(), "설치된 .venv가 있는 Windows에서만(CI는 만든다)")
class WindowsBatchRunTests(unittest.TestCase):
    def test_paper_run_bat_runs_with_a_real_venv(self):
        """실제 cmd.exe로: .venv 안 링크 검사(dir /a:l /s)가 정상 venv를 막지 않고, paper_run을 UTF-8로 부른다."""
        r = subprocess.run([str(paths.REPO / "paper-run.bat"), "--help"], stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 0, out)
        self.assertIn("usage: paper_run.py", out)
        self.assertIn("논문 1편", out)                                     # 한글이 깨지지 않는다

    def test_paper_run_bat_stops_when_a_venv_folder_cannot_be_read(self):
        """.venv 안에 열어 볼 수 없는 폴더가 있으면 링크가 숨어 있을 수 있으니 Python을 켜지 않고 이유를 보인다."""
        tmp = tempfile.TemporaryDirectory(prefix="batch-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        shutil.copy(paths.REPO / "paper-run.bat", root)
        (root / ".venv" / "Scripts").mkdir(parents=True)
        (root / ".venv" / "Scripts" / "python.exe").write_bytes(b"not a program")    # 켜지면 이 파일이 실행되려다 실패한다
        locked = root / ".venv" / "Lib" / "locked"
        locked.mkdir(parents=True)
        icacls = str(Path(os.environ["SystemRoot"]) / "System32" / "icacls.exe")
        subprocess.run([icacls, str(locked), "/deny", "*S-1-1-0:(OI)(CI)(RD)"], check=True, capture_output=True)   # 모두(Everyone)에게 목록 보기 거부
        self.addCleanup(subprocess.run, [icacls, str(locked), "/remove:d", "*S-1-1-0"], capture_output=True)
        try:
            os.listdir(locked)
            self.skipTest("이 계정에서는 폴더 읽기를 막을 수 없다")
        except PermissionError:
            pass
        r = subprocess.run([str(root / "paper-run.bat"), "--help"], stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        out = r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")
        self.assertEqual(r.returncode, 1, out)
        self.assertIn("could not be checked", out)

class BatchFileTests(unittest.TestCase):
    NAMES = ("install.bat", "start.bat", "paper-run.bat")

    def lines(self, name):
        return (paths.REPO / name).read_bytes().decode("ascii").replace("\r\n", "\n").splitlines()

    def test_unreadable_folder_in_venv_stops_before_start(self):
        """.venv 안을 다 훑지 못하면(열어 볼 수 없는 폴더) Python을 켜기 전에 멈춘다. 오류 글이 있거나 검사 자체가 실패하면 멈춘다(실패 시 닫힘)."""
        scan = 'dir /a /s /b "%~dp0.venv\\*" 2>&1 >nul | "%SystemRoot%\\System32\\findstr.exe" /r "." >nul'
        for name in ("paper-run.bat", "start.bat"):
            text = self.lines(name)
            i = text.index(scan)
            self.assertEqual(text[i + 1], 'if not "%ERRORLEVEL%"=="1" goto unchecked', name)         # 1(오류 글 없음)만 지나간다
            self.assertLess(text.index('if not exist "%~dp0.venv\\Scripts\\python.exe" goto notinstalled'), i, name)   # 없는 .venv는 '설치 먼저'
            self.assertLess(i, next(k for k, l in enumerate(text) if l.startswith('"%~dp0.venv')), name)
            self.assertIn(":unchecked", text, name)
        self.assertIn("could not be checked", "\n".join(self.lines("paper-run.bat")))
        self.assertIn('type "%~dp0setup\\unchecked.txt"', "\n".join(self.lines("start.bat")))
        self.assertIn("확인하지 못", (SETUP / "unchecked.txt").read_text("utf-8"))

    def test_ascii_crlf_and_no_system_changes(self):
        for name in self.NAMES:
            data = (paths.REPO / name).read_bytes()
            self.assertTrue(data.isascii(), name)
            self.assertEqual(data.count(b"\r\n"), data.count(b"\n"), name)
            for word in (b"setx", b"reg add", b"runas", b"ExecutionPolicy", b"schtasks", b"sc create", b"netsh", b"startup"):
                self.assertNotIn(word.lower(), data.lower(), name)

    def test_every_program_is_an_absolute_path(self):
        """현재 폴더나 PATH에서 이름으로 찾는 프로그램이 없다(cmd 내장 명령과 절대 경로만)."""
        builtin = {"@echo", "rem", "setlocal", "set", "title", "cd", "if", "goto", "type", "dir", "pause", "exit", "start", "echo", ">>"}
        for name in self.NAMES:
            for line in self.lines(name):
                line = line.strip()
                if not line or line.startswith(":"):
                    continue
                first = re.match(r'"[^"]*"|>>|[^\s">]+', line).group(0)
                if first.startswith('"'):
                    self.assertRegex(first, r'^"(?:%SystemRoot%\\System32\\|%PYEXE%"$|%~dp0\.venv\\Scripts\\python\.exe"$)', f"{name}: {line}")
                else:
                    self.assertIn(first.lower(), builtin, f"{name}: {line}")
            self.assertNotIn("&&", "\n".join(self.lines(name)), name)
            if name != "install.bat":                                       # 켜기 전에 .venv 안 전부(정션·링크)를 본다
                text = self.lines(name)
                self.assertLess(text.index('dir /a:l /s /b "%~dp0.venv\\*" >nul 2>nul'), next(i for i, l in enumerate(text) if l.startswith('"%~dp0.venv')))
            self.assertNotRegex("\n".join(self.lines(name)), r"(?m)\(\s*$", name)                   # 괄호 블록 없음
            text = self.lines(name)
            self.assertLess(text.index("setlocal"), text.index('set "NoDefaultCurrentDirectoryInExePath=1"'))
            self.assertLessEqual(text.index('set "NoDefaultCurrentDirectoryInExePath=1"'), next(i for i, l in enumerate(text) if l.startswith('"')))

    def run_bat(self, exists, ok, env=("LocalAppData", "ProgramFiles")):
        """install.bat의 흐름을 줄마다 따라간다 → (실행한 Python, 확인하려고 실행한 것). 이 배치가 쓰는 문법만 안다."""
        lines, values, tried, k, rc = self.lines("install.bat"), {n: n for n in env}, [], 0, "0"
        labels = {l[1:]: i for i, l in enumerate(lines) if l.startswith(":")}
        exists = set(exists)
        for _ in range(500):
            line = lines[k]
            k += 1
            m = re.fullmatch(r'set "PYEXE=(.*)"', line)
            if m:
                values["PYEXE"] = m.group(1)
            m = re.fullmatch(r"if not defined (\w+) goto (\w+)", line)
            if m and m.group(1) not in values:
                k = labels[m.group(2)]
            if line == 'if not exist "%~dp0setup\\install.py" goto notunzipped':
                continue
            m = re.fullmatch(r'if not exist "%PYEXE%" goto (\w+)', line)
            if m and values["PYEXE"] not in exists:
                k = labels[m.group(1)]
            if line.startswith('"%PYEXE%" -I -c'):
                tried.append(values["PYEXE"])
                rc = "0" if values["PYEXE"] in ok else "-1073741819"
            m = re.fullmatch(r'if not "%ERRORLEVEL%"=="0" goto (\w+)', line)
            if m and rc != "0":
                k = labels[m.group(1)]
            m = re.fullmatch(r"goto (\w+)", line)
            if m:
                k = labels[m.group(1)]
            if line.startswith('"%PYEXE%" -I -X utf8'):
                return values["PYEXE"], tried
            if line.startswith(":nopython") or (k - 1 == labels["nopython"]):
                return None, tried
        self.fail("끝나지 않는다")

    def test_python_choice(self):
        spots = re.findall(r'^set "PYEXE=(.+)"$', "\n".join(self.lines("install.bat")), re.M)
        self.assertEqual(len(spots), 6)
        for s in spots:
            self.assertRegex(s, r"^%(?:LocalAppData|ProgramFiles)%\\.+\\python(?:3\.14)?\.exe$")
            self.assertEqual(self.run_bat([s], [s]), (s, [s]))
            self.assertEqual(self.run_bat([s], []), (None, [s]))                          # 있으나 다른 판·실행 실패
        self.assertEqual(self.run_bat(spots, spots), (spots[0], spots[:1]))             # 앞의 것이 되면 뒤는 실행하지 않는다
        self.assertEqual(self.run_bat(spots, spots[3:]), (spots[3], spots[:4]))
        self.assertEqual(self.run_bat([], []), (None, []))
        self.assertEqual(self.run_bat(spots, spots, env=("ProgramFiles",))[0], next(s for s in spots if "ProgramFiles" in s))
        self.assertEqual(self.run_bat(spots, spots, env=()), (None, []))

    def test_message_in_korean(self):
        m = re.search(r"Unescape\('(.*?)'\)", (paths.REPO / "install.bat").read_text("ascii"))
        self.assertIn("압축을 먼저 풀어야", m.group(1).encode("ascii").decode("unicode_escape"))


class GuideTests(unittest.TestCase):
    def test_english_named_copy_is_the_same(self):
        self.assertEqual((paths.REPO / "install-guide.html").read_bytes(), (paths.REPO / "설치안내.html").read_bytes())

    def test_guide_is_one_file(self):
        t = (paths.REPO / "설치안내.html").read_text("utf-8")
        self.assertIsNone(re.search(r"<(?:script|link|img|iframe)\b|@import|url\(", t))
        for word in ("실제 Claude·Codex 호출과 설치 파일 실행은 각자 컴퓨터에서 처음 확인됩니다", "무료 계정으로는 안 됩니다", "SHA-256", "support-log.txt"):
            self.assertIn(word, t)


if __name__ == "__main__":
    unittest.main()
