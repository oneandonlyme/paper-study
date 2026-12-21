"""마인드맵 테스트: 트리의 결정성·태그·쪽 보존·메모 제외, Canvas 형식·이스케이프,
Vault 내보내기(통과 노트만, 덮어쓰지 않음, 같은 내용 건너뜀, 다른 내용은 새 버전, 링크 거절, 기록). 모델 호출은 모의 함수이고
Vault·기록은 임시 폴더다(진짜 Vault·cache를 쓰지 않는다)."""
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import _path  # noqa: F401
import explain_check as ec
import explain_export as ee
import mindmap as mm
import paper_run as pr
import test_explain_check as tec
from test_explain_polish import RunBase

GOOD, PAGES, CK = tec.GOOD, tec.PAGES, tec.CK
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def leaves(node):
    if node["kind"] == "leaf":
        return [node]
    return [x for k in node["children"] for x in leaves(k)]


def overlaps(cards):
    """서로 겹치는 카드 쌍(사각형 교차, 모든 쌍)."""
    return [(a["id"], b["id"]) for i, a in enumerate(cards) for b in cards[i + 1:]
            if a["x"] < b["x"] + b["width"] and b["x"] < a["x"] + a["width"]
            and a["y"] < b["y"] + b["height"] and b["y"] < a["y"] + a["height"]]


def walk(node):
    yield node
    for k in node.get("children") or []:
        yield from walk(k)


