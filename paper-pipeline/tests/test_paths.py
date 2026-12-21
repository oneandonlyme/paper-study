"""위치는 config/paper_paths.py, 설정은 config/paper_settings.py 한 곳에서 정한다: 값 일치, 자료 폴더 없음은 오류, 흩어짐 방지.

틀린 위치·설정 시험은 임시 폴더를 환경변수로 넘겨 하위 프로세스로 부른다(사용자의 자료는 건드리지 않는다)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path
import common                                             # config/를 import 경로에 넣는다
import lint_notes
import paper_paths as paths
import paper_run as pr
import paper_settings
import path_scan
import weekly_paper as wp

SCRIPTS, PROJECT = _path.SCRIPTS, _path.SCRIPTS.parent
FOLDERS = ("papers", "records", "results/runs", "notes", "web", "config")

# 스스로 계산하거나 글자로만 쓰는 곳. 개수가 늘어도 줄어도 실패한다.
ALLOWED = {
    ("scripts/agy_cli.py", "parents"): 1,                  # git_dir: 임시 작업 폴더 위에 .git이 있는지 찾기만(위치 계산 아님)
    ("scripts/bash_gate.py", "상수.parent"): 1,             # 무인 실행 훅이 허용하는 Python(설치 폴더 .venv). 훅은 다른 모듈을 불러오지 않아 paper_paths를 못 쓴다
    ("scripts/common.py", "상수.parent"): 3,                # config/ 위치와 그 확인
    ("scripts/common.py", "/ config"): 1,
    ("scripts/paper_run.py", "/ config"): 2,               # 지시문·템플릿(코드 폴더)
    ("scripts/paper_run.py", ".parent×2"): 0,
    ("scripts/weekly_paper.py", ".parent×2"): 1,           # ROOT = 코드 폴더(HERE.parent.parent, 지시문·paper_run 위치)
    ("scripts/weekly_paper.py", "상수.parent"): 1,          # 같은 줄
    ("scripts/weekly_paper.py", "/ config"): 1,            # 지시문(코드 폴더)
    ("scripts/weekly_paper.py", "/ papers"): 1,            # 시험용 Paths(workspace=임시)만
    ("scripts/weekly_paper.py", "/ notes"): 1,             # 시험용 Paths(workspace=임시)만
    ("scripts/weekly_paper.py", "/ web"): 1,               # 시험용 Paths(workspace=임시)만
}


class ValueTests(unittest.TestCase):
    def test_one_file_decides(self):
        self.assertEqual(Path(paths.__file__).resolve(), PROJECT.parent / "config" / "paper_paths.py")
        self.assertEqual((paths.REPO, paths.REPO / "paper-pipeline"), (PROJECT.parent, common.ROOT))
        self.assertEqual(paths.LIBRARY, Path(os.environ["PAPER_STUDY_LIBRARY"]))
        lib = paths.LIBRARY
        self.assertEqual((paths.PAPERS, paths.RECORDS, paths.NOTES, paths.RESULTS, paths.EXPORTS, paths.WEB, paths.CONFIG),
                         (lib / "papers", lib / "records", lib / "results", lib / "results" / "runs", lib / "notes", lib / "web", lib / "config"))

    def test_pipeline_values(self):
        for name, got, want in (("common.CACHE", common.CACHE, paths.RECORDS), ("common.REGISTRY", common.REGISTRY, paths.RECORDS / "registry.json"),
                                ("paper_run.PAPERS", pr.PAPERS, paths.PAPERS), ("paper_run.RUNS", pr.RUNS, paths.RECORDS / "runs"),
                                ("paper_run.OUT_RUNS", pr.OUT_RUNS, paths.RESULTS), ("paper_run.NOTES_DIR", pr.NOTES_DIR, paths.NOTES),
                                ("paper_run.EXPORT_DIR", pr.EXPORT_DIR, paths.EXPORTS), ("paper_run.EXPORT_LOG", pr.EXPORT_LOG, paths.RECORDS / "exports" / "vault-export.jsonl"),
                                ("lint_notes.LINK_ROOTS", lint_notes.LINK_ROOTS, (paths.EXPORTS, paths.NOTES))):
            self.assertEqual(got, want, name)

    def test_pdf_names_in_nfd_are_found(self):
        """Linux: macOS에서 만든 한글 이름(NFD) PDF도 NFC citekey로 찾는다."""
        import unicodedata
        with tempfile.TemporaryDirectory() as d:
            ck = "홍길동2025자동차"
            (Path(d) / unicodedata.normalize("NFD", ck + ".pdf")).write_bytes(b"%PDF")
            got = common.paper_pdf(ck, Path(d))
            self.assertTrue(got.is_file())
            self.assertEqual(unicodedata.normalize("NFC", got.name), ck + ".pdf")
            self.assertEqual(common.paper_pdf("없음2025x", Path(d)), Path(d) / "없음2025x.pdf")

    def test_weekly_matches(self):
        """주간 학습(선택 기능)이 쓰는 모든 위치가 설정에서 온다. 실행이 쓰는 전역 P와 Paths() 기본값을 본다.
        다른 시험이 wp.P를 바꿔 끼우므로 새 프로세스에서 읽는다."""
        guides = paths.LIBRARY / "내 Vault" / "주간 논문"
        guides.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, paths.LIBRARY / "내 Vault")
        code = (f"import json, sys; sys.path.insert(0, {str(SCRIPTS)!r})\n"
                "import weekly_paper as w\n"
                "print(json.dumps([vars(p) | {'guide_dir': [p.guide_dir({}), p.guide_dir({'guide_dir': sys.argv[1]})], 'base': w.BASE} for p in (w.P, w.Paths())],"
                " default=str))")
        r = subprocess.run([sys.executable, "-B", "-c", code, str(guides)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        root, weekly = common.ROOT, paths.RECORDS / "weekly"
        want = {"root": root, "workspace": paths.LIBRARY, "cache": paths.RECORDS, "runs": paths.RECORDS / "runs", "weekly": weekly,
                "progress": weekly / "progress.jsonl", "lock": weekly / "lock", "papers": paths.PAPERS, "_notes": paths.EXPORTS, "web": paths.WEB, "tutor_plan": paths.CONFIG / "weekly-tutor.yaml",
                "curriculum": paths.CONFIG / "curriculum.yaml", "prompt": root / "config" / "prompts" / "guide.md",
                "paper_run": root / "scripts" / "paper_run.py", "_guide_dir": None, "guide_dir": [paths.EXPORTS / "weekly", guides], "base": paths.LIBRARY}
        want = json.loads(json.dumps(want, default=str))
        for name, got in zip(("P", "Paths()"), json.loads(r.stdout), strict=True):
            self.assertEqual(got, want, name)
        with self.assertRaises(SystemExit) as cm:                                         # 상대 경로는 엉뚱한 곳에 쓰지 않게 멈춘다
            wp.Paths().guide_dir({"guide_dir": "주간 논문"})
        self.assertIn("절대 경로", str(cm.exception))
        home = Path.home()
        if guides.is_relative_to(home):                                                   # ~ 허용(임시 폴더가 홈 아래일 때만 확인할 수 있다)
            self.assertEqual(wp.Paths().guide_dir({"guide_dir": "~/" + guides.relative_to(home).as_posix()}), guides)

    @unittest.skipIf(os.name == "nt", "주간 학습은 macOS·Linux 전용")
    def test_weekly_temp_paths_stay_in_temp(self):
        """weekly_paper.Paths(임시 …)의 모든 위치가 임시 아래이고, 실제로 쓰는 파일도 거기에만 생긴다."""
        with tempfile.TemporaryDirectory(prefix="paths-") as d:
            tmp = Path(d).resolve()
            p = wp.Paths(tmp / "pipeline", tmp / "ws", curriculum=tmp / "ws" / "curriculum.yaml")
            for k, v in vars(p).items():
                if v is not None:
                    self.assertTrue(v.is_relative_to(tmp), f"Paths.{k} = {v}")
            self.assertTrue(p.guide_dir({}).is_relative_to(tmp), p.guide_dir({}))
            real, wp.P = wp.P, p
            try:
                self.assertTrue(wp.sidecar_path(p.guide_dir({}) / "x.md").is_relative_to(tmp))
                wp.log_progress(cmd="시험")
                with wp.Lock("시험"):
                    pass
            finally:
                wp.P = real
            made = {f.relative_to(tmp).as_posix() for f in tmp.rglob("*") if f.is_file()}
            self.assertEqual(made, {"pipeline/cache/weekly/progress.jsonl", "pipeline/cache/weekly/lock"})

    def test_examples_are_usable(self):
        """설치가 복사하는 예시(test_library도 복사해 둔다)가 코드가 요구하는 형식이다."""
        self.assertIn("아직 정하지 않았다", pr.research_summary())
        self.assertIn("### 3.1 공통 필드", pr.codebook("fields"))
        criteria, profile = pr.codebook("pass1")
        self.assertTrue(criteria.startswith("## 2. 관련도 판정 기준"))
        self.assertTrue(profile.startswith("| 항목 | 내용 |"))                                  # 연구 프로필은 제목 줄 없이 본문만

    def test_missing_settings_never_fall_back_to_examples(self):
        for name, call in (("research.md", pr.research_summary), ("codebook.md", lambda: pr.codebook("fields"))):
            own = paths.CONFIG / name
            away = own.rename(own.with_suffix(".away"))
            self.addCleanup(away.rename, own)
            with self.assertRaises(pr.StageError) as cm:
                call()
            self.assertIn("install을 다시 실행", cm.exception.detail)
        with self.assertRaises(RuntimeError) as cm:
            paper_settings.load(paths.CONFIG / "없음.yaml", paths.LIBRARY, paths.REPO)
        self.assertIn("install을 다시 실행", str(cm.exception))


class LibraryTests(unittest.TestCase):
    """자료 폴더가 없거나 설정이 틀리면 멈추고 아무 파일도 만들지 않는다."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="경로 시험 ")                              # 공백과 한글
        self.addCleanup(tmp.cleanup)
        self.lib = Path(tmp.name).resolve() / "내 자료"

    def make(self):
        for d in FOLDERS:
            (self.lib / d).mkdir(parents=True)
        shutil.copy(paths.EXAMPLES / "settings.yaml", self.lib / "config")

    def run_py(self, code, lib=None):
        """-X utf8: paper-run.bat·start.bat처럼 UTF-8 모드로(Windows 파이프의 cp1252로 한글을 못 찍지 않게)."""
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")} | {"PAPER_STUDY_LIBRARY": str(lib or self.lib)}
        before = sorted(self.lib.parent.rglob("*"))
        r = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", f"import sys; sys.path.insert(0, {str(SCRIPTS)!r})\n{code}"], env=env, cwd=self.lib.parent,
                           capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(sorted(self.lib.parent.rglob("*")), before)                      # 새 파일 없음
        return r

    def test_missing_library_stops(self):
        r = self.run_py("import paper_run")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("install", r.stderr)
        self.assertIn("PAPER_STUDY_LIBRARY", r.stderr)
        self.make()
        shutil.rmtree(self.lib / "records")
        self.assertIn("records 폴더가 없다", self.run_py("import paper_run").stderr)
        (self.lib / "records").write_text("", encoding="utf-8")                           # 폴더가 아니라 파일
        self.assertIn("records 폴더가 없다", self.run_py("import paper_run").stderr)
        self.assertIn("절대 경로여야 한다", self.run_py("import paper_run", lib="relative/x").stderr)

    @unittest.skipIf(os.name == "nt", "심볼릭 링크를 만든다(Windows의 정션과 같은 자리)")
    def test_links_stop_the_start(self):
        out = self.lib.parent / "밖"
        out.mkdir()
        self.make()
        for place in ("records", "web", "config", "results", "papers", "notes", "records/runs", "results/runs", "records/_logs", "web/jobs", "config/.env", "config/research.md"):
            p = self.lib / place
            kept = p.rename(self.lib.parent / "보관") if p.exists() else None
            p.symlink_to(out / "x" if p.suffix else out)
            r = self.run_py("import paper_run")
            self.assertNotEqual(r.returncode, 0, place)
            self.assertIn("링크", r.stderr, place)
            p.unlink()
            if kept:
                kept.rename(p)
        for mine in ("results/hong2025.md", "notes/내 노트.md", "papers/a.pdf"):              # 사용자가 두는 파일은 링크여도 막지 않는다
            (self.lib / mine).symlink_to(out)
        self.assertEqual(self.run_py("import paper_run").returncode, 0)
        real = self.lib.rename(self.lib.parent / "진짜")
        self.lib.symlink_to(real)
        self.assertIn("링크", self.run_py("import paper_run").stderr)

    def test_right_library_uses_own_folders(self):
        self.make()
        r = self.run_py("import paper_run as p; print(p.CACHE, p.PAPERS, p.OUT_RUNS, p.EXPORT_DIR, sep='\\n')")
        self.assertEqual(r.returncode, 0, r.stderr)
        for line in r.stdout.splitlines():
            self.assertTrue(Path(line).is_relative_to(self.lib), line)

    def test_settings_are_checked(self):
        self.make()
        f = self.lib / "config" / "settings.yaml"
        vault = self.lib / "옵시디언 폴더"
        vault.mkdir()
        f.write_text(f'notes_dir: "{vault.as_posix()}"\nclaude_model: "sonnet"\n', encoding="utf-8")
        r = self.run_py("import paper_run as p; print(p.EXPORT_DIR); print(p.DEFAULTS['claude_model'], p.DEFAULTS['codex_model'])")
        self.assertEqual(r.stdout.splitlines(), [str(vault), "sonnet gpt-6.1-sol"], r.stderr)
        for bad, word in (("claude_modle: opus", "모르는 칸: claude_modle"), ("claude_model: -x", "모델 이름이 아니다"), ("claude_model: 5", "글자여야 하는 칸"),
                          ("codex_effort: max", "codex_effort"), ("notes_dir: /no/such/folder", "이미 있는 폴더"), ("notes_dir: rel", "이미 있는 폴더"),
                          ("claude_command: ../x", "명령 이름이나 절대 경로"), ("- a", "'이름: 값' 형식"), ("a: [", "읽지 못했다")):
            f.write_text(bad, encoding="utf-8")
            r = self.run_py("import paper_run")
            self.assertNotEqual(r.returncode, 0, bad)
            self.assertIn(word, r.stderr, bad)
        f.write_text("", encoding="utf-8")                                                # 빈 파일은 기본값
        self.assertEqual(self.run_py("import paper_run").returncode, 0)

    def test_place_fields(self):
        """판 2 위치 칸: 정한 폴더를 그대로 쓰고, 칸 하나씩 틀리면(없는 폴더·상대 경로·링크·설치 폴더 안 일반 폴더·겹침) 멈춘다."""
        self.make()
        out = self.lib.parent / "다른 디스크" / "논문 공부"
        given = {k: out / name for k, name in (("papers_dir", "PDF 모음"), ("records_dir", "실행 기록"), ("results_dir", "결과 노트"),
                                               ("web_dir", "웹 상태"), ("notes_dir", "Obsidian Vault/논문"))}
        for k, d in given.items():
            (d / "runs" if k == "results_dir" else d).mkdir(parents=True)
        (given["records_dir"] / "runs").mkdir()                                            # 겹침 시험에서 results_dir로 쓴다
        for d in ("papers", "records", "results", "notes", "web"):                       # 정한 칸의 기본 폴더는 없어도 된다
            shutil.rmtree(self.lib / d)
        f = self.lib / "config" / "settings.yaml"
        text = "settings_version: 2\n" + "".join(f'{k}: "{v.as_posix()}"\n' for k, v in given.items())
        f.write_text(text, encoding="utf-8")
        show = "import paper_run as p, paper_paths as q; print(q.PAPERS, q.RECORDS, q.NOTES, q.WEB, q.EXPORTS, p.CACHE, p.OUT_RUNS, p.EXPORT_DIR, sep='\\n')"
        r = self.run_py(show)
        self.assertEqual(r.stdout.splitlines(), [str(given[k]) for k in ("papers_dir", "records_dir", "results_dir", "web_dir", "notes_dir")]
                         + [str(given["records_dir"]), str(given["results_dir"] / "runs"), str(given["notes_dir"])], r.stderr)
        home = Path.home()
        if given["web_dir"].is_relative_to(home):                                        # ~ 허용(임시 폴더가 홈 아래일 때만 확인할 수 있다)
            f.write_text(text.replace(given["web_dir"].as_posix(), "~/" + given["web_dir"].relative_to(home).as_posix()), encoding="utf-8")
            self.assertEqual(self.run_py(show).stdout.splitlines()[3], str(given["web_dir"]))
        link = out / "링크"
        link.symlink_to(given["web_dir"])
        bad = {"papers_dir": (out / "없는 폴더", "이미 있는 폴더의 절대 경로"), "records_dir": ("상대/경로", "이미 있는 폴더의 절대 경로"),
               "web_dir": (link, "링크"), "notes_dir": (paths.REPO / "paper-pipeline" / "config", "설치 폴더 안의 일반 폴더"),
               "results_dir": (given["records_dir"], "records_dir와 results_dir가 같거나")}
        for k, (v, word) in bad.items():
            f.write_text(text.replace(f'{k}: "{given[k].as_posix()}"', f'{k}: "{Path(v).as_posix()}"'), encoding="utf-8")
            r = self.run_py("import paper_run")
            self.assertNotEqual(r.returncode, 0, k)
            self.assertIn(word, r.stderr, k)
            self.assertIn(str(f), r.stderr, k)                                              # 어느 파일인지
        no_runs = out / "runs 없는 결과"
        no_runs.mkdir()
        f.write_text(text.replace(given["results_dir"].as_posix(), no_runs.as_posix()), encoding="utf-8")
        self.assertIn("results_dir 안에 runs 폴더가 없다", self.run_py("import paper_run").stderr)    # 설치를 다시 하라는 잘못된 안내가 아니다
        inner = given["web_dir"] / "기록"                                                 # 한쪽이 다른 쪽 안
        inner.mkdir()
        f.write_text(text.replace(given["records_dir"].as_posix(), inner.as_posix()), encoding="utf-8")
        self.assertIn("records_dir와 web_dir가 같거나", self.run_py("import paper_run").stderr)
        f.write_text(text.replace(f'papers_dir: "{given["papers_dir"].as_posix()}"', 'papers_dir: ""'), encoding="utf-8")
        self.assertIn("papers 폴더가 없다", self.run_py("import paper_run").stderr)       # 비운 칸은 자료 폴더 안 기본 자리(없으면 멈춤)
        r = self.run_py("import paper_run", lib=paths.REPO / "paper-pipeline")            # 자료 폴더를 설치 폴더 안 코드 폴더로 잘못 정함
        self.assertIn("설치 폴더 안의 일반 폴더", r.stderr)

    def test_copy_without_config(self):
        """scripts만 복사한 사본: config가 없으면 멈추고, 다른 설치 폴더의 config를 집어도 멈춘다."""
        self.make()
        repo = self.lib.parent / "사본"
        shutil.copytree(SCRIPTS, repo / "paper-pipeline" / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")} | {"PAPER_STUDY_LIBRARY": str(self.lib)}
        go = lambda extra: subprocess.run([sys.executable, "-B", "-c", "import common"], cwd=repo / "paper-pipeline" / "scripts", env=env | extra,   # noqa: E731
                                          capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertIn("No module named 'paper_paths'", go({}).stderr)
        self.assertIn("RuntimeError: common:", go({"PYTHONPATH": str(paths.REPO / "config")}).stderr)


class SettingsValueTests(unittest.TestCase):
    def places(self, lib):
        return {k: lib / name for k, name in paper_settings.PLACES.items()}

    def test_example_equals_defaults(self):
        got = paper_settings.load(paths.EXAMPLES / "settings.yaml", paths.LIBRARY, paths.REPO)
        self.assertEqual(got, paper_settings.DEFAULTS | self.places(paths.LIBRARY) | {"settings_version": paper_settings.VERSION, "notice": "", "written": ()})

    def test_release_v1_file_keeps_the_same_places(self):
        """고정본: 배포본(9020b7d)이 복사한 판 1 설정 파일을 그대로 두면 판 1과 같은 자리를 쓰고, 새 칸을 한 번 알린다."""
        v1 = PROJECT / "tests" / "fixtures" / "settings-v1-rel-9020b7d.yaml"
        got = paper_settings.load(v1, paths.LIBRARY, paths.REPO)
        self.assertEqual({k: got[k] for k in paper_settings.PLACES}, self.places(paths.LIBRARY))
        self.assertEqual({k: got[k] for k in ("claude_command", "claude_model", "codex_command", "codex_model", "codex_effort")},
                         {"claude_command": "claude", "claude_model": "opus", "codex_command": "codex", "codex_model": "gpt-6.1-sol", "codex_effort": "high"})
        self.assertEqual(got["settings_version"], 1)
        self.assertIn("설정 판 1(코드 판 3): 새 칸 papers_dir·records_dir·results_dir·web_dir는 비어 있어 기본 자리를 쓴다", got["notice"])
        self.assertEqual(got["agy_command"], "")                                # 판 3 칸: 비면 agy 꺼짐(= 판 2까지의 동작)
        self.assertIn("새 칸 agy_command는 비어 있어 기본값(꺼짐)을 쓴다", got["notice"])

    def test_v2_file_keeps_agy_off(self):
        """판 2 파일(agy_command 없음)은 agy 꺼짐 + 한 번 알림. 판 3 파일의 빈 agy_command는 알림 없이 꺼짐, 적은 값은 명령으로 검사한다."""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "settings.yaml"
            f.write_text("settings_version: 2\n", encoding="utf-8")
            got = paper_settings.load(f, paths.LIBRARY, paths.REPO)
            self.assertEqual((got["agy_command"], got["settings_version"]), ("", 2))
            self.assertEqual(got["notice"], "설정 판 2(코드 판 3): 새 칸 agy_command는 비어 있어 기본값(꺼짐)을 쓴다. 맞으면 settings.yaml 맨 위에 settings_version: 3 을 더한다")
            f.write_text('settings_version: 3\nagy_command: ""\n', encoding="utf-8")
            got = paper_settings.load(f, paths.LIBRARY, paths.REPO)
            self.assertEqual((got["agy_command"], got["notice"]), ("", ""))
            f.write_text('settings_version: 3\nagy_command: "agy"\n', encoding="utf-8")
            self.assertEqual(paper_settings.load(f, paths.LIBRARY, paths.REPO)["agy_command"], "agy")
            f.write_text('settings_version: 3\nagy_command: "agy; rm"\n', encoding="utf-8")
            with self.assertRaises(RuntimeError) as cm:
                paper_settings.load(f, paths.LIBRARY, paths.REPO)
            self.assertIn("agy_command는 명령 이름이나 절대 경로여야 한다", str(cm.exception))

    def test_versions(self):
        """판 4(이 코드보다 새 판)·숫자가 아닌 판은 멈춘다. 새 칸은 이전 동작과 같은 기본값을 가진다(그래서 REQUIRED_SINCE가 비어 있다)."""
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "settings.yaml"
            for text, word in (("settings_version: 4\nfuture_place: x\n", "모르는 칸: future_place"), ("settings_version: 4\n", "코드보다 새 판"),
                               ('settings_version: "2"\n', "숫자여야"), ("settings_version: true\n", "숫자여야"), ("settings_version: 0\n", "숫자여야")):
                f.write_text(text, encoding="utf-8")
                with self.assertRaises(RuntimeError, msg=text) as cm:
                    paper_settings.load(f, paths.LIBRARY, paths.REPO)
                self.assertIn(word, str(cm.exception), text)
            f.write_text("settings_version: 1\npapers_dir: \"\"\n", encoding="utf-8")
            self.assertIn("새 칸 records_dir·results_dir·web_dir는", paper_settings.load(f, paths.LIBRARY, paths.REPO)["notice"])
            self.assertEqual(paper_settings.REQUIRED_SINCE, {})
            with mock.patch.dict(paper_settings.REQUIRED_SINCE, {"papers_dir": 2}):
                f.write_text("settings_version: 2\n", encoding="utf-8")
                with self.assertRaises(RuntimeError) as cm:
                    paper_settings.load(f, paths.LIBRARY, paths.REPO)
                self.assertIn('반드시 적는 칸이 비었다: papers_dir. 예: papers_dir: "<값>"', str(cm.exception))
                f.write_text("papers_dir: \"\"\n", encoding="utf-8")                    # 판 1 파일은 그 칸이 없어도 된다
                self.assertEqual(paper_settings.load(f, paths.LIBRARY, paths.REPO)["settings_version"], 1)

    def test_repo_place_names(self):
        repo = Path("/설치 폴더/paper-study")
        for p, ok in (("/밖/기록", True), ("/설치 폴더/기록", True), ("library/records", True), ("library", True), ("paper-pipeline/cache", True),
                      ("paper-pipeline/cache/runs", True), ("paper-workspace/data", True), ("", False), ("paper-pipeline", False),
                      ("paper-pipeline/config", False), ("paper-workspace/data2", False), ("librarything", False), ("config", False)):
            self.assertEqual(paper_settings.repo_place_ok(repo / p if not p.startswith("/") else Path(p), repo), ok, p)


class WriteTests(unittest.TestCase):
    def test_writes_go_through_paper_os(self):
        """쓰기 열기는 paper_os(최종 경로 확인)를 거친다. os.fdopen은 paper_os.open_nofollow가 연 것을 감쌀 때만 쓴다."""
        bad = re.compile(r"(?<!paper_os)\.write_(?:text|bytes)\(|(?<![\w.])open\([^)\n]*[\"'][waxr]?b?[wax+]b?\+?[\"']|\.open\([\"'][wax]|os\.open\([^)\n]*O_(?:WRONLY|RDWR|CREAT)|shutil\.(?:copy|move)|os\.rename\(|(?<!paper_os)\.(?:replace|rename)\((?:tmp|dst|out)")
        hook = paths.REPO / "paper-pipeline" / "scripts" / "bash_gate.py"   # 무인 실행 훅: 다른 모듈을 불러오지 않는다(불러오다 실패하면 훅이 통째로 실패한다). 판정 기록만 덧붙인다
        found = [f"{f.relative_to(paths.REPO)}:{n}" for d in ("paper-pipeline/scripts", "paper-workspace/app", "setup") for f in sorted((paths.REPO / d).glob("*.py"))
                 if f != hook for n, line in enumerate(f.read_text("utf-8").splitlines(), 1) if bad.search(line)]
        self.assertEqual(found, [])


class ScatterTests(unittest.TestCase):
    def test_no_new_place_computes_paths(self):
        found = path_scan.scan(PROJECT, sorted((PROJECT / "scripts").rglob("*.py")))
        self.assertEqual(dict(found), {k: v for k, v in ALLOWED.items() if v}, "위치는 config/paper_paths.py에서 가져다 쓴다")

    def test_scan_catches(self):
        """검사 함수가 실제로 잡는지: 위치를 스스로 계산하는 방식과 그 변형."""
        bad = {"a.py": 'W = ROOT.parent.parent.parent', "b.py": 'X = W / "library" / "x"', "c.py": 'P = f"{W}/library/papers"',
               "d.py": 'W = Path(__file__).resolve().parents[3]', "e.py": 'W = os.path.dirname(os.path.dirname(x))',
               "f.py": 'W = os.environ["PAPER_STUDY_LIBRARY"]', "g.py": 'C = ROOT / "records"', "h.py": 'W = ROOT / ".." / "x"',
               "i.py": 'W = Path(__file__).resolve().parent.parent.parent', "j.py": 'root = here.parent.parent', "k.py": 'N = pr.OUT_RUNS.parent',
               "l.py": 'V = open("../../notes/x.md")', "m.py": 'C = ROOT.joinpath("records", "runs")'}
        good = {"ok1.py": '"""library/ 설명"""\ndef f():\n    """records 설명"""  # notes\n    return p.parent',
                "ok2.py": 'ROOT = Path(__file__).resolve().parent.parent'}
        with tempfile.TemporaryDirectory() as d:
            for name, text in (bad | good).items():
                (Path(d) / name).write_text(text, encoding="utf-8")
            found = path_scan.scan(Path(d), sorted(Path(d).glob("*.py")))
        self.assertEqual({k[0] for k in found}, set(bad))


class ResultPathTests(unittest.TestCase):
    """결과 폴더를 옮긴 뒤 기록의 옛 절대 경로를 run 폴더 기준으로 바꿔 읽는 규칙(common.result_path). 바뀌는 것은 기록 out_dir(이름 = run_id)과
    이름이 run_id인 폴더 바로 아래 파일뿐이고, 범위 밖·'..'·다른 run·Windows 드라이브 꼴 이름·해석할 수 없는 기록은 기록 경로로 돌아가지 않고
    ValueError다. results 없음(시험 기록)은 기록 out_dir의 부모가 결과 폴더다. 링크는 지금 결과 폴더 아래 run 폴더·파일에서 거절한다."""
    OLD = "/old/Outputs/paper-pipeline/claude/runs"                 # 옛 결과 폴더 꼴(지어낸 절대 경로)
    NEW = Path("/new/library/results/runs")

    def state(self, rid):
        return {"run_id": rid, "out_dir": f"{self.OLD}/{rid}"}

    def test_out_dir_and_files_right_under_it_move(self):
        for rid, names in (("20261118-192900-toy2026x", ["toy2026x.md", "report.md"]),                      # read·verify
                           ("20261124-235504-toy2026x-explain", ["toy2026x-explain.md"]),
                           ("20261126-055438-toy2026x-translate", ["toy2026x-ko.json", "toy2026x-ko.md"]),
                           ("20261120-101500-홍길동2020국내", ["홍길동2020국내.md"])):                         # 한글 citekey
            st = self.state(rid)
            with self.subTest(rid=rid):
                self.assertEqual(common.result_path(st, self.NEW, st["out_dir"]), self.NEW / rid)
                for name in names:
                    self.assertEqual(common.result_path(st, self.NEW, f"{st['out_dir']}/{name}"), self.NEW / rid / name)
                    mid = f"/mid/library/results/runs/{rid}/{name}"                         # 옮긴 뒤 이어 하기로 새 자리에 적힌 파일 → 또 옮겨도 찾는다
                    self.assertEqual(common.result_path(st, self.NEW, mid), self.NEW / rid / name)

    def test_paths_outside_the_rule_are_refused(self):
        """규칙 밖은 기록 경로를 돌려주지 않고 거절한다(옛 자리를 대신 읽지 않는다). 돌려주는 경로는 늘 결과 폴더 아래다."""
        rid = "20261118-195818-toy2026x"
        st = self.state(rid)
        for path in ("/old/Papers/toy2026x.pdf",                     # PDF(부르는 쪽이 넘기지 않는다)
                     "/old/paper-pipeline/cache/runs/_inputs/toy2026x-05판-사본.md",   # verify 입력 노트
                     f"{st['out_dir']}/sub/toy2026x.md", f"{st['out_dir']}/..", f"{st['out_dir']}/../other.md",
                     f"{self.OLD}/20261118-192900-toy2026x/toy2026x.md",                        # 다른 run 폴더
                     f"{self.OLD}/toy2026x.md", "toy2026x.md", "", None, f"{st['out_dir']}/C:x.md"):   # 마지막: Windows 드라이브 꼴 이름
            with self.subTest(path=path), self.assertRaises(ValueError):
                common.result_path(st, self.NEW, path)
        for bad in ({"run_id": "other-id", "out_dir": st["out_dir"]}, {"run_id": "..", "out_dir": f"{self.OLD}/.."},
                    {"run_id": ".", "out_dir": f"{self.OLD}/."}, {"run_id": "", "out_dir": "/"}, {"run_id": rid, "out_dir": ""},
                    {"run_id": rid}, {"out_dir": st["out_dir"]}, {"run_id": None, "out_dir": None},
                    {"run_id": "C:", "out_dir": f"{self.OLD}/C:"}, {"run_id": "a/b", "out_dir": f"{self.OLD}/a/b"},
                    {"run_id": rid, "out_dir": f"{self.OLD}/{rid}/.."}, {"run_id": rid, "out_dir": "/old/Outputs/paper-pipeline/claude"}):
            for results in (self.NEW, None):
                with self.subTest(state=bad, results=results), self.assertRaises(ValueError):    # 기록이 규칙에 맞지 않으면 거절
                    common.result_path(bad, results, f"{bad.get('out_dir')}/toy2026x.md")
        # 시험 기록(results 없음): 기록 out_dir의 부모가 결과 폴더(옛 자리 그대로가 아니라 같은 규칙)
        self.assertEqual(common.result_path(st, None, f"{st['out_dir']}/toy2026x.md"), Path(f"{st['out_dir']}/toy2026x.md"))
        self.assertEqual(common.result_path(st, None, f"/mid/runs/{rid}/toy2026x.md"), Path(f"{st['out_dir']}/toy2026x.md"))

    def test_links_under_results_are_refused(self):
        """지금 결과 폴더 아래 run 폴더(부모)·파일이 링크이면 거절한다. 링크 대상 파일의 해시가 맞아도 위치 검사를 대신하지 않는다.
        결과 폴더 자체가 링크(사용자가 다른 디스크에 둔 경우)인 것은 괜찮다."""
        rid = "20261118-192900-toy2026x"
        st = self.state(rid)
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            res, outside = t / "results" / "runs", t / "outside" / rid
            outside.mkdir(parents=True)
            (outside / "toy2026x.md").write_text("밖", "utf-8")
            res.mkdir(parents=True)
            (res / rid).symlink_to(outside, target_is_directory=True)                 # 부모 run 폴더가 결과 폴더 밖으로 가는 링크
            for path in (st["out_dir"], f"{st['out_dir']}/toy2026x.md"):
                with self.subTest(parent_link=path), self.assertRaisesRegex(ValueError, "링크"):
                    common.result_path(st, res, path)
            (res / rid).unlink()
            (res / rid).mkdir()
            (res / rid / "toy2026x.md").symlink_to(outside / "toy2026x.md")            # 파일 링크
            with self.assertRaisesRegex(ValueError, "링크"):
                common.result_path(st, res, f"{st['out_dir']}/toy2026x.md")
            (res / rid / "report.md").write_text("r", "utf-8")
            self.assertEqual(common.result_path(st, res, f"{st['out_dir']}/report.md"), res / rid / "report.md")
            (t / "linked").symlink_to(res, target_is_directory=True)
            self.assertEqual(common.result_path(st, t / "linked", f"{st['out_dir']}/report.md"), t / "linked" / rid / "report.md")

    def test_not_moved_yet_gives_the_same_place(self):
        """옮기기 전(기록 out_dir가 지금 결과 폴더 아래)에는 바뀌는 것이 없다."""
        rid = "20261118-192900-toy2026x"
        st = {"run_id": rid, "out_dir": str(pr.OUT_RUNS / rid)}
        self.assertEqual(common.result_path(st, pr.OUT_RUNS, f"{st['out_dir']}/report.md"), pr.OUT_RUNS / rid / "report.md")


if __name__ == "__main__":
    unittest.main()
