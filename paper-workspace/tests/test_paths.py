"""위치는 설치 폴더 config/paper_paths.py 한 곳에서 정한다: 값 일치, 자료 폴더 없음은 오류, 흩어짐 방지, 시험 인스턴스 분리.

paper-pipeline과의 값 비교도 여기서 한다(그 코드를 import하지 않고 하위 프로세스로 묻는다)."""
import dataclasses
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  import 경로(app)와 임시 자료 폴더
from app import config, lan
from app.assistant import AssistantRunner
from app.config import PROJECT, default_settings
from app.ideas import IdeasRunner
from app.jobs import JobManager
from app.openalex import Client
from app.tutor import TutorRunner
import paper_paths as paths                               # app/config.py가 config/를 import 경로에 넣는다
import path_scan

# 글자로만 쓰는 곳과 설정 파일. 개수가 늘어도 줄어도 실패한다.
ALLOWED = {
    ("app/config.py", "상수.parent"): 3,                    # config/ 위치와 그 확인
    ("app/config.py", "/ config"): 1,
    ("app/tutor.py", ".parent×2"): 1,                      # 세션 파일 → 폴더
    ("app/tutor.py", "/ config"): 1,                       # 지시문(코드 폴더)
    ("app/readideas.py", "/ config"): 1,                   # 지시문(코드 폴더)
}


class ValueTests(unittest.TestCase):
    def test_settings_use_the_one_file(self):
        self.assertEqual(Path(paths.__file__).resolve(), PROJECT.parent / "config" / "paper_paths.py")
        self.assertEqual((paths.REPO, config.LIBRARY), (PROJECT.parent, paths.LIBRARY))
        for demo in (False, True):
            s = default_settings(demo=demo)
            self.assertEqual((s.workspace, s.pipeline_root, s.papers_dir), (paths.LIBRARY, paths.REPO / "paper-pipeline", paths.PAPERS))
            self.assertEqual((s.main_source.runs_root, s.main_source.out_root), (paths.RECORDS / "runs", paths.RESULTS))
            self.assertEqual((s.registry, s.legacy_notes_dir), (paths.RECORDS / "registry.json", paths.NOTES))
            self.assertEqual((s.vault_dir, s.pipeline_python), (paths.EXPORTS, Path(sys.executable)))
            self.assertEqual((s.data_dir, s.pdf_roots()[:2]), (paths.WEB, (paths.PAPERS, paths.WEB / "uploads")))
            self.assertEqual((s.ideas_model, s.tutor_model, s.tutor_codex_model), ("opus", "opus", "gpt-6.1-sol"))
            self.assertEqual((s.assistants_path, s.venues_path, s.env_path),
                             (paths.CONFIG / "assistants.yaml", paths.CONFIG / "venues.yaml", paths.CONFIG / ".env"))

    def test_server_first_line_says_where(self):
        import contextlib
        import io
        from unittest import mock
        from app import server
        out = io.StringIO()
        with mock.patch.object(server, "serve", return_value=0), contextlib.redirect_stdout(out):
            self.assertEqual(server.main(["--port", "8869"]), 0)
        first = out.getvalue().splitlines()[0]
        for p in (paths.LIBRARY, paths.PAPERS, paths.RECORDS, paths.NOTES, paths.WEB, paths.EXPORTS):
            self.assertIn(str(p), first)

    def test_pipeline_uses_the_same_places(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1])\nimport common as c\n"
                "print(c.CACHE, c.REGISTRY, c.PAPERS, c.RESULTS, c.NOTES, c.SETTINGS['notes_dir'], sep='\\n')")
        r = subprocess.run([sys.executable, "-B", "-c", code, str(paths.REPO / "paper-pipeline" / "scripts")], capture_output=True, text=True,
                           encoding="utf-8", timeout=120)
        s = default_settings()
        self.assertEqual(r.stdout.split("\n")[:-1], [str(x) for x in (s.main_source.runs_root.parent, s.registry, s.papers_dir,
                                                                     s.main_source.out_root, s.legacy_notes_dir, s.vault_dir)], r.stderr)

    def test_does_not_import_pipeline_code(self):
        code = ("import sys, importlib, pkgutil, app\n"
                "for m in pkgutil.iter_modules(app.__path__): importlib.import_module('app.' + m.name)\n"
                "print([n for n, m in sys.modules.items() if 'paper-pipeline' in (getattr(m, '__file__', None) or '')"
                " and 'site-packages' not in m.__file__], [p for p in sys.path if p.endswith('scripts')])")
        r = subprocess.run([sys.executable, "-B", "-c", code], cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "[] []"), r.stderr)


