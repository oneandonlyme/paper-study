"""agy(Gemini) 엔진(#105)의 웹 쪽: 설정 화면(꺼짐 표시·저장 400·목록·상한 글), 튜터 짝 검사(author_engine), 사용량 집계, 작업 줄 인자.
진짜 agy·paper_run은 부르지 않는다(튜터·작업은 기존 가짜 실행기)."""
import types
import unittest
from unittest import mock

import helpers  # noqa: F401  시험 자료 폴더·경로(다른 import보다 먼저)
import paper_models
import test_jobs
import test_readideas as trid
import test_modelprefs as tmp_
import test_tutor
from app import modelprefs as mp
from app import readideas
from app import tutor as tm
from app.jobs import JobError
from app.modelprefs import ModelPrefs
from app.server import create_app
from test_reading import CK, CK2, Base

put = tmp_.put
ALL = {"claude": True, "codex": True, "agy": True}


def win():
    """sys.platform == "win32"인 것처럼(paper_models.platform_problem만 본다)."""
    return mock.patch.object(paper_models, "sys", types.SimpleNamespace(platform="win32"))


def agy_on(test):
    p = mock.patch.dict(mp.SETTINGS, {"agy_command": "agy"})
    p.start()
    test.addCleanup(p.stop)


class SettingsPage(Base):
    def setUp(self):
        super().setUp()
        self.prefs = ModelPrefs(self.settings)
        self.file = self.env.data / "settings" / "models.json"

    def save(self, features, have=ALL):
        with mock.patch.object(mp, "installed", return_value=have):
            return self.prefs.save({"features": features})

    def test_off_by_default_is_shown_and_refused(self):
        v = self.prefs.view()
        self.assertEqual((v["off"], v["installed"]["agy"]), (["agy"], False))
        rows = {r["key"]: r for r in v["rows"]}
        for key, r in rows.items():
            with self.subTest(key=key):
                agy = r["engines"]["agy"]
                self.assertEqual((agy["models"], agy["efforts"]), (list(paper_models.AGY), ["low", "medium", "high"]))
                self.assertEqual(agy["default"], {"model": "gemini-4-neon", "effort": "medium"})
                self.assertTrue(r["cap"]["agy"].startswith(mp.NO_COST) or r["cap"]["agy"].startswith("비용 미확인"), r["cap"]["agy"])
        for key in ("tutor_verify", "read_check"):
            self.assertIn(mp.AGY_CHECK, rows[key]["cap"]["agy"])
        for key, r in rows.items():                                       # 7줄 모두 agy 선택지에 입력 상한(paper_models 한 값)
            with self.subTest(key=key):
                self.assertTrue(r["cap"]["agy"].endswith(", 입력 상한 175,104바이트(한글 약 58,000자), 넘으면 호출 전에 거절"), r["cap"]["agy"])
                self.assertNotIn("입력 상한", r["cap"]["claude"] + r["cap"]["codex"])
        self.assertEqual(len(rows), 7)
        for features in ({"explain": {"engine": "agy"}}, {"read_check": {"engine": "agy", "model": "gemini-4-carbon"}}):
            with self.subTest(features=features), self.assertRaises(JobError) as cm:
                self.save(features)                                      # 실행 파일이 있어도 켜기 칸이 비면 400
            self.assertEqual(cm.exception.status, 400)
            self.assertIn("agy_command", str(cm.exception))
        self.assertFalse(self.file.exists())
        with mock.patch.object(mp.shutil, "which", side_effect=lambda c: "/bin/" + c) as which:
            self.assertFalse(mp.installed()["agy"])                       # 꺼져 있으면 찾지도 않는다
        self.assertNotIn(mock.call(""), which.call_args_list)

    def test_on_saves_and_picks_gemini(self):
        agy_on(self)
        self.assertEqual(self.prefs.view()["off"], [])
        v = self.save({"tutor": {"engine": "agy"}, "read_check": {"engine": "agy", "model": "gemini-4-hydrogen", "effort": "high"},
                       "explain": {"engine": "agy", "effort": "low"}})
        rows = {r["key"]: r for r in v["rows"]}
        self.assertEqual((rows["tutor"]["engine"], rows["read_check"]["model"]), ("agy", "gemini-4-hydrogen"))
        self.assertEqual(self.prefs.pick("tutor")[:3], ("agy", "gemini-4-neon", "medium"))
        self.assertEqual(self.prefs.request("tutor")[0], {"engine": "agy", "model": "gemini-4-neon", "effort": "medium"})
        self.assertEqual(self.prefs.pick("explain")[:3], ("agy", "gemini-4-neon", "low"))
        for bad in ({"tutor": {"engine": "agy", "model": "opus"}}, {"explain": {"engine": "agy", "effort": "xhigh"}},
                    {"explain": {"engine": "agy", "model": "gemini-4-neon-low"}},
                    {"tutor": {"engine": "agy"}, "tutor_verify": {"engine": "agy", "model": "gemini-4-carbon"}},     # agy ↔ agy
                    {"read": {"engine": "agy"}, "read_check": {"engine": "agy"}}):
            with self.subTest(bad=bad), self.assertRaises(JobError) as cm:
                self.save(bad)
            self.assertEqual(cm.exception.status, 400)
        with self.assertRaises(JobError) as cm:
            self.save({"explain": {"engine": "agy"}}, have={"claude": True, "codex": True, "agy": False})
        self.assertIn("agy 실행 파일", str(cm.exception))

    def test_windows_save_refuses_agy(self):
        """Windows: agy 줄 저장은 짝 검사와 같은 자리(paper_models.check)에서 400(agy_unsupported_platform). 다른 엔진은 그대로 저장."""
        agy_on(self)
        with win():
            for features in ({"explain": {"engine": "agy"}}, {"tutor_verify": {"engine": "agy", "model": "gemini-4-carbon"}}):
                with self.subTest(features=features), self.assertRaises(JobError) as cm:
                    self.save(features)
                self.assertEqual(cm.exception.status, 400)
                self.assertIn(paper_models.UNSUPPORTED, str(cm.exception))
            self.assertFalse(self.file.exists())
            self.assertEqual({r["key"]: r["engine"] for r in self.save({"explain": {"engine": "codex"}})["rows"]}["explain"], "codex")

    def test_api_refuses_agy_when_off(self):
        c = create_app(self.settings, None).test_client()
        with mock.patch.object(mp, "installed", return_value=ALL):
            r = c.post("/api/settings/models", base_url=tmp_.BASE, json={"features": {"ideas": {"engine": "agy"}}},
                       headers={"X-Paper-Workspace": "1", "Origin": tmp_.BASE})
        self.assertEqual(r.status_code, 400)
        self.assertIn("꺼져", r.get_json()["error"])
        self.assertFalse(self.file.exists())

    def test_hand_edited_agy_file_is_read_but_paper_run_refuses(self):
        """손으로 적은 agy 줄은 그대로 읽어 넘긴다(꺼져 있으면 paper_run이 모델을 부르기 전에 cli_missing으로 거절한다)."""
        put(self.settings, {"ideas": {"engine": "agy", "model": "gemini-4-carbon", "effort": "high"}})
        self.assertEqual(ModelPrefs(self.settings).request("ideas")[0], {"engine": "agy", "model": "gemini-4-carbon", "effort": "high"})


