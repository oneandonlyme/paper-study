"""목록 화면의 논문별 작업 카드: 실제 index.html·list.js를 헤드리스 Chrome에서 돌리고 /api 응답만 모의한다.

묶기 규칙(여러 실행·해설+번역·이어 하기·진행 중 먼저·최신 실패 + 앞선 통과·목록에 없음·run_id 없음·0건·20건 초과), 웹/웹 밖 횟수,
다시 그려도 펼침·초점·스크롤 유지, 카드 ↔ 행 이동, 조회 실패, 옛 API 응답, 악성 글자. 파일은 모두 file:// 로컬이고 바깥 주소를 부르지 않는다.
"""
import concurrent.futures
import json
import os
import re
import tempfile
import unittest
from pathlib import Path

from test_layout import STATIC, find_chrome, run_outer, scene_module

SIZES = [(390, 844), (768, 1024), (1440, 900)]
EVIL = """"><img src=x onerror="__xss=1">'"""

COMMON = r"""<script>
const EVIL = __EVIL__;
let n = 0;
// 최근 순으로 적는다(서버 순서). id는 만든 차례
const job = (citekey, status, x = {}) => ({ id: `j${++n}`, kind: "citekey", op: "explain", citekey, target: citekey, status, created: "2026-11-30T10:00:00",
  started: status === "queued" ? null : "2026-11-30T10:00:01", ended: ["queued", "running"].includes(status) ? null : "2026-11-30T10:02:08", run_id: null, stage: null, attempt: null,
  failure: null, message: null, note_run_id: null, ...x });
const run = (id, x = {}) => ({ run_id: id, ...x });
const ok = (id, x = {}) => ({ run_id: id, note_run_id: id, message: `통과 ${id}`, ...x });
const paper = (citekey, x = {}) => ({ citekey, title: `제목 ${citekey}`, authors: "Kim", year: 2025, venue: "CCS", pdf: true, upload: false, demo: false, verified: null,
  explain: { count: 0, latest: null, passed_run: null, run_ids: [] }, translate: { count: 0, latest: null, run_ids: [] }, ...x });
const runs = (ids, status = "passed") => ({ count: ids.length, run_ids: ids, latest: ids.length ? { run_id: ids[0], status, check: status === "passed" ? "passed" : null, created: "2026-11-30T09:00:00" } : null, passed_run: ids[0] || null });
const api = { jobs: { runner: true, hold: null, jobs: [] }, papers: { papers: [], counts: { total: 0, pdf: 0, explained: 0, verified: 0 }, demo: false }, fail: null, reading: { marks: {}, problem: null, suggest: [] }, calls: { "/api/jobs": 0, "/api/papers": 0, "/api/reading": 0 }, other: [] };
window.fetch = async (url) => {
  if (!(url in api.calls)) api.other.push(url); else api.calls[url]++;
  if (api.fail === url) return new Response(JSON.stringify({ error: "서버 오류" }), { status: 500 });
  return new Response(JSON.stringify(url === "/api/jobs" ? api.jobs : url === "/api/reading" ? api.reading : api.papers), { status: 200 });
};
const $ = (id) => document.getElementById(id);
const sleep = (ms) => (window.__mark?.("sleep " + ms), new Promise((r) => setTimeout(r, ms)));
const text = (e) => e.textContent.replace(/\s+/g, " ").trim();
const all = (root, sel) => [...root.querySelectorAll(sel)];
const line = (e) => ({ status: e.dataset.status, who: text(e.querySelector(".who")), meta: text(e.querySelector(".meta")), bad: e.querySelector(".meta").classList.contains("bad"),
  links: all(e, "a").map((a) => [text(a), a.getAttribute("href")]), cancel: all(e, "[data-cancel]").length, seen: e.checkVisibility() });
const cards = () => all($("jobs"), ".job-card").map((c) => ({ ck: c.dataset.ck, title: text(c.querySelector(".jc-name")), go: text(c.querySelector(".jc-head")).replace(text(c.querySelector(".jc-name")), "").trim(),
  lines: all(c, ":scope > .job").map(line), summary: c.querySelector("summary") ? text(c.querySelector("summary")) : null, prev: all(c, "details .job").map(line) }));
const rows = () => Object.fromEntries(all($("rows"), "tr[data-ck]").map((r) => [r.dataset.ck, { explain: text(r.querySelector('[data-label="해설"]')), translate: text(r.querySelector('[data-label="번역"]')),
  check: text(r.querySelector('[data-label="check"]')), jobs: r.querySelector(".p-jobs") ? text(r.querySelector(".p-jobs")) : null }]));
const card = (ck) => all($("jobs"), "[data-ck]").find((e) => e.dataset.ck === ck);
const row = (ck) => all($("rows"), "[data-ck]").find((e) => e.dataset.ck === ck);
const focusKey = () => document.activeElement.dataset.fk || (document.activeElement.dataset.ck ? `${document.activeElement.tagName}:${document.activeElement.dataset.ck}` : document.activeElement.tagName);
const inView = (e) => { const r = e.getBoundingClientRect(); return r.height > 0 && r.top < innerHeight && r.bottom > 0; };
</script>
"""

