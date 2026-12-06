"""weekly_tutor.py(주간 학습의 7일 튜터 계획) 시험. 모델·서버·네트워크 없이 파일만 본다.
튜터 기록은 paper-workspace app/tutor.py 형식(paper-tutor/1)을 흉내 낸 지어낸 것이고, citekey·주소도 지어낸 것이다.
guide·status와 함께 도는 시험은 test_weekly_paper.py(TestTutorPlan)에 있다(그 파일은 Windows에서 모듈째 건너뛴다)."""
import datetime
import json
import os
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import weekly_tutor as wt

D = datetime.date
SID = "20261207-071500-a1b2c3"
MY_TEXT = "내가-쓴-설명-문장"                        # 상태 출력에 나오면 안 되는 사용자 글


def session(n=7, passed=0, skipped=0, reopen=0, questions=False, answers=(), archived=None, sid=SID, ck="toyC2023not", fmt="paper-tutor/1"):
    """app/tutor.py 세션과 같은 칸(주간이 읽는 칸: format·id·citekey·archived·map.concepts[].id·progress[id].status·attempts[].at·
    questions.items[].n·answers[n][].score·at). paper-workspace tests/test_tutor.py의 계약 시험이 같은 칸 목록을 본다."""
    cs = [{"id": f"c{i}", "name": f"개념{i}", "term": f"term{i}", "first": 1, "last": 2, "points": []} for i in range(1, n + 1)]
    kinds = ["passed"] * passed + ["skipped"] * skipped + ["reopen"] * reopen
    prog = {}
    for i, c in enumerate(cs):
        st = kinds[i] if i < len(kinds) else "todo"
        tries = [{"at": f"2026-12-{8 + min(i, 2):02d}T20:00:{i:02d}", "text": MY_TEXT, "status": "passed"}] if st == "passed" else []
        prog[c["id"]] = {"status": st, "attempts": tries}
    s = {"format": fmt, "id": sid, "citekey": ck, "archived": archived, "map": {"concepts": cs} if n else None, "progress": prog,
         "questions": {"items": [{"n": k, "question": "질문", "answer": "모범", "rubric": []} for k in range(1, 11)]} if questions else None,
         "answers": {}}
    for k, score in answers:
        s["answers"].setdefault(str(k), []).append({"at": f"2026-12-11T21:{k:02d}:00", "text": MY_TEXT, "score": score})
    return s