class TutorAgy(test_tutor.Base):
    def answer_all(self):
        tmp_.TutorEngineWiring.answer_all(self)

    def test_agy_tutor_pins_engine_and_sends_author_engine(self):
        put(self.settings, {"tutor": {"engine": "agy", "model": "gemini-4-carbon"}})
        self.to_explain()
        s = self.session()
        self.assertEqual((s["engine"], s["model"], s["effort"], s["verify"]["engine"]), ("agy", "gemini-4-carbon", "medium", "codex"))
        req = self.calls("map")[0]["req"]
        self.assertEqual((req["engine"], req["model"], req["effort"]), ("agy", "gemini-4-carbon", "medium"))
        self.assertEqual(tm.author(s), {"engine": "agy", "model": "gemini-4-carbon", "effort": "medium"})
        self.answer_all()
        self.do(self.runner.verify, mode="OK")
        req = self.calls("verify")[0]["req"]
        self.assertEqual((req.get("engine"), req["author_engine"]), (None, "agy"))   # 검증 Codex(기본), 튜터 엔진은 agy
        u = self.runner.store.usage(test_tutor.CK)
        self.assertGreater(u["agy_calls"], 1)
        self.assertEqual(u["cost_unknown"], 0)                                       # agy 호출은 '비용 미확인 Claude 호출'로 세지 않는다
        st = self.runner.state(test_tutor.CK)
        self.assertEqual((st["limits"]["engine"], st["limits"]["verify_engine"], st["limits"]["pair_problem"]), ("agy", "codex", None))

    def test_agy_verify_records_its_assurance(self):
        put(self.settings, {"tutor_verify": {"engine": "agy", "model": "gemini-4-hydrogen"}})       # 튜터는 기본(Claude)
        self.to_explain()
        self.answer_all()
        self.do(self.runner.verify, mode="OK")
        req = self.calls("verify")[0]["req"]
        self.assertEqual((req["engine"], req["model"], req["effort"]), ("agy", "gemini-4-hydrogen", "medium"))
        self.assertNotIn("author_engine", req)                                       # 튜터가 Claude면 지금과 같은 요청
        v = self.session()["verifications"][0]
        self.assertEqual((v["engine"], v["assurance"]), ("agy", tm.AGY_ASSURANCE))
        self.assertEqual(self.runner.state(test_tutor.CK)["session"]["verifications"][0]["assurance"], tm.AGY_ASSURANCE)

    def test_agy_pair_is_refused_before_any_call(self):
        put(self.settings, {"tutor": {"engine": "agy"}, "tutor_verify": {"engine": "agy", "model": "gemini-4-hydrogen"}})
        self.assertIn("같은 엔진(agy)", self.runner.state(test_tutor.CK)["limits"]["pair_problem"])
        self.assert_error(400, self.runner.start, test_tutor.CK, "present", text="같은 엔진")
        self.assertEqual((self.calls(), self.runner.store.usage(test_tutor.CK)["calls"]), ([], 0))

    def test_agy_session_verify_with_agy_is_refused(self):
        put(self.settings, {"tutor": {"engine": "agy"}})
        self.to_explain()
        s = self.session()
        s["verify"] = {"engine": "agy", "model": "gemini-4-neon", "effort": "low"}       # 손으로 고친 세션
        self.runner.store.save_session(s)
        self.answer_all()
        n = len(self.calls())
        self.assert_error(400, self.runner.verify, test_tutor.CK, text="같은 엔진")
        self.assertEqual(len(self.calls()), n)

    def test_windows_refuses_agy_before_any_call_or_reservation(self):
        """Windows: agy 튜터 줄은 세션을 만들기 전(짝 검사 자리), 이미 agy로 고정된 세션은 예약 전(_call)에 거절한다."""
        put(self.settings, {"tutor": {"engine": "agy"}})
        with win():
            self.assert_error(400, self.runner.start, test_tutor.CK, "present", text=paper_models.UNSUPPORTED)
        self.assertEqual((self.calls(), self.runner.store.usage(test_tutor.CK)["calls"], self.runner.store.current(test_tutor.CK)[0]), ([], 0, None))
        self.to_explain()                                                            # macOS에서 시작한 agy 세션
        self.answer_all()
        n = len(self.calls())
        with win():
            self.assert_error(400, self.runner.verify, test_tutor.CK, text=paper_models.UNSUPPORTED)
        self.assertEqual(len(self.calls()), n)
        usage = self.runner.store.usage(test_tutor.CK)["calls"]
        s = self.session()
        with win(), self.assertRaises(JobError) as cm:
            self.runner._call(s, tm.paper(self.settings, test_tutor.CK), "questions", {"op": "questions"} | tm.author(s))
        self.assertIn(paper_models.UNSUPPORTED, str(cm.exception))
        self.assertEqual((len(self.calls()), self.runner.store.usage(test_tutor.CK)["calls"]), (n, usage))   # 예약도 하지 않았다

    def test_author_engine_keeps_old_sessions(self):
        self.assertEqual([tm.author_engine(s) for s in ({}, {"engine": "codex"}, {"engine": "agy"}, {"engine": "gemini"}, {"engine": None})],
                         ["claude", "codex", "agy", "claude", "claude"])
        self.assertEqual(tm.author({"engine": "claude", "model": "opus"}), {"model": "opus"})   # Claude는 엔진 칸 없음(지금과 같은 요청)