MAIN = r"""
  const E = ["EA2", "EA1", "KX", "PX"], evilRun = `20261130-000000-${EVIL}`;
  const running = job("sample2007how", "running", { op: "resume", stage: "chunk-1", run_id: "KT1", target: "KT1" });
  api.jobs.jobs = [
    job("newpaper2026", "queued", { kind: "upload" }),                                        // 목록에 없는 citekey
    job("beta2024", "queued", { op: "translate" }), job("beta2024", "queued"),               // 해설·번역이 함께 대기
    running,
    job("alpha2025", "failed", { message: "시작 못 함: 점검 전 실패" }),                        // run_id 없음, 최신 실패
    job("alpha2025", "passed", ok("EA2", { export: { path: "/v/노트 폴더/alpha2025-explain.md" } })),
    job("alpha2025", "passed", ok("TA2", { op: "resume" })), job("alpha2025", "interrupted", run("TA2", { op: "translate", message: "서버가 꺼져 중단함" })),
    job("alpha2025", "failed", run("EA0", { message: "옛 실패" })),
    job("sample2007how", "cancelled", { op: "resume", run_id: "KT0", started: null, message: "사용자가 대기 작업을 취소함" }),   // 시작하지 않은 이어 하기
    job("sample2007how", "passed", ok("K1")),
    job(EVIL, "failed", { kind: "upload", message: EVIL, target: EVIL, run_id: evilRun }), job(EVIL, "passed", ok(evilRun, { export: { path: `/x/${EVIL}` } })),
    job("regonly2026", "failed", { failure: { code: "spawn_error" } }),
    ...Array.from({ length: 12 }, (_, i) => job(`many${i}`, "passed", ok(`M${i}`))),
  ];
  api.papers.papers = [
    paper("alpha2025", { explain: runs(["EA2", "EA1", "EA0"]), translate: runs(["TA2"]) }),
    paper("sample2007how", { explain: runs(["K9", "K8", "K1", "K0"]), translate: runs(["KT1", "KT0"], "running") }),
    paper("dummy2022sample", { explain: runs(["P4", "P3", "P2", "P1"]), translate: runs(["PT"]) }),
    paper("beta2024"), paper(EVIL, { title: `<b>${EVIL}</b>`, explain: runs([evilRun]) }), paper("regonly2026", { pdf: false }),
  ];
  await import("__MODULE__");
  await sleep(300);
  out.cards = cards(); out.rows = rows(); out.state = text($("genState")); out.total = all($("jobs"), ".job").length;
  // 바뀐 것이 없으면 요소를 다시 만들지 않는다(경과 시간 글자만 바뀐다)
  if (!$("topGrid").getClientRects().length) $("genMore").click();
  const keep = card("alpha2025"), since = () => text(card("sample2007how").querySelector("[data-since]")), t0 = since();
  await sleep(2300);
  out.idle = { same: keep.isConnected, ticked: since() !== t0, polls: api.calls["/api/jobs"], papers: api.calls["/api/papers"] };
  // 펼침·초점·스크롤: 사용자가 펼치고, 다른 카드의 내용이 바뀌어 다시 그려도 남는다
  keep.querySelector("summary").focus(); keep.querySelector("summary").click();
  $("jobs").scrollTop = 120;
  running.stage = "chunk-2";
  await sleep(2300);
  const now = card("alpha2025");
  out.redraw = { replaced: !keep.isConnected, open: now.querySelector("details").open, focus: focusKey(), scroll: $("jobs").scrollTop, prevSeen: all(now, "details .job").every((e) => e.checkVisibility()),
    closed: card(EVIL).querySelector("details").open };
  // 실행 중 취소 단추에 초점 → 작업이 끝나 단추가 없어지면 그 카드로. 표도 새로 읽는다
  card("sample2007how").querySelector("[data-cancel]").focus();
  const before = api.calls["/api/papers"];
  Object.assign(running, { status: "passed", ended: "2026-11-30T10:09:00", note_run_id: "KT1", message: "번역 통과" });
  api.papers.papers[1].translate = runs(["KT1", "KT0"]);
  await sleep(2300);
  out.done = { focus: focusKey(), reloaded: api.calls["/api/papers"] - before, rows: rows()["sample2007how"], open: card("alpha2025").querySelector("details").open, first: cards()[0].ck };
  // 조회 실패: 마지막 목록과 펼침을 남기고 알린다 → 되돌아오면 알림이 없어진다
  api.fail = "/api/jobs";
  await sleep(2300);
  out.fail = { error: text($("jobs").querySelector(".error-box")), cards: cards().length, open: card("alpha2025").querySelector("details").open };
  api.fail = "/api/papers"; api.jobs.jobs[0].status = "cancelled"; api.jobs.jobs[0].ended = "2026-11-30T10:10:00";
  await sleep(10300);
  out.fail2 = { jobs: all($("jobs"), ".error-box").length, rows: text($("rows").querySelector(".error-box")), kept: Boolean(row("alpha2025")), open: card("alpha2025").querySelector("details").open };
  api.fail = null;
  await sleep(10300);
  out.back = { rows: all($("rows"), ".error-box").length, kept: Boolean(row("alpha2025")) };
  // 카드 → 행: 범위·검색 때문에 안 보이면 그것만 바꾼다(저장한 범위는 그대로)
  const go = (ck) => card(ck).querySelector("[data-to-paper]").click();
  const type = (v) => { $("q").value = v; $("q").dispatchEvent(new Event("input", { bubbles: true })); };
  const scope = () => all($("scope"), "button").find((b) => b.getAttribute("aria-pressed") === "true").dataset.scope;
  document.querySelector('#scope [data-scope="work"]').click(); type("beta");
  go("alpha2025");
  out.go1 = { focus: focusKey(), q: $("q").value, scope: scope(), view: inView(row("alpha2025")), flash: row("alpha2025").classList.contains("flash") };
  document.querySelector('#scope [data-scope="explained"]').click(); type("제목");
  go("regonly2026");
  out.go2 = { focus: focusKey(), q: $("q").value, scope: scope(), view: inView(row("regonly2026")), saved: localStorage.getItem("pw.scope") };
  await sleep(2300); out.go2.flash = row("regonly2026").classList.contains("flash");
  go(EVIL); out.go3 = { focus: focusKey(), view: inView(row(EVIL)) };
  // 행 → 카드: 휴대폰에서 접혀 있으면 펼친다
  if ($("genMore").getClientRects().length) $("genMore").click();
  out.collapsed = !$("topGrid").getClientRects().length;
  row("alpha2025").querySelector("[data-to-jobs]").click();
  out.back1 = { focus: focusKey(), view: inView(card("alpha2025")), expanded: $("genMore").getAttribute("aria-expanded"), grid: $("topGrid").getClientRects().length > 0, gen: document.querySelector(".list-main").classList.contains("gen-open") };
  out.safe = { xss: window.__xss === undefined, img: all(document, "#jobs img, #rows img, #jobs b, #rows b").length, other: api.other,
    hrefs: all(document, "#jobs a, #rows a").map((a) => a.getAttribute("href")).filter((h) => !/^\/paper\/[^"<>\/?]+(\?(run=[^"<>&]+|tab=translate))?$/.test(h)) };
  out.tap = all(document, "#jobs .btn, #jobs summary, #rows .p-jobs .btn").filter((e) => e.checkVisibility()).map((e) => Math.round(e.getBoundingClientRect().height));
  out.width = document.documentElement.scrollWidth; out.wrap = document.querySelector(".table-wrap").scrollWidth - document.querySelector(".table-wrap").clientWidth;
"""

