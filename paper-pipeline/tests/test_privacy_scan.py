"""개인 정보 검사(tools/privacy_scan.py): 추적 파일에 일반 꼴(홈 경로·이메일·토큰·UUID·32자리 ID·사설 주소·추적되면 안 되는 자리)이 0건,
찾는 함수가 실제로 잡는지, 찾은 글을 가려서 찍는지, 개인 낱말을 자료 폴더에서 만드는지. CI에서도 돈다(개인 목록 없이). 값은 모두 지어낸 것이다."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import paper_paths

spec = importlib.util.spec_from_file_location("privacy_scan", paper_paths.REPO / "tools" / "privacy_scan.py")
ps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ps)
HAS_GIT = shutil.which("git") is not None and (paper_paths.REPO / ".git").exists()
# 이 파일도 검사 대상이라, 잡혀야 하는 가짜 값은 글자를 나눠 적는다
MAIL = "real.person" + "@" + "gmail.com"
HOME = "/Us" + "ers/kimreal"
HEX = "0123456789abcdef" * 2
UUID = "-".join(("1b2c3d4e", "0000", "4abc", "8def", "0123456789ab"))


class TreeTests(unittest.TestCase):
    @unittest.skipUnless(HAS_GIT, "git 저장소가 아님(zip으로 받은 폴더)")
    def test_tracked_tree_has_no_generic_findings(self):
        found = ps.scan_files(ps.tracked(), {})
        self.assertEqual(found, [], "개인 정보로 보이는 글이 추적 파일에 있다(가려서 보임)")

    @unittest.skipUnless(HAS_GIT, "git 저장소가 아님(zip으로 받은 폴더)")
    def test_no_private_places_are_tracked(self):
        names = subprocess.run(["git", "-C", str(paper_paths.REPO), "ls-files"], capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual([n for n in names if ps.TRACKED_BAD.search(n)], [])
        self.assertTrue(any(n.endswith("AGENTS.md") for n in names))


class DetectorTests(unittest.TestCase):
    def kinds(self, text, name="x.py"):
        return sorted({k for k, _, _ in ps.generic(text, name=name)})

    def test_catches_each_kind(self):
        cases = {"home": HOME + "/Documents/a.pdf", "email": "mail me: " + MAIL,
                 "token": "NOTION_TOKEN=secret_" + "A1b2C3" * 6, "uuid": "id " + UUID,
                 "hex32": f"db {HEX} end", "private_ip": "server 192.168.77.31 up"}
        for kind, text in cases.items():
            self.assertEqual(self.kinds(text), [kind], text)
        self.assertEqual(self.kinds("C:" + "\\Users\\kimreal\\paper-study"), ["home"])
        self.assertEqual(self.kinds("/ho" + "me/kimreal/x"), ["home"])

    def test_placeholders_and_fakes_pass(self):
        for text in ("/Users/hong/x", r"C:\Users\홍길동\paper-study", "C:\\Users\\<이름>\\paper-study", "/Users/someone/paper-study", "/home/runner/work",
                     "noreply@example.invalid", "a@b.example.org", "pw@packages.example.invalid", "x@users.noreply.github.com",
                     "sha256:" + "ab" * 32, "192.168.0.0/16", "10.0.0.0/8", "100.64.0.0/10"):
            self.assertEqual(self.kinds(text), [], text)
        self.assertEqual(self.kinds("LAN 192.168.77.31", name="paper-workspace/tests/test_lan.py"), [])     # 시험 폴더의 주소는 가짜로 본다

    def test_tracked_bad_places(self):
        for n in (".claude/settings.json", "paper-pipeline/.claude/settings.json", "paper-pipeline/.codex/hooks.json", ".env", "library/config/x.yaml",
                  "academic-research-skills/README.md", "a/b.local.md", ".env.local"):
            self.assertTrue(ps.TRACKED_BAD.search(n), n)
        for n in ("AGENTS.md", "config/examples/settings.yaml", "paper-pipeline/scripts/paper_run.py", "README.md"):
            self.assertFalse(ps.TRACKED_BAD.search(n), n)

    def test_findings_are_masked(self):
        secret = MAIL
        found = ps.scan_text("f.md", f"줄1\n줄2 {secret}\n", {"비밀 연구 주제": "research.md"})
        self.assertEqual(found, [("f.md", 2, "email", "re…(21자)")])
        found = ps.scan_text("f.md", "앞\n비밀 연구 주제를 적음", {"비밀 연구 주제": "research.md"})
        self.assertEqual(found, [("f.md", 2, "개인 낱말(research.md)", "비밀…(8자)")])
        out = io.StringIO()
        with mock.patch.object(ps, "tracked", return_value=[("doc.md", f"x {secret}".encode())]), contextlib.redirect_stdout(out):
            self.assertEqual(ps.main(["--no-personal"]), 1)
        self.assertNotIn(secret, out.getvalue())
        self.assertIn("1건", out.getvalue())

    def test_binary_sees_terms_home_and_email_only(self):
        pdf = b"%PDF-1.7\n<< /Author (Kim Real) /Producer (x) >>\nxmp: " + HOME.encode() + b"/a \xff\xfe " + HEX.encode()
        found = ps.scan_files([("paper-workspace/tests/fixtures/demo/x.pdf", pdf)], {"kim real": "저자"})
        self.assertEqual(sorted(k for _, _, k, _ in found), ["home", "개인 낱말(저자)"])

    def test_zip_names_and_comments(self):
        with tempfile.TemporaryDirectory() as d:
            z = Path(d) / "a.zip"
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("paper-study/kimreal2025secret.pdf", b"%PDF")
                f.comment = b"made by " + MAIL.encode()
            kinds = sorted(k for _, _, k, _ in ps.scan_zip(z, {"kimreal2025secret": "citekey"}))
        self.assertEqual(kinds, ["email", "파일 이름 개인 낱말(citekey)"])

    def test_zip_forbidden_places_under_top_folder(self):
        """zip의 최상위 폴더(git archive --prefix)를 떼고 금지 자리를 본다. 최상위 폴더 자체가 금지 이름이어도 잡는다."""
        bad = ("library/config/settings.yaml", "academic-research-skills/private.md", "paper-pipeline/.claude/settings.json")
        with tempfile.TemporaryDirectory() as d:
            for prefix in ("paper-study/", "library/"):
                z = Path(d) / f"z{len(prefix)}.zip"
                with zipfile.ZipFile(z, "w") as f:
                    f.writestr(prefix + "README.md", b"ok")
                    for n in bad:
                        f.writestr(prefix + n, b"x")
                got = {n for n, _, k, _ in ps.scan_zip(z, {}) if k == "추적되면 안 되는 자리"}
                want = {prefix + n for n in bad} | ({prefix + "README.md"} if prefix == "library/" else set())
                self.assertEqual(got, want, prefix)
            z = Path(d) / "vendor.zip"                                                          # 바깥 부품 사본 예외도 뗀 경로로
            with zipfile.ZipFile(z, "w") as f:
                f.writestr("paper-study/paper-workspace/app/static/vendor/x.js", UUID.encode())
                f.writestr("paper-study/README.md", b"ok")
            self.assertEqual(ps.scan_zip(z, {}), [])

    def test_zip_without_single_top_folder_is_refused(self):
        """맨 위가 폴더 하나가 아니면(체크섬·__MACOSX 동봉, 최상위 폴더 없음, 빈 zip) 금지 자리를 놓칠 수 있어 0건이 아니라 종료 2."""
        bad = ("paper-study/library/config/settings.yaml", "paper-study/academic-research-skills/private.md")
        with tempfile.TemporaryDirectory() as d:
            for i, names in enumerate((bad + ("SHA256SUMS",), bad + ("__MACOSX/._paper-study",), ("README.md", "library/x.yaml"), ())):
                z = Path(d) / f"r{i}.zip"
                with zipfile.ZipFile(z, "w") as f:
                    for n in names:
                        f.writestr(n, b"x")
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(ps.main(["zip", str(z), "--no-personal"]), 2, names)
                self.assertIn("검사 불완전", err.getvalue(), names)
                self.assertNotIn("0건", out.getvalue(), names)

    @unittest.skipUnless(HAS_GIT, "git 저장소가 아님(zip으로 받은 폴더)")
    def test_git_archive_zip_with_prefix_is_clean(self):
        """배포 zip(git archive --format=zip --prefix=paper-study/)이 추적 트리와 같게 0건이다."""
        with tempfile.TemporaryDirectory() as d:
            z = Path(d) / "paper-study.zip"
            subprocess.run(["git", "-C", str(paper_paths.REPO), "archive", "--format=zip", "--prefix=paper-study/", "-o", str(z), "HEAD"], check=True)
            self.assertEqual(ps.scan_zip(z, {}), [])


class FailClosedTests(unittest.TestCase):
    def test_unreadable_personal_sources_are_not_zero(self):
        """개인 낱말 출처를 읽지 못하면 '0건'(종료 0)이 아니라 실행 오류(2)."""
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ps, "library_path", return_value=Path(d) / "없는 자료"), \
                mock.patch.object(ps, "tracked", return_value=[("a.md", b"x")]), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertEqual(ps.main([]), 2)
        self.assertIn("믿을 수 없다", err.getvalue())

    def test_option_like_targets_and_empty_ranges_are_refused(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ps.main(["commits", "--output=/tmp/x", "--no-personal"])
        with mock.patch.object(ps, "git", return_value=b""), contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ps.main(["commits", "main..dist", "--no-personal"]), 2)        # 검사한 커밋 0개는 통과가 아니다

    def test_nothing_scanned_or_unexpected_error_is_a_run_error(self):
        """추적 파일 0개를 '0건'(0)으로, 예기치 않은 오류를 '찾음'(1)으로 내지 않는다 → 2."""
        for kw in ({"return_value": []}, {"side_effect": OSError(5, "읽기 실패")}):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(ps, "tracked", **kw), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                self.assertEqual(ps.main(["--no-personal"]), 2, kw)
            self.assertNotIn("0건", out.getvalue())
            self.assertIn("실행 오류", err.getvalue())

    def test_broken_personal_sources_are_a_run_error(self):
        """개인 낱말을 만들다 나는 예외(형식이 틀린 설정: 목록, 잘못된 인코딩)도 종료 2와 예외 종류만(Codex 검토 5 L1)."""
        for raw, kind in ((b"- invented\n", "AttributeError"), (b"settings_version: 2\nnotes_dir: \"\xff\xfe\"\n", "UnicodeDecodeError")):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "config").mkdir()
                (Path(d) / "config" / "settings.yaml").write_bytes(raw)
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.object(ps, "library_path", return_value=Path(d)), mock.patch.object(ps, "tracked", return_value=[("a.md", b"x")]), \
                        contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(ps.main([]), 2, kind)
                self.assertEqual(err.getvalue().strip(), f"실행 오류: {kind}")
                self.assertNotIn("0건", out.getvalue())

    def test_binary_utf8_text_is_checked_for_terms(self):
        data = "%PDF xmp <dc:creator>김진짜</dc:creator>".encode("utf-8") + b"\xff"
        self.assertEqual([k for _, _, k, _ in ps.scan_files([("x.pdf", data)], {"김진짜": "수집 설정"})], ["개인 낱말(수집 설정)"])


class OutputTests(unittest.TestCase):
    def test_result_is_printed_when_stdout_is_not_utf8(self):
        """Windows의 파이프(CI)는 cp1252라 한국어 결과 줄을 찍다가 멈춰 0건인데도 종료 1이 났다. 0건은 0, 찾으면 1과 가린 결과가 보여야 한다."""
        with tempfile.TemporaryDirectory() as d:
            for name, data, code in (("paper-study/README.md", b"ok", 0), ("paper-study/메모.md", f"x {MAIL}".encode(), 1)):
                z = Path(d) / f"{code}.zip"
                with zipfile.ZipFile(z, "w") as f:
                    f.writestr(name, data)
                r = subprocess.run([sys.executable, "-B", str(paper_paths.REPO / "tools" / "privacy_scan.py"), "zip", str(z), "--no-personal"],
                                   capture_output=True, env=dict(os.environ, PYTHONIOENCODING="cp1252"), timeout=60)
                out = r.stdout.decode("utf-8")
                self.assertEqual(r.returncode, code, r.stderr.decode("utf-8", "replace"))
                self.assertIn(f"개인 정보 검사: {code}건", out)
                self.assertNotIn(MAIL, out)

class PersonalTermTests(unittest.TestCase):
    def test_terms_come_from_the_library(self):
        with tempfile.TemporaryDirectory(prefix="개인 낱말 ") as d:
            lib = Path(d) / "library"
            (lib / "config" / "sources").mkdir(parents=True)
            (lib / "records").mkdir()
            (lib / "config" / "settings.yaml").write_text('settings_version: 2\nnotes_dir: "~/Documents/내 금고/논문"\n', encoding="utf-8")
            (lib / "records" / "registry.json").write_text(json.dumps({"papers": [
                {"citekey": "kimreal2025secret", "title": "Secret Agents Leaking Bank Data", "authors": ["Realname, Kim", "Lee, A."]}]}), encoding="utf-8")
            (lib / "config" / "curriculum.yaml").write_text("guide_dir: /x/주간\nnotion: {weekly_db: fakeweeklydb01}\nweeks:\n  - {citekey: toyweek2026, title: Weekly Toy Paper Study, authors: [\"Hong, G.\"]}\n", encoding="utf-8")
            (lib / "config" / "sources" / "s.yaml").write_text("period: {from: '2024-11-17'}\nprofessors:\n  - {name: 김진짜, lab_url: \"https://lab.realuniv.ac.kr\"}\n", encoding="utf-8")
            (lib / "config" / "research.md").write_text("## 연구주제 요약\n\n- 주제: 은행 에이전트의 비밀 위험을 잰다\n", encoding="utf-8")
            (lib / "config" / "privacy-terms.txt").write_text("# 주석\n우리학교\n\n", encoding="utf-8")
            with mock.patch.object(ps.subprocess, "run", return_value=mock.Mock(stdout="me@example.invalid\n")):   # git 작성자 이메일(가짜)
                terms, notes = ps.personal_terms(lib)
        for want in ("kimreal2025secret", "secret agents leaking", "agents leaking bank", "realname", "toyweek2026", "weekly toy paper",
                     "fakeweeklydb01", "김진짜", "lab.realuniv.ac.kr", "주제: 은행 에이전트의 비밀 위험을 잰다", "우리학교", "~/documents/내 금고/논문", "me@example.invalid"):
            self.assertTrue(want in terms, want)                                        # 실패해도 낱말 목록을 찍지 않는다
        for not_wanted in ("lee", "# 주석", "https", "2024-11-17"):                    # 짧은 성·주석·주소 조각·날짜는 넣지 않는다
            self.assertFalse(not_wanted in terms, not_wanted)
        self.assertEqual(notes, [])

    def test_missing_library_is_reported_not_silent(self):
        with tempfile.TemporaryDirectory() as d:
            terms, notes = ps.personal_terms(Path(d) / "없음")
        self.assertTrue(any("settings.yaml" in n for n in notes) and any("등록부" in n for n in notes), notes)


if __name__ == "__main__":
    unittest.main()