class ReadingAgyPrecheck(trid.Base):
    """읽은 논문 빈틈·아이디어를 agy로: 보낼 내 글·빈틈만으로 agy 입력 상한을 넘으면 작업을 만들기 전에 400(문구에 글 없음).
    상한 안이거나 다른 엔진이면 지금처럼 작업을 만든다."""

    def big(self, papers, send):
        return [{"of": "P1", "id": "M1", "label": "x", "text": "가" * 60_000, "kind": "memo", "sha": "0" * 64}]   # 60,000자 ≈ 180,000바이트

    def test_refused_before_the_job(self):
        agy_on(self)
        put(self.settings, {"ideas": {"engine": "agy"}})
        with mock.patch.object(readideas, "picked_texts", side_effect=self.big), self.assertRaises(JobError) as cm:
            readideas.start(self.runner, "gaps", {"citekeys": [CK, CK2], "send": [], "use_rq": False, "notes": self.shas([CK, CK2])})
        self.assertEqual(cm.exception.status, 400)
        self.assertEqual(str(cm.exception), "agy 입력 180,000바이트가 상한 175,104바이트(한글 약 58,000자)를 넘는다. "
                                            "다른 엔진을 고르거나 범위(쪽·질문)를 줄이세요")
        self.assertEqual((self.runner.store.list(), self.model_calls(), self.runner.current), ([], [], None))
        rec = self.run_op()                                               # 상한 안(지금의 작은 글) = 작업을 만든다
        self.assertEqual((rec["status"], self.model_calls()[-1]["req"]["engine"]), ("generated", "agy"))
        put(self.settings, {"ideas": {"engine": "claude"}})
        with mock.patch.object(readideas, "picked_texts", side_effect=self.big):
            rec = self.run_op(send=[], again=True)                        # Claude는 세지 않는다(paper_run이 글자 상한을 본다)
        self.assertEqual(rec["status"], "generated")
        self.assertNotIn("engine", self.model_calls()[-1]["req"])