# 허용 길이의 긴 citekey(84·100자 영문, 한글 위주 UTF-8 200바이트, 24자 대문자)와 실행 중 단계·긴 실패 코드·긴 run-id
WIDE_SIZES = [(360, 740), (390, 844), (430, 932), (768, 1024), (901, 800), (930, 800), (960, 800), (1000, 800), (1001, 800), (1024, 768), (1440, 900)]
WIDE_KEYS = ["verylongcitekey2026" + ("withoutanyseparators" * 4)[:65], "X" * 96 + "2026", "김가나다라마바사아자차카타파하" * 4 + "abcdefgh2026ijklmnop", "W" * 20 + "2026"]
WIDE = r"""
  const KEYS = __KEYS__, tok = "Supercalifragilisticexpialidocious".repeat(4);
  const sum = (ck, status) => ({ count: 123, run_ids: [`20261130-000000-${ck}-explain`], passed_run: null,
    latest: { run_id: `20261130-000000-${ck}-explain`, status, current: "explain", check: null, failure_code: status === "failed" ? "format_unrecognized" : null, created: "2026-11-30T09:00:00" } });
  const wide = KEYS.map((ck, i) => paper(ck, { title: i % 3 ? `긴 제목 ${tok}` : ck, authors: `${tok} 외 12명`, venue: `Proceedings of ${tok}`, pdf: i % 2 === 0, upload: i % 2 === 1, verified: { source: "legacy" },
    explain: sum(ck, i === 1 ? "failed" : "running"), translate: sum(ck, ["running", "interrupted", "running", "failed"][i]) }));
  const short = [paper("alpha2025", { explain: { ...runs(["E1"], "failed"), passed_run: null }, translate: runs(["T1"]) }), paper("pretendname2025defeating", { title: "pretendname2025defeating" })];
  api.jobs.jobs = KEYS.flatMap((ck) => [job(ck, "running", { op: "resume", stage: "chunk-12", attempt: 2, run_id: `20261130-000000-${ck}-translate` }), job(ck, "running", { stage: "explain", attempt: 2, run_id: `20261130-000000-${ck}-explain` }),
    job(ck, "failed", { message: `오류 ${tok}`, run_id: `20261129-000000-${ck}-explain` })]);
  api.papers.papers = [...short, ...wide];
  await import("__MODULE__");
  await sleep(300);
  if (!$("topGrid").getClientRects().length) $("genMore").click();
  all($("jobs"), "details").forEach((d) => { d.open = true; });
  const wrap = document.querySelector(".table-wrap"), table = document.querySelector("table.papers");
  const over = () => ({ doc: document.documentElement.scrollWidth - document.documentElement.clientWidth /* 세로 스크롤 막대 폭은 빼고(Linux·Windows) */, wrap: wrap.scrollWidth - wrap.clientWidth, jobs: $("jobs").scrollWidth - $("jobs").clientWidth,
    cell: all($("rows"), "td").filter((t) => t.scrollWidth > t.clientWidth + 1).length, tight: table.classList.contains("tight") });
  const lines = () => all($("rows"), 'td[data-label="PDF"] .badge, td[data-label="해설"] .badge, td[data-label="번역"] .badge').filter((e) => e.getBoundingClientRect().height > 24).length;   // 짧은 배지가 두 줄이 되도록 열이 눌리지 않는다
  const type = async (v) => { $("q").value = v; $("q").dispatchEvent(new Event("input", { bubbles: true })); await sleep(100); return over(); };
  out.both = over(); out.lines = lines();
  // 표 안의 단추에 초점이 있는 채로 다시 그려도 맞춘다
  table.classList.remove("tight"); const b = row("alpha2025").querySelector("[data-gen]"); b.focus(); api.jobs.jobs[0].status = "passed"; await sleep(2300);
  out.focused = { ...over(), focus: focusKey(), moved: !b.isConnected };
  out.each = []; for (const ck of KEYS) out.each.push(await type(ck));                   // 열 너비를 정할 다른 행이 없을 때
  out.short = [await type("alpha2025"), await type("pretendname")];
  out.cut = []; await type("");
  if (getComputedStyle(wrap).overflowX === "hidden") out.cut.push("table-wrap");
  for (const e of all($("rows"), ".p-title, .p-sub, .p-sub code, td, .badge")) { const c = getComputedStyle(e); if (c.overflowX !== "visible" || c.textOverflow === "ellipsis" || c.display.includes("-webkit-box")) out.cut.push(e.className); }
"""