class TreeBase(RunBase):
    """통과한 explain run 하나를 만든다(Vault·기록은 임시 폴더)."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(pr, "MINDMAP_EXPORT_LOG", self.log.parent / "mindmap-export.jsonl")
        p.start()
        self.addCleanup(p.stop)
        self.fake.outputs = [GOOD]
        _, self.out_ = self.main("explain", CK, "--no-export")
        self.rid = self.out_["run_id"]
        self.note = Path(self.out_["note"]).read_text("utf-8")


class TreeTest(TreeBase):
    def test_tree_shape_and_counts_match_explain_check(self):
        t = mm.build_tree(self.note)
        self.assertEqual((t["format"], t["citekey"], t["run_id"], t["title"], t["pages"]),
                         (mm.FORMAT, CK, self.rid, "Toy Paper", 2))
        secs = t["root"]["children"]
        self.assertEqual([s["label"] for s in secs], ec.SECTIONS)              # 나의 메모는 넣지 않는다
        self.assertEqual([s["side"] for s in secs], ["right"] * 4 + ["left"] * 4)
        st = ec.check_text(self.note, PAGES)["stats"]
        self.assertEqual((t["stats"]["leaves"], t["stats"]["fact"], t["stats"]["interp"], t["stats"]["bg"]),
                         (st["units"], st["fact"], st["해석"], st["배경"]))
        limits = secs[6]["children"]
        self.assertEqual([(h["kind"], h["label"]) for h in limits], [("heading", n) for n in ec.LIMIT_SUBS])
        table = [lf for lf in leaves(secs[4]) if lf["text"].startswith("정확도")][0]   # 표 데이터 행은 행 전체가 잎 하나
        self.assertEqual((table["text"], table["tags"], table["pages"]), ("정확도 · 90%", ["[사실-p.2]"], [2]))
        acc = leaves(secs[2])[0]
        self.assertEqual((acc["tag"], acc["text"]), ("bg", "정확도(accuracy): 맞힌 표본의 비율 $a = c / n$ 이다"))

    def test_units_match_check_for_preface_and_tag_only_table_row(self):
        """회귀: 머리말 태그 줄은 절이 아니라 빼고, 글 없는 표 행도 잎으로 둬 절 단위 합계 = 잎 수."""
        text = self.note.replace("# Toy Paper\n", "# Toy Paper\n\n머리말 문장이다 [해석].\n", 1).replace(
            "| 정확도 | 90% | [사실-p.2] |", "| 정확도 | 90% | [사실-p.2] |\n|  |  | [사실-p.2] |", 1)
        res = ec.check_text(text, PAGES)
        self.assertEqual(res["errors"], [])
        t = mm.build_tree(text)
        in_sections = sum(n for title, n in res["stats"]["sections"].items() if title != ec.MEMO)
        self.assertEqual(res["stats"]["units"], in_sections + 1)              # 머리말 1단위는 절 밖
        self.assertEqual(t["stats"]["leaves"], in_sections)
        self.assertIn("(빈 표 행)", [lf["text"] for lf in leaves(t["root"])])

    def test_run_tree_refuses_when_leaves_differ_from_check(self):
        real = mm.build_tree

        def lossy(text):
            t = real(text)
            t["root"]["children"][0]["children"].pop()
            t["stats"]["leaves"] -= 1
            return t
        with mock.patch.object(mm, "build_tree", lossy):
            code, r = self.main("mindmap", self.rid)
        self.assertEqual((code, r["action"]), (2, "refused"))
        self.assertIn("점검 단위", r["error"])

    def test_limits_are_inclusive_at_the_boundary(self):
        """python-review M1: 상한값과 같으면 통과, 하나 넘으면 거절(노드는 제목 포함, 노트는 UTF-8 바이트)."""
        st = mm.build_tree(self.note)["stats"]
        n, size = 1 + st["sections"] + st["headings"] + st["leaves"], len(self.note.encode("utf-8"))
        with mock.patch.object(mm, "MAX_NODES", n):
            mm.build_tree(self.note)
        with mock.patch.object(mm, "MAX_NODES", n - 1), self.assertRaises(mm.TooLarge):
            mm.build_tree(self.note)
        with mock.patch.object(mm, "MAX_NOTE_BYTES", size):
            mm.build_tree(self.note)
        with mock.patch.object(mm, "MAX_NOTE_BYTES", size - 1), self.assertRaises(mm.TooLarge):
            mm.build_tree(self.note)

    def test_tags_and_pages_preserved_in_order(self):
        t = mm.build_tree(self.note)
        body = self.note.split("## 나의 메모")[0].replace(ec.BANNER, "")   # 안내문의 [배경] 글자는 태그가 아니다
        in_note = [m.group(0) for m in ec.TAG_RE.finditer(body)]
        in_tree = [tag for lf in leaves(t["root"]) for tag in lf["tags"]]
        self.assertEqual(in_tree, in_note)
        for lf in leaves(t["root"]):
            want = [int(n) for n in ec.FACT_TAG_RE.findall("".join(lf["tags"]))]
            self.assertEqual(lf["pages"], want)
            self.assertEqual(lf["tag"], "fact" if want else {"[해석]": "interp", "[배경]": "bg"}[lf["tags"][0]])
            self.assertNotRegex(lf["text"], ec.TAG_RE.pattern)                 # 태그는 tags 칸에만 둔다

    def test_deterministic_including_other_hash_seed(self):
        a, b = mm.build_tree(self.note), mm.build_tree(self.note)
        self.assertEqual(json.dumps(a, ensure_ascii=False), json.dumps(b, ensure_ascii=False))
        canvas = mm.canvas_text(a, pr.md_escape)
        self.assertEqual(canvas, mm.canvas_text(b, pr.md_escape))
        note_file = Path(self.tmp.name) / "note.md"
        note_file.write_text(self.note, encoding="utf-8")
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import mindmap, paper_run;"
                "t = mindmap.build_tree(open(sys.argv[2], encoding='utf-8').read());"
                "sys.stdout.write(mindmap.canvas_text(t, paper_run.md_escape))")
        for seed in ("1", "12345"):
            p = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(SCRIPTS), str(note_file)], capture_output=True, text=True, encoding="utf-8",
                               env={**os.environ, "PYTHONHASHSEED": seed}, timeout=60)
            self.assertEqual((p.returncode, p.stdout), (0, canvas), p.stderr)

    def test_memo_left_out_even_with_content_and_labels_shortened(self):
        long = "가" * 60
        text = self.note.replace("- 제목은 Toy Paper다 [사실-p.1].", f"- {long} [사실-p.1].") + "\n사용자가 쓴 메모 [해석].\n"
        t = mm.build_tree(text)
        self.assertNotIn("나의 메모", [s["label"] for s in t["root"]["children"]])
        self.assertNotIn("사용자가 쓴 메모", json.dumps(t, ensure_ascii=False))
        first = leaves(t["root"])[0]
        self.assertEqual((first["text"], len(first["label"]), first["label"][-1]), (long, mm.LABEL_MAX, "…"))

    def test_nested_headings_and_ids_are_positional(self):
        text = self.note.replace("### AI가 본 한계\n", "### AI가 본 한계\n\n#### 세부\n\n- 깊은 항목이다 [해석].\n\n### 셋째\n")
        t = mm.build_tree(text)
        lim = t["root"]["children"][6]
        self.assertEqual([h["label"] for h in lim["children"]], ["저자가 인정한 한계", "AI가 본 한계", "셋째"])
        deep = lim["children"][1]["children"][-1]
        self.assertEqual((deep["kind"], deep["id"], deep["children"][0]["text"]), ("heading", "s7.2.1", "깊은 항목이다"))
        ids = [n["id"] for n in walk(t["root"])]
        self.assertEqual(len(ids), len(set(ids)))

    def test_hostile_strings_stay_text_in_tree_and_inert_in_canvas(self):
        evil = '<img src=x onerror=alert(1)> ![x](http://evil.example/a.png) [[비밀 노트]] <script>alert(2)</script>'
        t = mm.build_tree(self.note.replace("제목은 Toy Paper다", evil))
        lf = leaves(t["root"])[0]
        self.assertIn("<img src=x onerror=alert(1)>", lf["text"])          # 트리는 글 그대로(화면이 textContent로 넣는다)
        card = next(n for n in json.loads(mm.canvas_text(t, pr.md_escape))["nodes"] if n["id"] == lf["id"])["text"]
        for bad in ("<img", "<script", "![x](", "[[", "](http"):
            self.assertNotIn(bad, card)
        self.assertIn("&lt;img src=x onerror=alert\\(1\\)&gt;", card)
        self.assertIn("\\[\\[비밀 노트\\]\\]", card)

    def test_canvas_schema_and_layout(self):
        t = mm.build_tree(self.note)
        doc = json.loads(mm.canvas_text(t, pr.md_escape))
        self.assertEqual(sorted(doc), ["edges", "nodes"])
        nodes = {n["id"]: n for n in doc["nodes"]}
        self.assertEqual(sorted(nodes), sorted(n["id"] for n in walk(t["root"])))
        for n in doc["nodes"]:
            self.assertEqual(n["type"], "text")
            for k in ("x", "y", "width", "height"):
                self.assertIsInstance(n[k], int)
            self.assertIn(n.get("color", "none"), ("none", "2", "5", "6"))
        self.assertEqual(doc["nodes"][0]["id"], "root")                       # 가장 아래(z 순서 처음)
        for e in doc["edges"]:
            self.assertIn(e["fromNode"], nodes)
            self.assertIn(e["toNode"], nodes)
            self.assertEqual(e["toEnd"], "none")
        self.assertEqual(len(doc["edges"]), len(nodes) - 1)
        self.assertEqual(overlaps(doc["nodes"]), [])
        self.assertEqual(len(overlaps([{"id": "a", "x": 0, "y": 0, "width": 10, "height": 10},
                                        {"id": "b", "x": 9, "y": 9, "width": 10, "height": 10}])), 1)   # 검사가 실제로 잡는다
        fact = next(lf for lf in leaves(t["root"]) if lf["tag"] == "fact")
        self.assertIn("\\[사실-p.1\\]", nodes[fact["id"]]["text"])          # 쪽은 글자로 남는다(링크 없음)
        self.assertNotIn("file://", json.dumps(doc, ensure_ascii=False))
        root = nodes["root"]["text"]
        self.assertIn("노트 폴더 밖", root)
        self.assertIn(self.rid, root)


class MindmapCliTest(TreeBase):
    def canvas_log(self):
        p = self.log.parent / "mindmap-export.jsonl"
        return [json.loads(x) for x in p.read_text("utf-8").splitlines()] if p.exists() else []

    def test_mindmap_command_prints_tree_and_writes_nothing(self):
        before = sorted(str(p) for p in Path(self.tmp.name).rglob("*"))
        code, out = self.main("mindmap", self.rid)
        self.assertEqual((code, out["format"], out["run_id"]), (0, mm.FORMAT, self.rid))
        self.assertEqual(sorted(str(p) for p in Path(self.tmp.name).rglob("*")), before)

    def test_export_skip_new_version_and_never_overwrite(self):
        code, a = self.main("mindmap-export", self.rid)
        self.assertEqual((code, a["action"], Path(a["path"]).name), (0, "exported", f"{CK}-mindmap.canvas"))
        first = Path(a["path"]).read_bytes()
        self.assertEqual(a["sha256"], ee._sha(first))
        self.assertEqual(json.loads(first)["nodes"][0]["id"], "root")
        code, b = self.main("mindmap-export", self.rid)                        # 같은 내용 → 건너뜀
        self.assertEqual((code, b["action"], b["path"]), (0, "skipped", a["path"]))
        self.assertEqual(Path(a["path"]).read_bytes(), first)
        moved = first.replace(b'"x": ', b'"x": 1')                             # 사용자가 Obsidian에서 옮긴 판
        Path(a["path"]).write_bytes(moved)
        code, c = self.main("mindmap-export", self.rid)
        self.assertEqual((code, c["action"], Path(c["path"]).name), (0, "exported", f"{CK}-mindmap-v2.canvas"))
        self.assertIn(f"{CK}-mindmap.canvas", c["reason"])
        self.assertEqual(Path(a["path"]).read_bytes(), moved)                  # 기존 파일은 그대로
        self.assertEqual(Path(c["path"]).read_bytes(), first)
        code, d = self.main("mindmap-export", self.rid)                        # 같은 내용의 v2가 있으면 건너뜀
        self.assertEqual((d["action"], d["path"]), ("skipped", c["path"]))
        self.assertEqual([(r["kind"], r["action"]) for r in self.canvas_log()],
                         [("mindmap-canvas", "exported"), ("mindmap-canvas", "skipped"),
                          ("mindmap-canvas", "exported"), ("mindmap-canvas", "skipped")])
        self.assertEqual(self.log_lines(), [])                                 # 해설 내보내기 기록과 섞지 않는다
        self.assertEqual(sorted(p.name for p in self.vault.iterdir()), [f"{CK}-mindmap-v2.canvas", f"{CK}-mindmap.canvas"])

    def test_symlink_name_not_followed_and_symlinked_dirs_refused(self):
        outside = Path(self.tmp.name) / "outside.canvas"
        outside.write_text("바깥", encoding="utf-8")
        (self.vault / f"{CK}-mindmap.canvas").symlink_to(outside)
        _, r = self.main("mindmap-export", self.rid)
        self.assertEqual((r["action"], Path(r["path"]).name), ("exported", f"{CK}-mindmap-v2.canvas"))
        self.assertEqual(outside.read_text("utf-8"), "바깥")
        elsewhere = Path(self.tmp.name) / "elsewhere"
        elsewhere.mkdir()
        with mock.patch.object(pr, "EXPORT_DIR", self.vault.parent / "링크"):
            (self.vault.parent / "링크").symlink_to(elsewhere, target_is_directory=True)
            code, r = self.main("mindmap-export", self.rid)
        self.assertEqual((code, r["action"]), (2, "refused"))
        self.assertIn("심볼릭 링크", r["error"])
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_symlinked_log_dir_refused_before_vault_write(self):
        outside = Path(self.tmp.name) / "outside-logs"
        outside.mkdir()
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with mock.patch.object(pr, "MINDMAP_EXPORT_LOG", self.log.parent / "링크" / "mindmap-export.jsonl"):
            (self.log.parent / "링크").symlink_to(outside, target_is_directory=True)
            code, r = self.main("mindmap-export", self.rid)
        self.assertEqual((code, r["action"]), (2, "refused"))
        self.assertEqual((list(outside.iterdir()), list(self.vault.iterdir())), ([], []))

    def test_only_passed_untampered_notes(self):
        note = Path(self.out_["note"])
        note.write_text(note.read_text("utf-8").replace("Toy Paper다", "Toy Paper이다"), encoding="utf-8")
        for cmd in ("mindmap", "mindmap-export"):
            code, r = self.main(cmd, self.rid)
            self.assertEqual((code, r["action"]), (2, "refused"))
            self.assertIn("해시", r["error"])
        self.assertEqual(list(self.vault.iterdir()), [])
        bad = GOOD.replace(" [해석].\n\n## 2.", ".\n\n## 2.")
        self.fake.outputs = [bad, bad]
        time.sleep(1.1)                                                        # run-id(초 단위)가 겹치지 않게
        _, failed = self.main("explain", CK, "--no-export")
        code, r = self.main("mindmap", failed["run_id"])
        self.assertEqual((code, r["action"]), (2, "refused"))
        self.assertIn("통과한 run이 아니다", r["error"])

    def test_note_frontmatter_must_match_run(self):
        note = Path(self.out_["note"])
        text = note.read_text("utf-8").replace(f'source_run: "{self.rid}"', 'source_run: "20991231-000000-other-explain"')
        note.write_bytes(text.encode("utf-8"))                                  # 바이트 그대로(Windows write_text는 줄 끝을 \r\n으로 바꿔 해시가 달라진다)
        st = self.state(self.rid)
        for f in st["output_files"]:
            if Path(f["path"]) == note:
                f["sha256"] = ee._sha(text)                                    # 해시는 맞춰도 frontmatter가 run과 다르면 거절
        (self.runs / self.rid / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        code, r = self.main("mindmap-export", self.rid)
        self.assertEqual((code, r["action"]), (2, "refused"))
        self.assertIn("frontmatter", r["error"])

    def test_race_same_content_created_meanwhile_is_skipped(self):
        """회귀: 확인과 생성 사이에 같은 내용 파일이 생기면 v2를 만들지 않고 건너뛴다."""
        real_open, target = os.open, f"{CK}-mindmap.canvas"
        content = mm.canvas_text(mm.build_tree(self.note), pr.md_escape).encode("utf-8")

        def racing(path, flags, *a, **kw):
            if str(path).endswith(target) and flags & os.O_EXCL:
                (self.vault / target).write_bytes(content)                     # 다른 프로세스가 먼저 같은 내용을 씀
            return real_open(path, flags, *a, **kw)
        with mock.patch.object(mm.os, "open", racing):
            code, r = self.main("mindmap-export", self.rid)
        self.assertEqual((code, r["action"], Path(r["path"]).name), (0, "skipped", target))
        self.assertEqual(sorted(p.name for p in self.vault.iterdir()), [target])

    def test_bad_state_and_non_utf8_note_are_reported_as_json(self):
        """회귀: state가 dict가 아니거나 노트가 UTF-8이 아니면 트레이스백 대신 JSON 오류."""
        note = Path(self.out_["note"])
        bad = note.read_bytes() + b"\xff\xfe"
        note.write_bytes(bad)
        st = self.state(self.rid)
        for f in st["output_files"]:
            if Path(f["path"]) == note:
                f["sha256"] = ee._sha(bad)                                     # 해시는 맞춰 디코딩 단계까지 가게
        (self.runs / self.rid / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        code, r = self.main("mindmap", self.rid)
        self.assertEqual((code, r["action"]), (2, "refused"))
        self.assertIn("UTF-8", r["error"])
        (self.runs / self.rid / "state.json").write_text("[1, 2]", encoding="utf-8")
        code, r = self.main("mindmap-export", self.rid)
        self.assertEqual((code, r["action"]), (2, "refused"))

    @unittest.skipUnless(hasattr(os, "mkfifo") and hasattr(signal, "SIGALRM"), "FIFO·SIGALRM은 POSIX에만 있다")
    def test_non_regular_file_at_name_is_not_read(self):
        """회귀(silent-failure 검토): 같은 이름이 폴더·FIFO면 읽지 않고 새 이름으로 쓴다(전에는 폴더면 failed, FIFO면 멈춤)."""
        (self.vault / f"{CK}-mindmap.canvas").mkdir()
        os.mkfifo(self.vault / f"{CK}-mindmap-v2.canvas")
        old = signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("FIFO를 열다 멈췄다")))
        signal.alarm(5)
        try:
            code, r = self.main("mindmap-export", self.rid)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
        self.assertEqual((code, r["action"], Path(r["path"]).name), (0, "exported", f"{CK}-mindmap-v3.canvas"))
        self.assertIn("일반 파일이 아님", r["reason"])

    def big_note_run(self, extra):
        """extra줄을 4절에 더한 통과 run(해석 태그라 숫자 점검 없음)을 만든다."""
        lines = "".join(f"- 덧붙인 항목 {i}이다 [해석].\n" for i in range(extra))
        self.fake.outputs = [GOOD.replace("## 5. 결과", lines + "\n## 5. 결과", 1)]
        time.sleep(1.1)                                                        # run-id(초 단위)가 겹치지 않게
        code, out = self.main("explain", CK, "--no-export")
        self.assertEqual((code, out["status"]), (0, "passed"))
        return out["run_id"], Path(out["note"])

    def test_limits_leave_room_for_real_notes(self):
        """상한은 지금 통과 노트 최대치(23,934바이트·노드 178개, 측정)보다 넉넉하다."""
        self.assertGreaterEqual(mm.MAX_NOTE_BYTES, 10 * 23934)
        self.assertGreaterEqual(mm.MAX_NODES, 8 * 178)

    def test_too_many_nodes_refused_for_tree_and_canvas(self):
        """회귀: 노드 상한을 넘는 통과 노트는 트리·Canvas 모두 명확한 오류로 거절, Vault에 쓰지 않음."""
        rid, _note = self.big_note_run(mm.MAX_NODES)
        with self.assertRaises(mm.TooLarge) as cm:
            mm.build_tree(_note.read_text("utf-8"))
        self.assertIn("노드", str(cm.exception))
        for cmd in ("mindmap", "mindmap-export"):
            with self.subTest(cmd=cmd):
                code, r = self.main(cmd, rid)
                self.assertEqual((code, r["action"], r.get("code")), (2, "refused", "too_large"))
                self.assertIn(f"{mm.MAX_NODES:,}", r["error"])
        self.assertEqual((list(self.vault.iterdir()), self.canvas_log()), ([], []))
        code, ok = self.main("mindmap", self.rid)                               # 보통 노트는 그대로 통과
        self.assertEqual((code, ok["format"]), (0, mm.FORMAT))

    def test_too_large_note_refused_before_check(self):
        """회귀: 노트 바이트 상한을 넘으면 점검·변환 전에 거절(트리·Canvas 같음)."""
        with self.assertRaises(mm.TooLarge) as cm:
            mm.build_tree("# 큰 노트\n" + "가" * (mm.MAX_NOTE_BYTES // 3 + 1))
        self.assertIn("바이트", str(cm.exception))
        rid, _note = self.big_note_run(40)
        with mock.patch.object(mm, "MAX_NOTE_BYTES", 2000), \
                mock.patch.object(ec, "check_text", side_effect=AssertionError("점검까지 갔다")):
            for cmd in ("mindmap", "mindmap-export"):
                with self.subTest(cmd=cmd):
                    code, r = self.main(cmd, rid)
                    self.assertEqual((code, r["action"], r.get("code")), (2, "refused", "too_large"))
                    self.assertIn("바이트", r["error"])
        self.assertEqual(list(self.vault.iterdir()), [])

    def test_bad_run_id_rejected(self):
        for cmd in ("mindmap", "mindmap-export"):
            with self.assertRaises(SystemExit):
                self.main(cmd, "../../etc")

    def test_write_failure_is_reported_not_silent(self):
        real_fdopen = os.fdopen

        def broken(fd, mode="r", *a, **kw):
            f = real_fdopen(fd, mode, *a, **kw)
            if "w" in mode:
                f.write = mock.Mock(side_effect=OSError(28, "No space left on device"))
            return f
        with mock.patch.object(mm.os, "fdopen", broken):
            code, r = self.main("mindmap-export", self.rid)
        self.assertEqual((code, r["action"]), (2, "failed"))                  # 요청 문제가 아니라 장애
        self.assertIn("일부만 쓰였을 수", r["error"])
        self.assertIn(f"{CK}-mindmap.canvas", r["error"])
        self.assertEqual(self.canvas_log(), [])

    def test_log_failure_after_write_is_reported(self):
        with mock.patch.object(ee, "_log", side_effect=OSError(13, "Permission denied")):
            code, r = self.main("mindmap-export", self.rid)
        self.assertEqual((code, r["action"]), (0, "exported"))
        self.assertIn("Permission denied", r["log_error"])
        self.assertTrue(Path(r["path"]).is_file())


class MovedResultsTest(RunBase):
    """#72 3-3: 옛 결과 폴더에서 통과한 explain run을 지금 결과 폴더(library/results/runs)로 옮긴 뒤에도 내보내기·마인드맵이 통과 노트로 알아본다
    (기록의 옛 절대 경로를 run 폴더 기준으로 읽는다). 내용이 다르면 여전히 '해시' 사유로 거절한다."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(pr, "MINDMAP_EXPORT_LOG", self.log.parent / "mindmap-export.jsonl")
        p.start()
        self.addCleanup(p.stop)
        self.old = Path(self.tmp.name) / "Outputs" / "paper-pipeline" / "claude" / "runs"
        self.fake.outputs = [GOOD]
        with mock.patch.object(pr, "OUT_RUNS", self.old):
            _, out = self.main("explain", CK, "--no-export")
        self.rid = out["run_id"]
        self.assertEqual(self.state(self.rid)["output_files"][0]["path"], str(self.old / self.rid / f"{CK}-explain.md"))
        self.out.mkdir(parents=True)
        (self.old / self.rid).rename(self.out / self.rid)

    def test_export_mindmap_and_tree_pass_after_move(self):
        code, res = self.main("export", self.rid)
        self.assertEqual((code, res["action"]), (0, "exported"), res)
        fm, _ = pr.read_note(Path(res["path"]))
        self.assertEqual(fm["source"], f"results/runs/{self.rid}/{CK}-explain.md")       # 새 자리(자료 폴더 기준)
        code, canvas = self.main("mindmap-export", self.rid)
        self.assertEqual((code, canvas["action"]), (0, "exported"), canvas)
        self.assertEqual(self.main("mindmap", self.rid)[1]["run_id"], self.rid)
        self.assertFalse(self.old.joinpath(self.rid).exists())

    def test_tampered_moved_note_refused_for_hash(self):
        note = self.out / self.rid / f"{CK}-explain.md"
        note.write_text(note.read_text("utf-8").replace("Toy Paper다", "Toy Paper이다"), encoding="utf-8")
        for cmd in ("export", "mindmap-export"):
            with self.subTest(cmd=cmd):
                code, res = self.main(cmd, self.rid)
                self.assertEqual((code, res["action"]), (2, "refused"))
                self.assertIn("해시", res["error"])
        self.assertEqual(list(self.vault.iterdir()), [])

    def test_unresolvable_out_dir_refused(self):
        """수정 1회차 F1: 기록 out_dir가 run 폴더가 아니면(옛 공용 폴더) 기록 경로로 돌아가지 않고 위치 사유로 거절한다."""
        sf = self.runs / self.rid / "state.json"
        sf.write_text(json.dumps(self.state(self.rid) | {"out_dir": str(self.old)}), encoding="utf-8")
        code, res = self.main("export", self.rid)
        self.assertEqual((code, res["action"]), (2, "refused"))
        self.assertIn("바로 아래가 아니다", res["error"])
        self.assertEqual(list(self.vault.iterdir()), [])


if __name__ == "__main__":
    import unittest
    unittest.main()