class JobsAgy(test_jobs.JobTestBase):
    def test_agy_engine_is_passed_with_agy_flags(self):
        put(self.s, {"explain": {"engine": "agy"}, "translate": {"engine": "agy", "model": "gemini-4-carbon", "effort": "high"}})
        m = self.manager(lambda cmd: {}, start_worker=False)
        job, tr = m.submit_citekey("alpha2025x"), m.submit_translate("beta2024y")
        self.assertEqual(m.command(job)[2:], ["explain", "--engine", "agy", "--model-source", "page", "--", "alpha2025x"])
        self.assertEqual(m.command(tr)[2:], ["translate", "--engine", "agy", "--agy-model", "gemini-4-carbon", "--agy-effort", "high",
                                             "--model-source", "page", "--", "beta2024y"])
        put(self.s, {"explain": {"engine": "claude"}})                                 # 줄에 넣은 뒤 화면을 바꿔도 그 작업은 agy
        self.assertEqual(m.command(job)[2:4], ["explain", "--engine"])
        self.assertEqual(m.command(job)[4], "agy")


class StaticAgy(unittest.TestCase):
    """화면 글: 엔진 이름과 꺼짐 표시(서버의 off 목록), agy 카드 안내. 다른 화면의 엔진 이름도 agy를 Claude로 보이지 않는다."""

    STATIC = tmp_.StaticTests.STATIC

    def test_settings_js_knows_agy(self):
        js = (self.STATIC / "js" / "settings.js").read_text("utf-8")
        for want in ('agy: "Gemini(agy)"', "off = d.off || []", "꺼짐: settings.yaml agy_command", ".set-agy"):
            self.assertIn(want, js)
        common = (self.STATIC / "js" / "common.js").read_text("utf-8")
        self.assertIn('e === "agy" ? "Gemini(agy)"', common)
        self.assertIn(".set-agy", (self.STATIC / "css" / "app.css").read_text("utf-8"))
        for name in ("tutor.js", "ideas.js", "reading.js"):                         # '도구 없음'을 엔진에 따라(agy = 거부 규칙·감사)
            with self.subTest(name=name):
                self.assertIn("toolNote(", (self.STATIC / "js" / name).read_text("utf-8"))