SMALL = r"""
  const scenes = {
    empty: () => {}, no_runner: () => { api.jobs.runner = false; api.jobs.jobs = [job("alpha2025", "passed", ok("EA2"))]; },
    hold: () => { api.jobs.hold = { reason: `남은 프로세스 ${EVIL}`, since: "2026-11-30T10:00:00" }; },
    old_api: () => { api.papers.papers = api.papers.papers.map((p) => { delete p.translate; delete p.explain.run_ids; return p; }); api.jobs.jobs = [{ ...job("alpha2025", "passed", ok("EA2")), op: undefined }]; },
    papers_fail: () => { api.fail = "/api/papers"; api.jobs.jobs = [job("alpha2025", "passed", ok("EA2"))]; },
    jobs_fail: () => { api.fail = "/api/jobs"; },
    unread: () => { api.jobs.runner = false; },
    late: () => { api.papers.papers[0].explain.passed_run = null; let k = 0; window.fetch = async (url, o = {}) => { const body = (x) => new Response(JSON.stringify(x), { status: 200 });
      if (url === "/api/papers") return body(api.papers);
      if (o.method === "POST") return body(job("alpha2025", "queued"));
      if (k++) return body({ runner: true, hold: null, jobs: [job("alpha2025", "cancelled", run("EA2"))] });
      await sleep(800); return body({ runner: true, hold: null, jobs: [job("alpha2025", "running", run("EA2"))] }); }; },
    gen: () => { const none = { count: 0, latest: null, passed_run: null, run_ids: [] }, failed = { ...runs(["F1"], "failed"), passed_run: null };
      api.papers.papers = [["passed", runs(["P1"])], ["failed", failed], ["stopped", { ...runs(["S1"], "interrupted"), passed_run: null }], ["none", none]]
        .flatMap(([k, explain]) => [paper(`${k}_pdf`, { explain }), paper(`${k}_nopdf`, { explain, pdf: false, upload: true })]); },
    odd: () => { api.jobs.jobs = [job(null, "weird", { op: "mystery", failure: "x", export: { path: 3 } }), job("alpha2025", "failed", { message: "" }), job("alpha2025", "running", { run_id: "EA2" })]; },
  };
  api.papers.papers = [paper("alpha2025", { explain: runs(["EA2", "EA1"]), translate: runs(["TA1"]) })];
  scenes["__SCENE__"]();
  await import("__MODULE__");
  await sleep(300);
  if ("__SCENE__" === "late") { document.querySelector("[data-gen]").click(); await sleep(1200); }
  out.gen = Object.fromEntries(all($("rows"), "tr[data-ck]").map((r) => [r.dataset.ck, Boolean(r.querySelector("[data-gen]"))]));
  out.state = text($("genState")); out.cards = cards(); out.rows = rows(); out.jobs = text($("jobs")); out.table = text($("rows")); out.errors = all(document, "#jobs .error-box, #rows .error-box").map(text);
"""