def passed_all(**kw):
    return session(passed=7, questions=True, answers=[(k, 7) for k in range(1, 11)], **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wt-"))
        self.web, self.rec = self.tmp / "web", self.tmp / "records"
        self.entry = {"citekey": "toyC2023not", "monday": D(2026, 12, 7)}           # 3주차 꼴의 지어낸 논문
        self.conf = self.tmp / "weekly-tutor.yaml"
        self.conf.write_text("# 비우면 이 컴퓨터 주소\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def links(self, links):
        self.conf.write_text(json.dumps({"links": links}, ensure_ascii=False), encoding="utf-8")   # JSON은 YAML이기도 하다

    def put(self, s, raw=None):
        d = self.web / "tutor" / "sessions" / s["citekey"] / s["id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "session.json").write_text(raw if raw is not None else json.dumps(s, ensure_ascii=False), encoding="utf-8")

    def export(self, at, sid=SID, action="exported", ck="toyC2023not"):
        f = self.rec / "exports" / "tutor-export.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as h:                                # mindmap._write_canvas가 남기는 줄의 꼴
            h.write(json.dumps({"at": at, "via": "tutor-export", "kind": "tutor-note", "run_id": sid, "citekey": ck, "action": action}) + "\n")

    def st(self, today=D(2026, 12, 10), entry=None):
        return wt.status_field(self.conf, entry or self.entry, today, self.web, self.rec)["tutor"]

    def plan(self, pdf_ok=True, entry=None):
        return "\n".join(wt.plan_lines(self.conf, entry or self.entry, pdf_ok))


class ConfigTests(Base):
    def test_off_when_no_file(self):
        """T1: 설정 파일이 없으면 아무것도 더하지 않는다(안내·status가 지금과 같다)."""
        self.conf.unlink()
        self.assertEqual(wt.plan_lines(self.conf, self.entry, True), [])
        self.assertEqual(wt.status_field(self.conf, self.entry, D(2026, 12, 8), self.web, self.rec), {})

    def test_off_reads_nothing_else(self):
        self.conf.unlink()
        self.put(session(passed=3))
        with mock.patch.object(wt, "_session", side_effect=AssertionError("꺼져 있으면 튜터 기록을 읽지 않는다")):
            self.assertEqual(wt.status_field(self.conf, self.entry, D(2026, 12, 8), self.web, self.rec), {})

    def test_empty_file_gives_default_link_and_seven_days(self):
        """T2"""
        lines = wt.plan_lines(self.conf, self.entry, True)
        text = "\n".join(lines)
        self.assertEqual(lines[0], "## 이번 주 7일 계획 (튜터)")
        self.assertIn("튜터 열기: [이 컴퓨터](http://127.0.0.1:8765/paper/toyC2023not?tab=tutor)", text)
        rows = [l for l in lines if l.startswith("| ") and "일 12-" in l]
        self.assertEqual([r.split(" | ")[0] for r in rows],
                         ["| 1일 12-07(월)", "| 2일 12-08(화)", "| 3일 12-09(수)", "| 4일 12-10(목)", "| 5일 12-11(금)", "| 6일 12-12(토)", "| 7일 12-13(일)"])
        self.assertTrue(rows[0].startswith("| 1일 12-07(월) | 지도:") and rows[6].startswith("| 7일 12-13(일) | 한 장 노트:"))
        self.assertIn("노트 폴더로 내보내기", rows[6])                          # tutor.js의 단추 글과 같다
        self.assertEqual(lines[-1], "")

    def test_two_links_and_hangul_citekey(self):
        """T4"""
        self.links({"이 컴퓨터": "http://127.0.0.1:8765/", "휴대폰(Tailscale)": "http://100.64.0.10:8765", "집 Wi-Fi": "http://192.168.0.10:8765"})
        text = self.plan(entry={"citekey": "홍길동2025자동차", "monday": D(2026, 12, 14)})
        enc = "%ED%99%8D%EA%B8%B8%EB%8F%992025%EC%9E%90%EB%8F%99%EC%B0%A8"
        self.assertIn(f"[이 컴퓨터](http://127.0.0.1:8765/paper/{enc}?tab=tutor) · [휴대폰(Tailscale)](http://100.64.0.10:8765/paper/{enc}?tab=tutor)"
                      f" · [집 Wi-Fi](http://192.168.0.10:8765/paper/{enc}?tab=tutor)", text)
        self.assertIn("| 1일 12-14(월) |", text)
        self.links({"이 컴퓨터": "http://LOCALHOST:8865"})
        self.assertIn("(http://localhost:8865/paper/toyC2023not?tab=tutor)", self.plan())

    def test_bad_settings_are_shown_not_silenced(self):
        """T5: 서버가 받지 않는 주소·꼴은 링크 없이 계획 + 오류 한 줄, status는 config_error. 멈추지 않는다."""
        bad = ({"x": "https://127.0.0.1:8765"}, {"x": "http://my-mac.tail1234.ts.net:8765"}, {"x": "http://8.8.8.8:8765"},
               {"x": "http://127.0.0.2:8765"}, {"x": "http://127.0.0.1"}, {"x": "http://127.0.0.1:0"}, {"x": "http://127.0.0.1:99999"},
               {"x": "http://127.0.0.1:8765/paper"}, {"x": "http://127.0.0.1:8765?a=1"}, {"x": "http://u:p@127.0.0.1:8765"},
               {"x": "http://[::1]:8765"}, {"a]": "http://127.0.0.1:8765"}, {"": "http://127.0.0.1:8765"}, {"x": 8765},
               {"a": "http://127.0.0.1:1", "b": "http://127.0.0.1:2", "c": "http://127.0.0.1:3", "d": "http://127.0.0.1:4"}, "문자열", ["목록"])
        for links in bad:
            with self.subTest(links=links):
                self.links(links)
                text = self.plan()
                self.assertIn("튜터 링크 설정 오류", text)
                self.assertNotIn("](http", text)
                self.assertIn("| 7일 12-13(일) |", text)                       # 계획은 그대로 싣는다
                self.assertEqual(self.st()["state"], "config_error")
        for raw in ("linkz: {}", "links: [", "- 목록", "links: {a: b}\nextra: 1", "￾\x00"):
            with self.subTest(raw=raw):
                self.conf.write_text(raw, encoding="utf-8")
                self.assertIn("튜터 링크 설정 오류", self.plan())
                self.assertEqual(self.st()["state"], "config_error")

    def test_settings_file_that_is_a_folder_or_link(self):
        """T16"""
        self.conf.unlink()
        self.conf.mkdir()
        self.assertIn("튜터 링크 설정 오류", self.plan())
        self.assertEqual(self.st()["state"], "config_error")
        if os.name == "nt":
            self.skipTest("링크 만들기는 Windows에서 관리자 권한이 필요하다(링크 거절은 paper_os 시험이 본다)")
        self.conf.rmdir()
        real = self.tmp / "real.yaml"
        real.write_text("links: {a: 'http://127.0.0.1:8765'}", encoding="utf-8")
        os.symlink(real, self.conf)
        self.assertIn("튜터 링크 설정 오류", self.plan())

    def test_no_pdf_note(self):
        """T6"""
        self.assertIn("원문 PDF가 없어", self.plan(pdf_ok=False))
        self.assertNotIn("원문 PDF가 없어", self.plan())

    def test_plan_never_raises(self):
        with mock.patch.object(wt, "config", side_effect=RuntimeError("x")):
            lines = wt.plan_lines(self.conf, self.entry, True)
        self.assertEqual(lines[0], "## 이번 주 7일 계획 (튜터)")
        self.assertIn("계획을 만들지 못했다(RuntimeError)", "\n".join(lines))

    def test_no_network_or_server_needed(self):
        """T15: 서버가 꺼져 있어도(네트워크를 막아도) 계획·상태는 같다. 파일만 읽는다."""
        self.put(session(passed=2))
        with mock.patch.object(socket, "socket", side_effect=AssertionError("네트워크를 쓰면 안 된다")):
            self.assertIn("튜터 열기", self.plan())
            self.assertEqual(self.st()["done_through"], 2)


class ProgressTests(Base):
    def test_no_tutor_at_all_this_week(self):
        """T7: 하루도 안 한 주(목요일)."""
        t = self.st()
        self.assertEqual((t["state"], t["done_through"], t["day_today"], t["behind"], t["archived"]), ("none", 0, 4, 3, 0))

    def test_days_follow_tutor_progress(self):
        """T8: 1~6일 기준."""
        cases = [(session(n=0), 0), (session(), 1), (session(passed=1), 1), (session(passed=2), 2), (session(passed=4, skipped=1), 3),
                 (session(passed=7), 4), (session(passed=7, questions=True), 4),
                 (session(passed=7, questions=True, answers=[(k, 7) for k in range(1, 6)]), 5),
                 (session(passed=7, questions=True, answers=[(k, 7) for k in range(1, 10)]), 5),
                 (passed_all(), 6), (session(n=3, passed=2, skipped=1, questions=True, answers=[(k, 9) for k in range(1, 11)]), 6),
                 (session(n=1, passed=1), 4), (session(n=1), 2), (session(n=2, passed=1), 3)]   # 할 개념이 없는 날은 끝난 것(n=1: 0·1·0, n=2: 1·0·1)
        for s, want in cases:
            with self.subTest(progress={k: v["status"] for k, v in s["progress"].items()}, answers=len(s["answers"])):
                shutil.rmtree(self.web, ignore_errors=True)
                self.put(s)
                self.assertEqual(self.st()["done_through"], want)

    def test_missed_days_and_reopen_go_back(self):
        """T9: 중간 날을 빠뜨리면 behind, 6점 미만으로 개념이 다시 열리면 끝낸 날이 줄어든다."""
        self.put(session(passed=2))
        t = self.st(D(2026, 12, 12))                                              # 토요일인데 2일까지
        self.assertEqual((t["day_today"], t["done_through"], t["behind"]), (6, 2, 3))
        shutil.rmtree(self.web)
        self.put(session(passed=6, reopen=1, questions=True, answers=[(k, 7) for k in range(1, 10)] + [(10, 4)]))
        t = self.st(D(2026, 12, 12))
        self.assertEqual((t["done_through"], t["concepts"]["reopen"], t["questions"]["passing"], t["questions"]["answered"]), (3, 1, 9, 10))

    def test_day7_needs_export_after_the_last_answer(self):
        """T10"""
        self.put(passed_all())
        self.export("2026-12-11T21:05:00")                                        # 마지막 답(21:10) 전에 내보낸 것
        self.assertEqual((self.st()["done_through"], self.st()["exported"]), (6, True))
        self.export("2026-12-13T09:00:00", sid="20261201-000000-ffffff")           # 다른 세션
        self.export("2026-12-13T09:00:00", ck="toyD2024formalizing")              # 다른 논문
        self.export("2026-12-13T09:00:00", action="refused")
        self.assertEqual(self.st()["done_through"], 6)
        self.export("2026-12-13T09:00:00", action="skipped")                       # 같은 내용이면 skipped도 내보낸 것
        t = self.st(D(2026, 12, 13))
        self.assertEqual((t["done_through"], t["behind"], t["session"], t["export_log"]), (7, 0, SID, "ok"))

    def test_export_log_with_broken_lines_and_newest_at_the_end(self):
        self.put(passed_all())
        f = self.rec / "exports" / "tutor-export.jsonl"
        f.parent.mkdir(parents=True)
        f.write_text("{깨진 줄\n[1,2]\n" + "x" * 100 + "\n", encoding="utf-8")
        self.export("2026-12-13T09:00:00")
        with mock.patch.object(wt, "LOG_TAIL_BYTES", 200):                        # 기록이 커도 끝(최근 줄)은 읽는다(잘린 첫 줄은 손상으로 세지 않음)
            t = self.st()
        self.assertEqual((t["done_through"], t["export_log"]), (7, "truncated"))
        t = self.st()                                                             # 다 읽으면 깨진 줄이 보인다: 정상 줄이 있어도 손상을 남긴다
        self.assertEqual((t["done_through"], t["export_log"]), (7, "damaged"))
        f.write_text("{broken\n", encoding="utf-8")                              # Codex M2: 깨진 한 줄뿐이면 내보냄을 모른다
        t = self.st()
        self.assertEqual((t["done_through"], t["export_log"], t["exported"]), (6, "damaged", False))

    def test_export_log_tail_keeps_a_whole_first_line(self):
        """Codex 재검토 R1: 끝에서 읽기 시작한 자리 바로 앞이 줄바꿈이면 첫 줄은 온전한 줄이라 센다. 줄 가운데서 시작했을 때만 버린다."""
        self.put(passed_all())
        f = self.rec / "exports" / "tutor-export.jsonl"
        f.parent.mkdir(parents=True)
        mine = json.dumps({"at": "2026-12-13T09:00:00", "kind": "tutor-note", "run_id": SID, "citekey": "toyC2023not", "action": "exported"})
        for eol in ("\n", "\r\n"):                                              # 바이트로 쓴다: write_text는 Windows에서 \n을 \r\n으로 바꿔 바이트 수가 어긋난다(#101)
            with self.subTest(eol=eol):
                f.write_bytes(("x" * 50 + eol + mine + eol).encode())
                whole = len((mine + eol).encode())                                # 읽기 시작 = 내 줄의 첫 바이트(앞 바이트가 줄바꿈)
                with mock.patch.object(wt, "LOG_TAIL_BYTES", whole):
                    self.assertEqual(wt._exported_at(self.rec, "toyC2023not", SID), ("2026-12-13T09:00:00", "truncated"))
                with mock.patch.object(wt, "LOG_TAIL_BYTES", whole - 1):         # 내 줄 가운데서 시작 → 부분 줄이라 버림(손상 아님)
                    self.assertEqual(wt._exported_at(self.rec, "toyC2023not", SID), (None, "truncated"))

    def test_export_log_lines_that_are_not_objects_are_damaged(self):
        """Codex 재검토 R2: 빈 줄은 건너뛰고, 해석한 값이 객체가 아니면(null 포함) damaged."""
        self.put(passed_all())
        f = self.rec / "exports" / "tutor-export.jsonl"
        f.parent.mkdir(parents=True)
        mine = json.dumps({"at": "2026-12-13T09:00:00", "kind": "tutor-note", "run_id": SID, "citekey": "toyC2023not", "action": "exported"})
        for line in ("null", "false", "[1,2]", "{broken", "0", '"글"'):
            with self.subTest(line=line):
                f.write_text(line + "\n" + mine + "\n", encoding="utf-8")
                self.assertEqual(wt._exported_at(self.rec, "toyC2023not", SID), ("2026-12-13T09:00:00", "damaged"))
        f.write_text("\n  \n" + mine + "\n\n", encoding="utf-8")
        self.assertEqual(wt._exported_at(self.rec, "toyC2023not", SID), ("2026-12-13T09:00:00", "ok"))

    def test_after_the_week_changed(self):
        """T11"""
        self.put(session(passed=3))
        t = self.st(D(2026, 12, 15))                                              # 다음 주 화요일에 지난 주차를 본다
        self.assertEqual((t["day_today"], t["behind"], t["done_through"]), (None, None, 2))
        t = self.st(D(2026, 12, 6))                                               # 그 주 전
        self.assertEqual((t["day_today"], t["behind"]), (None, None))

    def test_archived_only_and_broken_records(self):
        """T12"""
        self.put(session(passed=3, archived="2026-12-09T10:00:00"))
        t = self.st()
        self.assertEqual((t["state"], t["archived"], t["done_through"]), ("none", 1, 0))
        self.put(session(passed=2, sid="20261209-100001-abcdef"))                 # 다시 시작한 새 세션이 최근이면 그것을 센다
        t = self.st()
        self.assertEqual((t["state"], t["archived"], t["done_through"], t["session"]), ("ok", 1, 2, "20261209-100001-abcdef"))
        for raw in ("{깨진", json.dumps(session(fmt="paper-tutor/2")), json.dumps([1, 2]), json.dumps(session(ck="other")),
                    json.dumps(session(sid="20261207-071500-000000")), json.dumps(session() | {"progress": []}), ""):
            with self.subTest(raw=raw[:30]):
                shutil.rmtree(self.web, ignore_errors=True)
                self.put(session(), raw=raw)
                t = self.st()
                self.assertEqual((t["state"], t["done_through"], t["behind"]), ("unreadable", None, None))   # 모르는 진행을 밀림으로 알리지 않는다
                self.assertIn(SID, t["detail"])

    def test_damaged_nested_fields_are_unreadable_but_no_map_yet_is_normal(self):
        """Codex M2: 겉 칸이 맞아도 days_done이 읽는 중첩 칸의 모양이 다르면 진행을 모른다(미완료로 확정하지 않는다)."""
        def broken(change):
            s = passed_all()
            change(s)
            return s
        cases = {
            "map.concepts가 글": lambda s: s.update(map={"concepts": "이상"}),
            "map에 concepts 없음": lambda s: s.update(map={}),
            "개념 id 없음": lambda s: s["map"]["concepts"][0].pop("id"),
            "개념의 진행 없음": lambda s: s["progress"].pop("c1"),
            "진행이 글": lambda s: s["progress"].update(c1="이상"),
            "모르는 status": lambda s: s["progress"]["c1"].update(status="done"),
            "attempts가 목록 아님": lambda s: s["progress"]["c1"].update(attempts={}),
            "시도에 at 없음": lambda s: s["progress"]["c1"]["attempts"][0].pop("at"),
            "questions.items가 글": lambda s: s.update(questions={"items": "이상"}),
            "질문 n이 글": lambda s: s["questions"]["items"][0].update(n="1"),
            "답이 목록 아님": lambda s: s["answers"].update({"3": {"이상": True}}),
            "점수가 실수": lambda s: s["answers"]["3"][0].update(score=6.0),
            "점수가 참거짓": lambda s: s["answers"]["3"][0].update(score=True),
            "답에 at 없음": lambda s: s["answers"]["3"][0].pop("at"),
        }
        for name, change in cases.items():
            with self.subTest(name):
                shutil.rmtree(self.web, ignore_errors=True)
                self.put(broken(change))
                t = self.st()
                self.assertEqual((t["state"], t["done_through"], t["behind"]), ("unreadable", None, None))
                self.assertNotIn("concepts", t)
        shutil.rmtree(self.web)
        self.put(session(n=0))                                                    # 지도를 아직 만들지 않은 정상 상태
        t = self.st()
        self.assertEqual((t["state"], t["done_through"], t["behind"]), ("ok", 0, 3))

    def test_names_that_are_not_sessions_are_ignored(self):
        self.put(session(passed=2))
        d = self.web / "tutor" / "sessions" / "toyC2023not"
        (d / "99999999-999999-zzzzzz").mkdir()
        (d / "notes.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.st()["done_through"], 2)

    @unittest.skipIf(os.name == "nt", "링크 만들기는 Windows에서 관리자 권한이 필요하다(링크 거절은 paper_os 시험이 본다)")
    def test_links_are_not_followed(self):
        """T13"""
        real = self.tmp / "elsewhere" / "toyC2023not" / SID
        real.mkdir(parents=True)
        (real / "session.json").write_text(json.dumps(passed_all()), encoding="utf-8")
        (self.web / "tutor" / "sessions").mkdir(parents=True)
        os.symlink(real.parent, self.web / "tutor" / "sessions" / "toyC2023not")
        self.assertEqual(self.st()["state"], "unreadable")
        shutil.rmtree(self.web)
        d = self.web / "tutor" / "sessions" / "toyC2023not" / SID
        d.mkdir(parents=True)
        os.symlink(real / "session.json", d / "session.json")
        self.assertEqual(self.st()["state"], "unreadable")
        shutil.rmtree(self.web)
        self.put(passed_all())
        f = self.rec / "exports" / "tutor-export.jsonl"
        f.parent.mkdir(parents=True)
        other = self.tmp / "other.jsonl"
        other.write_text(json.dumps({"at": "2026-12-13T09:00:00", "kind": "tutor-note", "run_id": SID, "citekey": "toyC2023not", "action": "exported"}) + "\n")
        os.symlink(other, f)
        self.assertEqual((self.st()["done_through"], self.st()["export_log"]), (6, "unreadable"))

    def test_status_never_raises_and_has_no_user_text(self):
        """T14·사용자 글 비노출."""
        self.put(passed_all())
        t = self.st()
        self.assertNotIn(MY_TEXT, json.dumps(t, ensure_ascii=False))
        self.assertNotIn("모범", json.dumps(t, ensure_ascii=False))
        with mock.patch.object(wt, "days_done", side_effect=RuntimeError("x")):
            self.assertEqual(self.st(), {"state": "error", "detail": "RuntimeError", "day_today": None, "done_through": None, "behind": None, "archived": None})                                   # 정상 때와 같은 칸
        bad_entry = {"citekey": "../escape", "monday": D(2026, 12, 7)}
        self.assertEqual(self.st(entry=bad_entry)["state"], "unreadable")

    def test_export_time_must_look_like_a_time(self):
        self.put(passed_all())
        self.export("z")                                                          # 글자 비교에서 가장 큰 값이 되지 않게 버린다
        self.export("2026-12-13 09:00:00")
        t = self.st()
        self.assertEqual((t["done_through"], t["exported"]), (6, False))

    @unittest.skipIf(os.name == "nt", "FIFO는 POSIX 전용")
    def test_fifo_records_do_not_hang(self):
        """session.json·내보내기 기록이 FIFO여도 열지 않는다(열면 status가 멈춘다)."""
        d = self.web / "tutor" / "sessions" / "toyC2023not" / SID
        d.mkdir(parents=True)
        os.mkfifo(d / "session.json")
        self.assertEqual(self.st()["state"], "unreadable")
        shutil.rmtree(self.web)
        self.put(passed_all())
        (self.rec / "exports").mkdir(parents=True)
        os.mkfifo(self.rec / "exports" / "tutor-export.jsonl")
        self.assertEqual(self.st()["export_log"], "unreadable")
        self.conf.unlink()
        os.mkfifo(self.conf)
        self.assertIn("튜터 링크 설정 오류", self.plan())

    def test_deep_or_large_settings_are_config_errors(self):
        """깊게 겹친 YAML(RecursionError)·큰 파일도 status·안내를 멈추지 않는다."""
        for raw in ("links: " + "[" * 5000 + "]" * 5000, "# " + "x" * (70 * 1024)):
            with self.subTest(size=len(raw)):
                self.conf.write_text(raw, encoding="utf-8")
                self.assertEqual(self.st()["state"], "config_error")
                self.assertIn("튜터 링크 설정 오류", self.plan())
        self.conf.write_text("links: {}", encoding="utf-8")
        with mock.patch.object(wt.yaml, "safe_load", side_effect=MemoryError()):
            self.assertEqual(self.st()["state"], "error")
            self.assertIn("계획을 만들지 못했다(MemoryError)", self.plan())

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "권한 시험은 POSIX 일반 사용자만")
    def test_unknown_existence_is_not_silently_off(self):
        locked = self.tmp / "locked"
        locked.mkdir()
        conf = locked / "weekly-tutor.yaml"
        conf.write_text("", encoding="utf-8")
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o700)
        st = wt.status_field(conf, self.entry, D(2026, 12, 8), self.web, self.rec)
        self.assertEqual(st["tutor"]["state"], "config_error")
        self.assertIn("확인하지 못함", st["tutor"]["detail"])

    def test_config_error_still_shows_progress(self):
        self.links({"x": "https://127.0.0.1:8765"})
        self.put(session(passed=2))
        t = self.st()
        self.assertEqual((t["state"], t["done_through"]), ("config_error", 2))
        self.assertIn("links 1번째 항목: 주소 꼴이 아님", t["detail"])

    def test_bad_settings_do_not_echo_what_was_written(self):
        """Codex M3: 잘못 붙여 넣은 주소·이름 원문(개인 경로·자격 정보일 수 있음)을 status·안내에 다시 쓰지 않는다. 순서와 종류만."""
        for links, kind in (({"ok": "http://127.0.0.1:8765", "[x](https://x.co)": "http://127.0.0.1:8765"}, "links 2번째 항목: 이름 꼴이 아님"),
                            ({"a": "http://user:secret-token-123@127.0.0.1:8765/Users/someone/x"}, "links 1번째 항목: 주소 꼴이 아님")):
            with self.subTest(kind=kind):
                self.links(links)
                text, detail = self.plan(), self.st()["detail"]
                for leak in ("x.co", "secret-token-123", "someone", "[x]"):
                    self.assertNotIn(leak, text + detail)
                self.assertIn(kind, text)
                self.assertIn(kind, detail)
                self.assertNotIn("](http", text)

    def test_label_markdown_breakers_are_refused(self):
        """Codex L3: 이름 끝 역슬래시는 닫는 대괄호를 이스케이프하고, %%는 Obsidian 주석이 된다."""
        for label in ("end\\", "a\\]b", "%%숨김%%", "a%b"):
            with self.subTest(label=label):
                self.links({label: "http://127.0.0.1:8765"})
                self.assertIn("links 1번째 항목: 이름 꼴이 아님", self.plan())
        self.links({"휴대폰(Tailscale) #1": "http://127.0.0.1:8765"})
        self.assertIn("[휴대폰(Tailscale) #1](http://127.0.0.1:8765/paper/", self.plan())

    @unittest.skipIf(os.name == "nt", "링크 만들기는 Windows에서 관리자 권한이 필요하다(링크 거절은 paper_os 시험이 본다)")
    def test_exports_folder_link_is_not_followed(self):
        """Codex L2: 기록 폴더 아래 exports 폴더가 링크면 바깥 기록을 읽지 않는다(검사와 열기 사이 교체까지 막는다고 보지는 않는다)."""
        self.put(passed_all())
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "tutor-export.jsonl").write_text(json.dumps({"at": "2026-12-13T09:00:00", "kind": "tutor-note", "run_id": SID,
                                                                "citekey": "toyC2023not", "action": "exported"}) + "\n", encoding="utf-8")
        self.rec.mkdir()
        os.symlink(outside, self.rec / "exports")
        t = self.st()
        self.assertEqual((t["done_through"], t["export_log"], t["exported"]), (6, "unreadable", False))


if __name__ == "__main__":
    unittest.main()