class WrongPlaceTests(unittest.TestCase):
    """자료 폴더가 없거나 코드 일부만 복사하면 서버가 켜지지 않는다(import 오류)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="경로 시험 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.lib, self.repo = self.root / "내 자료", self.root / "설치 폴더"
        skip = shutil.ignore_patterns("__pycache__", "static")
        shutil.copytree(PROJECT.parent / "config", self.repo / "config", ignore=skip)
        shutil.copytree(PROJECT / "app", self.repo / "paper-workspace" / "app", ignore=skip)

    def make(self):
        for d in ("papers", "records", "results/runs", "notes", "web", "config"):
            (self.lib / d).mkdir(parents=True)
        shutil.copy(paths.EXAMPLES / "settings.yaml", self.lib / "config")

    def run_py(self, code, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")} | {"PAPER_STUDY_LIBRARY": str(self.lib)} | extra
        return subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code], cwd=self.repo / "paper-workspace", env=env,   # 한글 경로를 찍는다(Windows 파이프는 cp1252)
                              capture_output=True, text=True, encoding="utf-8", timeout=120)

    def test_stops_without_library(self):
        for code in ("import app.config", "import app.server"):
            r = self.run_py(code)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("RuntimeError: paper_paths:", r.stderr)
        self.make()
        r = self.run_py("from app.config import default_settings as d; s = d(); print(s.registry, s.papers_dir, s.data_dir, s.main_source.out_root, sep='\\n')")
        self.assertEqual(r.returncode, 0, r.stderr)
        for line in r.stdout.splitlines():
            self.assertTrue(Path(line).is_relative_to(self.lib), line)

    def test_place_fields_reach_the_server(self):
        """판 2 위치 칸을 정하면 서버의 읽기·쓰기 자리가 모두 그 폴더다(자료 폴더 안 기본 자리를 쓰지 않는다)."""
        self.make()
        out = self.root / "밖의 폴더"
        given = {"papers_dir": out / "PDF", "records_dir": out / "기록", "results_dir": out / "결과", "web_dir": out / "웹", "notes_dir": out / "노트"}
        for k, d in given.items():
            (d / "runs" if k == "results_dir" else d).mkdir(parents=True)
        (self.lib / "config" / "settings.yaml").write_text("settings_version: 2\n" + "".join(f'{k}: "{v.as_posix()}"\n' for k, v in given.items()), encoding="utf-8")
        r = self.run_py("from app.config import default_settings as d; s = d(); print(s.papers_dir, s.registry, s.main_source.runs_root, s.main_source.out_root,"
                        " s.legacy_notes_dir, s.data_dir, s.vault_dir, s.uploads_dir, s.jobs_dir, sep='\\n')")
        self.assertEqual(r.stdout.splitlines(), [str(x) for x in (given["papers_dir"], given["records_dir"] / "registry.json", given["records_dir"] / "runs",
                                                                 given["results_dir"] / "runs", given["results_dir"], given["web_dir"], given["notes_dir"],
                                                                 given["web_dir"] / "uploads", given["web_dir"] / "jobs")], r.stderr)

    def test_stops_with_another_installs_paths(self):
        shutil.rmtree(self.repo / "config")
        self.assertIn("No module named 'paper_paths'", self.run_py("import app.config").stderr)
        self.make()
        self.assertIn("RuntimeError: config:", self.run_py("import app.config", PYTHONPATH=str(PROJECT.parent / "config")).stderr)


class ScatterTests(unittest.TestCase):
    def test_no_new_place_computes_paths(self):
        found = path_scan.scan(PROJECT, sorted((PROJECT / "app").rglob("*.py")))
        self.assertEqual(dict(found), ALLOWED, "위치는 config/paper_paths.py(app/config.py)에서, 쓰기 위치는 settings.data_dir에서 가져다 쓴다")


class IsolationTests(unittest.TestCase):
    """data_dir만 바꾼 시험 인스턴스에서 이 서버가 직접 쓰는 위치는 모두 임시 폴더 아래다.
    paper_run이 쓰는 곳(records·results·노트 폴더)은 data_dir와 무관하다."""

    def test_only_data_dir_moves_every_write(self):
        with tempfile.TemporaryDirectory(prefix="paths-") as d:
            tmp = Path(d).resolve()
            s = dataclasses.replace(default_settings(demo=True), data_dir=tmp / "data")
            places = {"uploads": s.uploads_dir, "jobs": s.jobs_dir, "related": s.related_dir, "openalex": Client(s).dir, "lan": lan.lan_dir(s)}
            runners = [JobManager(s, start_worker=False)]
            try:
                for cls in (AssistantRunner, IdeasRunner, TutorRunner):
                    runners.append(cls(s))                                               # 하나씩: 중간에 실패해도 앞의 것은 아래에서 닫는다
                for r in runners:
                    for owner in [r] + ([r.store] if hasattr(r, "store") else []):
                        places |= {f"{type(owner).__name__}.{k}": v for k, v in vars(owner).items() if isinstance(v, Path)}
            finally:
                for r in runners:
                    r.shutdown()
            self.assertGreaterEqual(len(places), 12, places)                             # 속성 이름이 바뀌어 빈 채로 통과하지 않게
            for name, p in places.items():
                self.assertTrue(p.is_relative_to(tmp / "data"), f"{name} = {p}")
            self.assertEqual({p.name for p in (tmp / "data").iterdir()}, {"jobs", "assistant", "ideas", "tutor", "lan"})


if __name__ == "__main__":
    unittest.main()