def run_scene(script, sizes=SIZES, scene=""):
    with tempfile.TemporaryDirectory(prefix="pw-cards-", ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        page = re.sub(r"<script\b[^>]*>.*?</script>\s*", "", (STATIC / "index.html").read_text("utf-8"), flags=re.S).replace('"/static/', f'"{STATIC.as_uri()}/')
        body = scene_module(script).replace("__MODULE__", (STATIC / "js" / "list.js").as_uri()).replace("__SCENE__", scene).replace("__KEYS__", json.dumps(WIDE_KEYS))
        (tmp / "page.html").write_text(page.replace("</body>", COMMON.replace("__EVIL__", json.dumps(EVIL).replace("</", "<\\/")) + body + "</body>"), "utf-8")
        return run_outer(find_chrome(), tmp, sizes=sizes)


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class JobCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with concurrent.futures.ThreadPoolExecutor(len(SIZES)) as pool:       # 초점이 iframe끼리 옮겨 다니지 않게 크기마다 따로(실제 시간이라 함께 돌린다)
            cls.res = [r for got in pool.map(lambda size: run_scene(MAIN, [size]), SIZES) for r in got.values()]

    def each(self):
        self.assertEqual([tuple(r["vp"]) for r in self.res], SIZES)
        for r in self.res:
            self.assertNotIn("error", r, r.get("error"))
        return self.res

    def card(self, r, ck):
        return next(c for c in r["cards"] if c["ck"] == ck)

    def test_jobs_are_grouped_by_paper(self):
        for r in self.each():
            cks = [c["ck"] for c in r["cards"]]
            self.assertEqual(len(cks), len(set(cks)))
            self.assertEqual((len(cks), r["total"]), (18, 26))                 # 20건을 넘어도 모두 카드 안에 있다
            a = self.card(r, "alpha2025")
            self.assertIn("제목 alpha2025", a["title"])
            self.assertIn("alpha2025", a["title"])
            self.assertEqual([(x["status"], x["who"]) for x in a["lines"]], [("failed", "해설"), ("passed", "번역(이어 하기)")])
            self.assertEqual(a["summary"], "이전 실행 3건 · 실패 1 · 중단 1")      # 접힌 실패도 수로 보인다
            self.assertEqual([x["who"] for x in a["prev"]], ["해설", "번역", "해설"])
            self.assertIn("노트: alpha2025-explain.md", a["prev"][0]["meta"])
            self.assertIn("2026.11.30. 10:02 · 통과 EA2 · 2분 7초", a["prev"][0]["meta"])
            self.assertEqual(a["prev"][0]["links"], [["결과 열기", "/paper/alpha2025?run=EA2"]])
            self.assertFalse(any(x["seen"] for x in a["prev"]))                # 접혀 있다
            self.assertEqual(a["lines"][1]["links"], [["결과 열기", "/paper/alpha2025?tab=translate"]])   # 번역은 번역 탭에서

    def test_active_first_and_failure_is_visible(self):
        for r in self.each():
            self.assertEqual([c["ck"] for c in r["cards"]][:4], ["sample2007how", "newpaper2026", "beta2024", "alpha2025"])   # 실행 중 → 대기 → 최근 순
            k = self.card(r, "sample2007how")
            self.assertEqual([(x["status"], x["who"], x["cancel"]) for x in k["lines"]], [("passed", "해설", 0), ("running", "번역(이어 하기)", 1)])
            self.assertRegex(k["lines"][1]["meta"], r"^chunk-1 · \d+[분초].* 경과 · 2026\.11\.30\. 10:00 시작 · KT1$")
            self.assertEqual([(x["status"], x["who"], x["cancel"]) for x in self.card(r, "beta2024")["lines"]], [("queued", "해설", 1), ("queued", "번역", 1)])
            a = self.card(r, "alpha2025")["lines"][0]
            self.assertTrue(a["bad"])
            self.assertIn("시작 못 함: 점검 전 실패", a["meta"])
            self.assertIn("실행 기록 없음", a["meta"])
            self.assertEqual(a["links"], [["이전 결과 열기", "/paper/alpha2025?run=EA2"]])
            self.assertIn("spawn_error", self.card(r, "regonly2026")["lines"][0]["meta"])      # 메시지가 없으면 실패 코드
            self.assertEqual(r["state"], "진행 4건 · 최근 실패·중단 3건")
            self.assertEqual(r["done"]["first"], "newpaper2026")

    def test_link_to_paper_or_not_in_list(self):
        for r in self.each():
            self.assertEqual(self.card(r, "newpaper2026")["go"], "목록에 없음")
            self.assertEqual(self.card(r, "alpha2025")["go"], "논문 행으로")
            self.assertEqual(r["go1"], {"focus": "TR:alpha2025", "q": "", "scope": "work", "view": True, "flash": True})
            self.assertEqual(r["go2"], {"focus": "TR:regonly2026", "q": "제목", "scope": "all", "view": True, "saved": "explained", "flash": False})
            self.assertEqual(r["go3"], {"focus": f"TR:{EVIL}", "view": True})

    def test_row_shows_jobs_and_counts(self):
        for r in self.each():
            rows = r["rows"]
            self.assertEqual(rows["alpha2025"], {"explain": "통과 3회 · 웹 2", "translate": "통과 1회 · 웹 1", "check": "passed", "jobs": "작업 5건"})
            self.assertEqual(rows["sample2007how"]["explain"], "통과 4회 · 웹 1")
            self.assertEqual(rows["sample2007how"]["translate"], "실행 중 2회 · 웹 1")   # 시작하지 않은 이어 하기(KT0)는 세지 않는다
            self.assertEqual(rows["sample2007how"]["jobs"], "작업 3건번역(이어 하기) 실행 중")
            self.assertEqual(rows["beta2024"], {"explain": "없음", "translate": "없음", "check": "—", "jobs": "작업 2건번역 대기해설 대기"})
            self.assertEqual(rows["dummy2022sample"], {"explain": "통과 4회 · 웹 없음", "translate": "통과 1회 · 웹 없음", "check": "passed", "jobs": None})
            self.assertEqual(r["done"]["rows"]["translate"], "통과 2회 · 웹 1")
            self.assertEqual(r["done"]["rows"]["jobs"], "작업 3건")

    def test_row_opens_collapsed_panel_on_phone(self):
        for r in self.each():
            phone = r["vp"][0] <= 760
            self.assertEqual(r["collapsed"], phone)
            self.assertEqual(r["back1"], {"focus": "LI:alpha2025", "view": True, "expanded": "true" if phone else "false", "grid": True, "gen": phone})

    def test_redraw_keeps_open_focus_scroll(self):
        for r in self.each():
            self.assertTrue(r["idle"]["same"], "바뀐 것이 없으면 요소를 다시 만들지 않는다")
            self.assertTrue(r["idle"]["ticked"])
            self.assertGreaterEqual(r["idle"]["polls"], 2)
            self.assertEqual(r["idle"]["papers"], 1)
            self.assertEqual(r["redraw"], {"replaced": True, "open": True, "focus": "s:alpha2025", "scroll": 120, "prevSeen": True, "closed": False})
            self.assertEqual((r["done"]["focus"], r["done"]["reloaded"], r["done"]["open"]), ("LI:sample2007how", 1, True))

    def test_failed_reads_keep_last_state(self):
        for r in self.each():
            self.assertIn("작업 상태를 읽지 못했습니다: 서버 오류", r["fail"]["error"])
            self.assertEqual((r["fail"]["cards"], r["fail"]["open"]), (18, True))
            self.assertEqual((r["fail2"]["jobs"], r["fail2"]["kept"], r["fail2"]["open"]), (0, True, True))
            self.assertIn("목록을 불러오지 못했습니다: 서버 오류", r["fail2"]["rows"])
            self.assertEqual(r["back"], {"rows": 0, "kept": True})

    def test_hostile_text_and_layout(self):
        for r in self.each():
            self.assertEqual(r["safe"], {"xss": True, "img": 0, "other": [], "hrefs": []})
            e = self.card(r, EVIL)
            self.assertIn(EVIL, e["title"])
            self.assertIn(EVIL, e["lines"][0]["meta"])
            self.assertLessEqual(r["width"], r["vp"][0])
            self.assertEqual(r["wrap"], 0)
            if r["vp"][0] <= 900:
                self.assertGreaterEqual(min(r["tap"]), 44)


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class WideIdTests(unittest.TestCase):
    """긴 citekey가 있어도 문서·표 칸·작업 칸이 옆으로 밀리지 않고, 보통 글의 표 배치는 그대로다(tight 없음).
    폭이 바뀔 때 다시 맞추는 것(ResizeObserver)은 이 시험에서 보지 않는다."""

    def test_nothing_moves_sideways(self):
        from app.catalog import valid_citekey
        if os.name != "nt":                                                     # Windows 상한(50자)보다 긴 macOS·Linux 상한의 키로 잰다(더 엄하다)
            self.assertTrue(all(valid_citekey(ck) for ck in WIDE_KEYS), "허용 길이의 citekey로 잰다")
        self.assertEqual([len(ck) for ck in WIDE_KEYS[:2]] + [len(WIDE_KEYS[2].encode("utf-8"))], [84, 100, 200])
        res = run_scene(WIDE, WIDE_SIZES)
        self.assertEqual(sorted(res), sorted(f"{w}x{h}" for w, h in WIDE_SIZES))
        for key, r in res.items():
            with self.subTest(size=key):
                self.assertNotIn("error", r, r.get("error"))
                self.assertEqual(r["lines"], 0)
                for name, o in [("모두", r["both"]), ("초점", r["focused"])] + list(zip(WIDE_KEYS, r["each"])) + [("짧은", x) for x in r["short"]]:
                    self.assertEqual({k: o[k] for k in ("doc", "wrap", "jobs", "cell")}, {"doc": 0, "wrap": 0, "jobs": 0, "cell": 0}, name)
                self.assertEqual(r["cut"], [], "글을 자르거나 감추지 않는다")
                self.assertEqual([x["tight"] for x in r["short"]], [False, False], "보통 글의 표는 전과 같은 배치다")
                if r["vp"][0] > 900:
                    self.assertTrue(r["both"]["tight"])
        solo = run_scene(WIDE, [(1440, 900)])["1440x900"]["focused"]           # 초점이 iframe끼리 옮겨 다니지 않게 따로
        self.assertEqual((solo["focus"], solo["moved"], solo["wrap"], solo["tight"]), ("g:alpha2025", True, 0, True))


@unittest.skipUnless(find_chrome(), "Chrome 없음")
class JobCardEdgeTests(unittest.TestCase):
    def scene(self, name):
        r = run_scene(SMALL, [(1440, 900)], name)["1440x900"]
        self.assertNotIn("error", r, r.get("error"))
        return r

    def test_row_generate_button_only_without_a_passed_explanation(self):
        self.assertEqual(self.scene("gen")["gen"], {"passed_pdf": False, "passed_nopdf": False, "failed_pdf": True, "failed_nopdf": False,
                                                    "stopped_pdf": True, "stopped_nopdf": False, "none_pdf": True, "none_nopdf": False})

    def test_no_jobs(self):
        r = self.scene("empty")
        self.assertEqual((r["jobs"], r["cards"]), ("아직 작업이 없습니다.", []))
        self.assertEqual(r["rows"]["alpha2025"], {"explain": "통과 2회 · 웹 없음", "translate": "통과 1회 · 웹 없음", "check": "passed", "jobs": None})

    def test_no_runner_and_hold_notes_stay(self):
        r = self.scene("no_runner")
        self.assertTrue(r["jobs"].startswith("이 서버는 지금 실행기가 없습니다"))
        self.assertEqual(len(r["cards"]), 1)
        self.assertIn("다음 작업 보류: 남은 프로세스", self.scene("hold")["errors"][0])

    def test_old_api_response(self):                                           # 서버를 다시 켜기 전(새 칸 없음)
        r = self.scene("old_api")
        self.assertEqual(r["rows"]["alpha2025"], {"explain": "통과 2회", "translate": "확인 불가", "check": "passed", "jobs": "작업 1건"})
        self.assertEqual((r["errors"], r["cards"][0]["lines"][0]["who"]), ([], "해설"))

    def test_unread_list_is_not_reported_as_missing(self):
        r = self.scene("papers_fail")
        self.assertIn("목록을 불러오지 못했습니다", r["table"])
        self.assertEqual(r["cards"][0]["go"], "", "목록을 못 읽은 것을 '목록에 없음'으로 보이지 않는다")
        r = self.scene("jobs_fail")
        self.assertIn("작업 상태를 읽지 못했습니다", r["errors"][0])
        self.assertNotIn("아직 작업이 없습니다", r["jobs"])
        self.assertEqual(r["state"], "작업 상태를 읽지 못함")                        # 휴대폰에서 접힌 칸 옆 글
        self.assertEqual(r["rows"]["alpha2025"]["explain"], "통과 2회", "작업을 못 읽으면 웹 횟수를 0으로 보이지 않는다")

        r = self.scene("unread")                                               # 실행기 없는 서버가 빈 목록을 주면 기록을 못 읽은 것일 수 있다
        self.assertEqual(r["rows"]["alpha2025"]["explain"], "통과 2회")

    def test_late_response_does_not_bring_back_old_state(self):
        r = self.scene("late")
        self.assertEqual([x["status"] for x in r["cards"][0]["lines"]], ["cancelled"])

    def test_odd_records(self):
        r = self.scene("odd")
        self.assertEqual(sorted(c["title"] for c in r["cards"]), ["citekey 없음", "제목 alpha2025alpha2025"])
        r["cards"].sort(key=lambda c: c["ck"])
        self.assertEqual([(x["status"], x["cancel"]) for x in r["cards"][1]["lines"]], [("failed", 0), ("running", 1)])   # 최신이 아니어도 진행 중이면 접지 않는다
        self.assertIn("사유 기록 없음", r["cards"][1]["lines"][0]["meta"])


if __name__ == "__main__":
    unittest.main()
