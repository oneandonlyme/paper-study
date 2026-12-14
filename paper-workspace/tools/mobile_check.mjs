// 모바일 화면 점검(2026-11-28, 요구사항 M1~M4). headless Chrome을 DevTools 파이프(--remote-debugging-pipe, TCP 포트를 열지 않음)로
// 몰아 모든 페이지·탭을 폭 360·390·430·768·1024·1440에서 열고 다음을 잰다.
//   - M1: document.documentElement.scrollWidth <= innerWidth, 화면 밖으로 나간 요소(잘라 내는 조상이 없는 것), 가로로 스크롤되는 칸
//         (표·수식·코드·마인드맵·PDF는 허용, 그 밖의 칸이 가로로 스크롤되면 위반)
//   - M4: 읽기 본문(해설·번역·조교·아이디어)의 글자 크기·줄 간격, 누르는 곳(단추·입력·탭) 중 40px 미만
//   - M2: 좁은 화면에서 PDF와 노트가 동시에 보이지 않는지, 칩 → PDF → "노트로" 돌아오기(위치·초점)
// 시험 인스턴스(tools/mobile_trial.py)를 먼저 띄운다. 점검하는 논문 citekey(toy2026paper·demo2026math·toy2026reading·toy2026other)는
// 지어낸 이름이다: 시험 인스턴스에 그 논문이 있어야 그 상태를 잰다(demo2026math는 tests/fixtures/demo). 다른 논문으로 보려면 이름을 바꿔 쓴다.
// 이 스크립트는 생성·삭제 단추를 누르지 않는다. 127.0.0.1 밖 요청은 막고 기록한다.
//
//   node tools/mobile_check.mjs --base http://127.0.0.1:8794 --out <결과 폴더> [--shots <스크린샷 폴더>] [--prefix mobile-]
//        [--widths 360,390,430,768,1024,1440 | --sizes 360x640,390x664,...] [--states list,explain,...] [--shot-widths 390,768,1440] [--shot-states a,b] [--mock-dir <폴더>] [--geom]
// --mock-dir: 연관 논문 조회·탐색 응답을 서버 대신 이 폴더의 저장본(lookup-<citekey>.json, explore-cited.json)으로 브라우저 안에서 돌려준다
//   (시험 인스턴스는 바깥 조회를 0건으로 막아 캐시에 없는 논문은 목록이 비므로, 카드 배치를 재려고 쓴다. 바깥 요청은 생기지 않는다).
// 폭 1024는 터치 태블릿(가로)으로, 900 이하는 휴대폰·태블릿 세로(모바일·터치)로, 1440은 데스크톱(마우스)으로 에뮬레이션한다.
// 수정 1회차(2026-11-28 요구사항 재검토): 작업 줄 실행 중·긴 식별자·조교 긴 답·업로드 제안·키보드 근사 상태를 더했다. 이 상태들은
//   상태별 모의 응답(STATE MOCK)을 쓴다 — 시험 인스턴스의 실제 응답(GET, 127.0.0.1)을 받아 긴 값을 덧붙이거나(목록·논문·대화·아이디어)
//   고정 응답(작업 목록·citekey 제안)을 브라우저 안에서 돌려준다. 서버에는 아무것도 쓰지 않고 모델·바깥 호출도 없다.
// 위쪽 고정 영역(2026-11-29 H1): 휴대폰 크기(세로)에서 본문 칸이 시작하는 높이 ÷ 화면 높이가 20%를 넘으면 실패(막대·덮개는 bars·overlay로 따로 적음).
//   가로로 든 휴대폰은 비율 대신 본문이 보이는 높이(120px 이상)만 본다. LAN·Tailscale 표시는 실제 lanbar.js에 /api/health 모의 응답을 준다.
// 결과: <out>/results.json(전부), <out>/summary.md(표), <out>/network.json(요청 출처별 수). 실패가 있으면 종료 코드 1.
import { spawn } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => {
  if (a.startsWith("--")) acc.push([a.slice(2), all[i + 1]?.startsWith("--") || all[i + 1] === undefined ? "1" : all[i + 1]]);
  return acc;
}, []));
const BASE = (args.base || "http://127.0.0.1:8794").replace(/\/$/, "");
if (new URL(BASE).hostname !== "127.0.0.1") { console.error("--base는 127.0.0.1의 시험 인스턴스만 받는다"); process.exit(2); }
const OUT = args.out || "mobile-check-out";
const SHOTS = args.shots || null;
const PREFIX = args.prefix || "mobile-";
const WIDTHS = (args.widths || "360,390,430,768,1024,1440").split(",").map(Number);
const SHOT_WIDTHS = new Set((args["shot-widths"] || "390,768,1440").split(",").map(Number));
const SHOT_STATES = args["shot-states"] ? new Set(args["shot-states"].split(",")) : null;     // 스크린샷을 남길 상태(없으면 전부)
const HEIGHT = { 360: 740, 390: 844, 430: 932, 768: 1024, 1024: 768, 1440: 900 };
const SIZES = args.sizes ? args.sizes.split(",").map((s) => s.split("x").map(Number)) : WIDTHS.map((w) => [w, HEIGHT[w] || 900]);
const sizeKey = (w, h) => `${w}×${h}`;
const isPhone = (w, h) => w <= 760 || (w <= 900 && h <= 500);           // app.css·js/more.js의 휴대폰 막대 경계와 같다
const TOP_MAX = 0.2;                                                    // 위쪽 고정 영역 상한(화면 높이 대비, H1)
const NARROW = 900;                                                     // app.css 좁은 화면 경계(PDF|노트 전환)
const TOUCH_MAX = 1024;                                                 // 이 폭까지 모바일·터치로 에뮬레이션
const MOCK = args["mock-dir"] || null;
const GEOM = Boolean(args.geom);                                        // --geom: 보이는 요소(PDF 그림 칸 밖)의 위치·크기를 모두 적는다(전후 비교용)
const CHROME = process.env.CHROME_BIN || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const P = "/paper/toy2026paper";

// ── 수정 1회차 상태의 긴 값(화면 글자로만 쓰고 요청하지 않는다. example.org는 예약 도메인) ──
const LONG_CK = "verylongcitekey2026" + "withoutanyseparatorsorbreaks".repeat(3);
const LONG_TOKEN = "Supercalifragilisticexpialidocious".repeat(4);
const LONG_URL = "https://www.example.org/records/2026/11/28/" + "a1b2c3d4e5f6".repeat(8) + "/fulltext.pdf?download=1&token=" + "x".repeat(40);
const LONG_DOI = "10.1145/" + "3658644.3690291".repeat(5);
const LONG_KO = "대규모 언어 모델 기반 도구 호출 에이전트의 간접 프롬프트 주입 공격에 대한 체계적 위협 모델링과 방어 기법의 실증적 평가 및 금융권 적용 가능성 연구";
const LONG_EN = `A Very Long Toy Title Revisited: Counting Every Button Press of Imaginary Learners Across Many Pretend Weeks ${LONG_TOKEN}`;
const LONG_FILE = `${LONG_KO.slice(0, 30).replace(/ /g, "_")}_${"ExtremelyLongFileNameWithoutSpaces".repeat(2)}_final_v12.pdf`;
const LONG_REASON = `paper_run이 오류로 끝났습니다: ${LONG_TOKEN} — /Users/someone/paper-study/library/records/runs/20261128-031500-${LONG_CK}-explain/state.json 을 보세요 (${LONG_URL})`;
const ago = (s) => new Date(Date.now() - s * 1000).toISOString().slice(0, 19);
const real = async (path) => (await fetch(BASE + path, { headers: { Accept: "application/json" } })).json();   // 시험 인스턴스 GET만
const JOBS = () => ({ runner: true, hold: { reason: `남은 프로세스가 있어 다음 작업을 보류합니다: ${LONG_TOKEN}`, since: ago(30) }, jobs: [
  { id: "mock-q", status: "queued", kind: "upload", op: "explain", citekey: LONG_CK, target: `/x/data/uploads/${LONG_FILE}`, created: ago(20) },
  { id: "mock-r", status: "running", kind: "citekey", op: "explain", citekey: "toy2026paper", target: "toy2026paper", stage: "explain", attempt: 2,
    started: ago(95), created: ago(100), run_id: `20261128-031500-${LONG_CK}-explain` },
  { id: "mock-t", status: "running", kind: "citekey", op: "translate", citekey: "toy2026paper", target: "toy2026paper", stage: "chunk-3", attempt: 2,
    started: ago(400), created: ago(410), run_id: `20261128-030000-toy2026paper-translate-${LONG_TOKEN}`, cancel_requested: true,
    chunks: { chunks_done: 2, chunks_total: 7, calls: 3, in_flight: 1, cost_usd: 0.6123, cost_unknown: 1 } },
  { id: "mock-f", status: "failed", kind: "citekey", op: "explain", citekey: LONG_CK, target: LONG_CK, started: ago(900), ended: ago(700), created: ago(910), message: LONG_REASON },
  { id: "mock-p", status: "passed", kind: "citekey", op: "explain", citekey: "demo2026math", target: "demo2026math", started: ago(2000), ended: ago(1900),
    created: ago(2010), note_run_id: "20261125-000000-demo2026math-explain", message: "통과(시도 2회)", export: { path: `/Users/someone/Documents/Vault/논문/${LONG_CK}-explain.md` },
    model_warnings: [`모델 설정 파일(models.json)을 쓰지 않고 기본값을 씀: JSON으로 읽을 수 없음 ${LONG_TOKEN}`, "explain.model: 목록 밖 값이라 기본값을 씀"] },
] });
// 논문별 작업 카드(2026-11-30): 여러 논문 25건(이전 실행·최신 실패 + 앞선 통과·이어 하기·목록에 없는 citekey·악성 글자·run_id 없음)
const MANY_JOBS = () => ({ runner: true, hold: null, jobs: [
  { id: "m-r", status: "running", kind: "citekey", op: "resume", citekey: "demo2026math", target: "x", stage: "chunk-3", attempt: 2, started: ago(400), created: ago(410), run_id: `20261128-030000-${LONG_CK}-translate` },
  { id: "m-x", status: "failed", kind: "upload", op: "explain", citekey: '"><img src=x onerror=window.__xss=1>', target: "<b>x</b>", created: ago(500), ended: ago(490), message: `<img src=x onerror=window.__xss=1> ${LONG_REASON}`, run_id: null },
  ...Array.from({ length: 23 }, (_, i) => ({ id: `m-${i}`, status: ["failed", "passed", "interrupted", "cancelled"][i % 4], kind: "citekey", op: i % 3 ? "explain" : "translate",
    citekey: ["toy2026paper", "toy2026other", LONG_CK][i % 3 ? 0 : 1 + (i % 2)], target: "x", started: ago(3600 * (i + 1)), ended: ago(3600 * (i + 1) - 90), created: ago(3600 * (i + 1) + 5),
    run_id: `20261128-0000${10 + i}-${LONG_CK}`, note_run_id: i % 4 === 1 ? `20261128-0000${10 + i}-${LONG_CK}` : null, message: i % 2 ? LONG_REASON : "통과(시도 2회)",
    export: i % 4 === 1 ? { path: `/x/분석 자료/${LONG_CK}-explain.md` } : null })),
] });
// 작업 기록 파일 알림(2026-12-01): 보관 파일 4개(긴 이름 포함)와 실행 중·실패 작업, 기록 문제로 실행기 없음(긴 사유)
const KEPT_JOBS = () => ({ ...JOBS(), hold: null, record: { problem: null, blocked: false, broken: [12, 11, 10, 9].map((h) => ({ name: `jobs.json.broken-20261201-${String(h).padStart(2, "0")}0000${h === 12 ? "-" + "9".repeat(90) : ""}`, at: `2026-12-01T${String(h).padStart(2, "0")}:00:00` })) } });
const BLOCKED_JOBS = () => ({ ...MANY_JOBS(), runner: false, record: { broken: [], blocked: true, problem: `jobs.json을 남기거나 저장할 수 없음(Permission denied) · 쓸 수 없는 항목 2건 ${LONG_TOKEN}` } });
// 허용 길이의 긴 citekey(2026-11-30 M7 수정 1회차): 84자·100자 영문, 한글 위주 80자(UTF-8 200바이트), 표 열 너비를 정하는 24자 대문자. 실행 중 단계·긴 실패 코드·긴 run-id와 함께
const CK84 = "verylongcitekey2026" + "withoutanyseparators".repeat(4).slice(0, 65), CK100 = "X".repeat(96) + "2026", CKKO = "김가나다라마바사아자차카타파하".repeat(4) + "abcdefgh2026ijklmnop", CK24 = "W".repeat(20) + "2026";
const WIDE_KEYS = [CK84, CK100, CKKO, CK24];
const widePapers = async (u) => { const d = await real(u), b = d.papers.find((x) => x.pdf && x.explain?.count) || d.papers[0];
  const sum = (ck, status, over = {}) => ({ count: 123, passed_run: null, passed_created: null, run_ids: [`20261130-000000-${ck}-explain`],
    latest: { run_id: `20261130-000000-${ck}-explain`, status, check: status === "passed" ? "passed" : null, created: ago(90), current: "explain", failure_code: status === "failed" ? "format_unrecognized" : null, ...over } });
  d.papers.unshift(...WIDE_KEYS.map((ck, i) => ({ ...longPaper(b, ck, [ck, LONG_EN, `${LONG_KO.replace(/ /g, "")} ${LONG_URL}`, ck][i]), pdf: i % 2 === 0, upload: i % 2 === 1,
    explain: sum(ck, ["running", "failed", "running", "running"][i]), translate: sum(ck, ["running", "interrupted", "running", "failed"][i]), verified: { source: "legacy", checked: "2026-11-18" } })));
  return d; };
const WIDE_JOBS = () => ({ runner: true, hold: null, jobs: WIDE_KEYS.flatMap((ck, i) => [
  { id: `w-${i}-t`, status: i === 3 ? "queued" : "running", kind: "upload", op: "resume", citekey: ck, target: ck, stage: "chunk-12", attempt: 2, started: i === 3 ? null : ago(400), created: ago(410), run_id: `20261130-000000-${ck}-translate` },
  { id: `w-${i}-e`, status: "running", kind: "citekey", op: "explain", citekey: ck, target: ck, stage: "explain", attempt: 2, started: ago(90), created: ago(95), run_id: `20261130-000000-${ck}-explain` },
  { id: `w-${i}-p`, status: "passed", kind: "citekey", op: "explain", citekey: ck, target: ck, started: ago(900), ended: ago(800), created: ago(910), run_id: `20261129-000000-${ck}-explain`, note_run_id: `20261129-000000-${ck}-explain`,
    message: LONG_REASON, export: { path: `/x/분석 자료/${ck}-explain.md` } }]) });
const WIDE_OK = `const bad=["#jobs", ".table-wrap", ".list-main"].map((q)=>[q, document.querySelector(q)]).filter(([q,e])=>e.getClientRects().length && e.scrollWidth>e.clientWidth).map(([q,e])=>q+" +"+(e.scrollWidth-e.clientWidth));
      if(bad.length) return "가로 초과 "+bad.join(", "); const seen=(e)=>{ for(let p=e;p&&p!==document.body;p=p.parentElement){ const c=getComputedStyle(p); if(p.closest(".table-wrap") && (c.overflowX==="hidden" || c.textOverflow==="ellipsis")) return false; } return true; };
      const rows=[...document.querySelectorAll("#rows tr")].slice(0,4); if(rows.some((r)=>![...r.querySelectorAll(".p-title, .p-sub code, .badge")].every(seen))) return "글이 잘림"; if(rows.some((r)=>[...r.querySelectorAll("td")].some((t)=>t.scrollWidth>t.clientWidth+1))) return "칸 밖으로 나간 글";`;
const OLD_PAPERS = async (u) => { const d = await real(u); for (const p of d.papers) { delete p.translate; delete p.explain.run_ids; } return d; };
const longPaper = (base, ck, title) => ({ ...base, citekey: ck, title, authors: `${LONG_TOKEN}, 김가나다라마바사, ${"Firstname Lastname, ".repeat(6)}외 12명`,
  venue: `Proceedings of the ${LONG_TOKEN} International Conference on Security and Privacy of Machine Learning Systems`, demo: false });
// 읽은 논문 비교(2026-12-01): 읽음 표시·제안, 실제 검증 노트(시험 인스턴스 GET)에 시험용 가짜 글과 긴 값을 더한 비교표, 빈틈·아이디어 기록. 서버에 쓰지 않는다
const READ_CKS = ["toy2026reading", "toy2026paper", "demo2026math"];
const readMarks = async (cks) => ({ marks: Object.fromEntries((cks || (await real("/api/papers")).papers.filter((p) => p.verified).map((p) => p.citekey)).concat(LONG_CK).map((ck, i) => [ck, { read: true, at: `2026-11-${String(30 - (i % 28)).padStart(2, "0")}T10:00:00` }])),
  suggest: ["toy2026other", "toy2026third"], problem: null, max_papers: 20, vault: { state: "off", reason: null } });
const fakeTexts = (p, i) => { const ts = [["memo", "나의 메모", `시험용 가짜 글 ${i}: ${LONG_KO} ${LONG_URL}`], ["explain", "튜터 내 설명", `${LONG_TOKEN} 설명`], ["summary", "주간 나의 정리", "- 내 연구에 가져올 것: 조건을 하나씩 바꾸는 설계\n- 동의하지 않는 점: 표본이 작다"]];
  p.texts = ts.map(([kind, label, text], k) => ({ id: `M${k + 1}`, kind, label: `${label} · ${LONG_FILE}`, text }));
  p.groups = ts.map(([kind, label, text], k) => ({ kind, label, ids: [`M${k + 1}`], chars: text.length, sha: `${i}${k}`.padEnd(32, "0") }));
  p.sources = [{ kind: "memo", label: "나의 메모", file: LONG_FILE, status: "ok", chars: 10 }, { kind: "question", label: "주간 질문", file: LONG_FILE, status: "template" }, { kind: "note", label: "튜터 한 장 노트", file: null, status: "unreadable", reason: LONG_REASON }]; return p; };
const compareMock = (long) => async (u) => { const d = await real(u); d.papers.forEach((p, i) => { fakeTexts(p, i); if (!long) return;
  Object.assign(p, { title: `${LONG_EN} / ${LONG_KO}`, venue: `${LONG_KO} ${LONG_TOKEN}` }); if (p.note.status !== "ok") return; p.note.fields.problem = [{ text: `${LONG_TOKEN} ${LONG_URL} ${LONG_DOI}`, page: 3, id: null, refs: p.note.rows.slice(0, 30).map((r) => ({ id: r.id, page: r.page })) }]; });
  if (long) d.papers.push(fakeTexts({ ...d.papers[0], label: `P${d.papers.length + 1}`, citekey: LONG_CK, pdf: false, note: { status: "unusable", reason: LONG_REASON } }, 9)); return d; };
const REC_PAPERS = READ_CKS.map((ck, i) => ({ label: `P${i + 1}`, citekey: ck, title: i ? `${LONG_EN} ${LONG_KO}` : "A short toy title", note: { hash: i === 2 ? "none" : "ok", sha256: "0".repeat(64) }, note_reason: null }));
const gapText = (n) => `## 빈틈 ${n}. ${n === 2 ? LONG_TOKEN : "실환경 간접 주입의 성공률을 잰 논문이 없다"}\n- 근거: 합성 애플리케이션과 로컬 HTML에서만 시험했다 [사실-P1-C35-p.11][사실-P2-C13-p.2].\n- 근거: ${LONG_KO} [해석-P1-L9].\n- 근거: 사용자는 「시험용 가짜 글 ${LONG_TOKEN}」라고 적었다 [내글-P3-M1].\n- 빈틈: ${LONG_URL} 실환경 조건이 비어 있다 [해석].\n- 연구 질문: 도구 권한을 바꿔 가며 성공률을 잴 수 있는가 [제안].\n- 중요성: 방어자가 우선순위를 정하지 못한다 [해석].`;
const readRec = (kind) => ({ id: "20261201-000000-abcdef", kind, status: "generated", created: ago(300), model: "opus", models: ["claude-opus-5-5"], cost_usd: 0.4321, wall_seconds: 61, use_rq: true, message: "만듦 · 번호·쪽·숫자·형식 점검 불통과(표시 확인) · 뜻은 확인하지 않음(직접 확인) · $0.4321", papers: REC_PAPERS,
  texts: [{ of: "P3", id: "M1", kind: "memo", label: "나의 메모", text: `시험용 가짜 글 ${LONG_TOKEN}` }], context: { prompt_chars: 25111, warnings: [] }, warnings: [],
  gaps: kind === "gaps" ? [] : [{ id: "G1", source: "ai", title: "실환경 성공률", text: gapText(1), refs: ["P1-C35", "P3-M1"], from: ["20261201-000000-abcdee", 1] }, { id: "G2", source: "mine", title: `${LONG_KO} ${LONG_TOKEN}`, text: LONG_KO, refs: [], from: null }],
  text: kind === "gaps" ? "# 빈틈 후보" : `# 연구 아이디어: ${LONG_KO}\n\n## 아이디어 1. ${LONG_KO}\n\n### 문제 정의\n- ${LONG_KO} ${LONG_TOKEN} [제안].\n\n### 동기와 근거\n- 출발한 빈틈이다 [빈틈-G1].\n- 로컬 HTML에서만 시험했다 [사실-P1-C35-p.11][사실-P2-C13-p.2].\n- 사용자는 「시험용 가짜 글 ${LONG_TOKEN}」라고 적었다 [내글-P3-M1].\n- ${LONG_URL} ${LONG_DOI} [해석].\n\n### 탑티어 기준 자가 평가(일반 기준)\n- 새로움: 3/5 — ${LONG_KO} [해석].`,
  check: { pass: false, errors: [`3행: ${LONG_TOKEN}`], warnings: [LONG_KO], stats: { cited_items: { "P1-C35": { text: "합성 앱(조건: C16, C17)", pages: [11], fact: true, result: `${LONG_KO} ${LONG_TOKEN} | p.11` }, "P1-C16": { text: `${LONG_KO} ${LONG_URL}`, pages: [3, 4], fact: true, result: "" }, "P1-L9": { text: "AI 한계", pages: [], fact: false } },
    gaps: kind === "gaps" ? [1, 2, 3].map((n) => ({ n, title: "실환경 성공률", text: gapText(n), refs: ["P1-C35", "P1-L9", "P3-M1"], bad_refs: n === 3 ? 1 : 0 })) : [], ideas: kind === "gaps" ? [] : [{ n: 1, title: LONG_KO, refs: ["G1", "P1-C35", "P3-M1"], scores: { "새로움": 3 } }] } } });
const readIdeas = (kind) => [[/^\/api\/ideas\/[^/]+$/, async () => readRec(kind)], [/^\/api\/ideas$/, async () => ({ records: [{ ...readRec(kind), check_pass: false, ideas: ["실환경 성공률", LONG_TOKEN] }], usage: { calls: 3, cost_usd: 1.2345, cost_unknown: 1 }, current: null, hold: null, runner: true,
  limits: { model: "opus", timeout_seconds: 900, daily_calls: 10, daily_cost_usd: 5 } })]];
const readMocks = (kind = "gaps", long = false) => [[/^\/api\/reading$/, () => readMarks()], [/^\/api\/reading\/compare$/, compareMock(long)], ...readIdeas(kind)];
const READ_PATH = `/reading?${READ_CKS.map((ck) => `ck=${ck}`).join("&")}`, READ_READY = `document.querySelectorAll("#table .rd-cell").length >= 30 && document.querySelector("#saved .id-saved-a")`;
const ANSWER = [
  `이 문단은 아주 긴 답의 첫 문단으로, 논문이 가정한 공격자와 보호 대상을 길게 설명하며 원문 쪽 칩을 여러 개 붙인다 [사실-p.1]. 같은 문장이 이어진다 [사실-p.2] [사실-p.3] [사실-p.4] [사실-p.5].`,
  `- 긴 주소: ${LONG_URL} [배경]`, `- DOI ${LONG_DOI} 와 공백 없는 토큰 ${LONG_TOKEN} [해석]`, `- 파일 이름 ${LONG_FILE} [해석]`,
  ...Array.from({ length: 4 }, (_, i) => `${i + 2}번째 긴 문단: ${"프롬프트 주입 공격의 목표 가로채기와 프롬프트 유출을 실험으로 비교한다. ".repeat(6)}[사실-p.${i + 6}] [해석]`),
].join("\n");
async function withLongTurn(path) {                                    // 실제 대화에 긴 질문·답 턴 하나를 덧붙인다
  const conv = await real(path);
  const t = conv.turns?.[conv.turns.length - 1];
  if (t) conv.turns.push({ ...t, n: t.n + 1, question: `${LONG_KO} ${LONG_URL} ${LONG_TOKEN}`, answer: ANSWER, check: { pass: true, errors: [], warnings: [`경고 ${LONG_TOKEN}`] } });
  return conv;
}
async function withLongRelated() {                                     // 연관 논문 저장본(--mock-dir)의 첫 두 항목을 긴 값으로
  const d = JSON.parse(readFileSync(join(MOCK, "lookup-toy2026paper.json"), "utf8"));
  const items = d.lists.references.items || d.lists.references;
  for (const it of items.slice(0, 2)) Object.assign(it, { title: LONG_EN, venue: `IEEE Transactions on ${LONG_TOKEN} and Information Forensics`, doi: LONG_DOI,
    doi_url: `https://doi.org/${LONG_DOI}`, oa_url: LONG_URL, authors: [LONG_TOKEN, ...Array.from({ length: 8 }, (_, i) => `Author Number${i} Lastname`)], authors_total: 30,
    tier: { badge: "Q1 저널", name: `IEEE Transactions on Dependable and Secure Computing ${LONG_TOKEN}`, by: "name" },
    library: { citekey: LONG_CK, pdf: true, explained: true }, rq_score: 3.5, rq_terms: [LONG_TOKEN] });
  return d;
}
const SUGGEST = { sha256: "0".repeat(64), suggested: LONG_CK, base: LONG_CK.slice(0, 40), same_as_papers: LONG_CK,
  parts: { author: { value: LONG_TOKEN, source: "page1:after-title" }, year: { value: "2026", source: "metadata" }, title: { value: LONG_EN, source: "page1:largest-font" },
    keyword: LONG_TOKEN, warnings: [`제목이 너무 깁니다: ${LONG_KO} ${LONG_URL}`], rule: `첫 저자 성 + 연도 + 제목 핵심어(${LONG_TOKEN})` },
  check: { ok: false, errors: [`citekey가 너무 깁니다(최대 64자): ${LONG_CK}`], warnings: [`같은 파일이 있습니다: ${LONG_FILE}`] } };

// ── 튜터 탭(2026-11-29): 서버 public()과 같은 모양의 긴 값(GET만 모의 응답, 모델 호출·쓰기 없음) ──
const TU_EV = [{ page: 3, quote: `Prompt injection ${LONG_TOKEN} ${LONG_URL}`, ok: true, verdict: "exact" }, { page: 5, quote: LONG_EN, ok: false, verdict: "missing" }];
const TU_TRY = (status) => ({ at: ago(90), text: `${LONG_KO}라고 설명한다. 둘째 문장에는 ${LONG_TOKEN} 같은 낱말과 ${LONG_URL} 이 들어 있다.`, status, reused: status === "passed",
  wrong: status === "retry" ? [{ page: 3, yours: LONG_TOKEN, place: { kind: "figure", label: "Figure 2" } }, { page: 4, yours: null, place: null }] : [],
  missing: status === "retry" ? [{ page: 5, place: { kind: "section", label: "Evaluation Setup" } }] : [],
  reason: status === "hidden" ? `응답에 논문 원문이 40자 이상 연속으로 들어 있다(정답 흘림) ${LONG_TOKEN}` : null });
function tutor(stage, over = {}) {
  const order = ["map", "explain", "questions", "note"], at = order.indexOf(stage);
  const concepts = Array.from({ length: 7 }, (_, k) => ({ id: `c${k + 1}`, name: k ? `${LONG_KO.slice(0, 20 + k * 4)} ${k}` : LONG_TOKEN.slice(0, 58), term: k ? `term ${k} in the paper` : LONG_TOKEN.slice(0, 78), term_found: k !== 2,
    first: k + 1, last: k + 3, status: at > 1 ? (k === 6 ? "skipped" : "passed") : ["passed", "todo", "reopen", "skipped", "todo", "todo", "todo"][k], reopen_by: 3,
    attempts: k === 2 || k === 0 ? [TU_TRY("retry"), TU_TRY("hidden"), ...(k ? [] : [TU_TRY("passed")])] : [] }));
  const q = (n, passed) => ({ n, stars: 1 + (n >> 1), lens: ["threat_model", "assumption", "evaluation", "generalization", "concept"][n % 5], question: `${LONG_KO}에서 ${LONG_TOKEN}은(는) 무엇을 가정하는가?`, concept: "c1", passed,
    answers: [{ at: ago(60), text: `${LONG_KO} ${LONG_URL}`, score: passed ? 8 : 4, evidence: TU_EV, reused: false }], key: passed ? { answer: `${LONG_KO} ${LONG_TOKEN}`, rubric: [LONG_KO, LONG_URL] } : null });
  const note = { concepts: concepts.slice(0, 3).map((c) => ({ ...c, text: TU_TRY("passed").text, evidence: TU_EV })), answers: [{ ...q(2, true), text: LONG_KO, score: 8, evidence: TU_EV }], open: [`남은 개념: ${LONG_TOKEN}`, "Q4: 4/10(다시 답할 질문)"] };
  return { runner: true, current: null, hold: null, archived: 2, goals: { understand: "이해", present: "발표", apply: "연구 적용" },
    usage: { day: "2026-11-29", calls: 42, cost_usd: 2.9876, cost_unknown: 3, paper_calls: 90, paper_cost_usd: 9.8765, paper_cost_unknown: 1, codex_calls: 2, codex_today: 0, verify_today: 0, unreadable: 1 },
    limits: { daily_cost_usd: 3, paper_cost_usd: 10, daily_calls: 80, text_chars: 1200, pass_score: 6, engine: "claude", model: "opus", effort: null, verify_engine: "codex", verify_model: "gpt-6.1-sol", verify_max: 3, verify_budget_usd: 1, pair_problem: null },
    session: { id: "20261129-000000-abcdef", citekey: "toy2026paper", created: ago(9000), updated: ago(10), goal: "present", stage, active: stage !== "note", pending: null, last: null,
      stages: order.map((id, k) => ({ id, label: ["지도", "설명", "질문", "한 장 노트"][k], state: k < at ? "done" : k === at ? "current" : "todo", open: true })),
      map: { security: true, pages: 40, pages_included: 31, reused: false, target: { step: 4, why: `${LONG_KO} ${LONG_TOKEN}` }, targets: { understand: { step: 3, why: "이유" }, present: { step: 4, why: "이유" }, apply: { step: 5, why: "이유" } },
        ladder: [1, 2, 3, 4, 5].map((k) => ({ step: k, title: ["용어", "흐름", "이유", "직접 판단", "남의 결과 비판"][k - 1], focus: k > 3 ? "평가 설계·기준선·일반화 비판" : null, can_do: `${LONG_KO} ${k === 5 ? LONG_TOKEN : ""}` })) },
      concepts, question: at === 2 ? { ...q(5, false), retry: true } : null, asked: at >= 2 ? [q(1, true), q(2, true), q(3, false)] : [], questions_ready: at >= 2, question_total: 10, note,
      verifications: at >= 2 ? [{ at: ago(30), engine: "codex", model: "gpt-6.1-sol", tokens: { tokens_used: "16,853" }, items: [{ n: 1, score: 5, claude: 9, evidence: TU_EV }] }] : [], ...over } };
}
let pollN = 0;
const tutorMock = (make) => [[/^\/api\/tutor\/toy2026paper$/, async () => make()]];
const TP = `${P}?tab=tutor`;

// 상태: 경로, 준비 조건(JS 식), 준비 뒤 동작(JS, 비동기 가능), narrowOnly(좁은 화면에서만 의미), phoneOnly(휴대폰 폭만),
//   vh(화면 높이 바꿈), mocks([경로 정규식, async (경로) => 응답 객체]), node(async (sid) => CDP 동작, 준비 뒤·setup 앞)
const wait = `const sleep=(ms)=>new Promise(r=>setTimeout(r,ms)); const until=async(f,ms=8000)=>{const t=Date.now(); while(Date.now()-t<ms){ if(f()) return true; await sleep(150);} return false;};`;
const click = (sel) => `(async()=>{${wait} const b=document.querySelector(${JSON.stringify(sel)}); if(!b) return "n/a: ${sel.replace(/"/g, "")}"; b.click(); await sleep(500); return "ok";})()`;
const lanMock = (ts = false) => [[/^\/api\/health$/, async (u) => ({ ...(await real(u)), lan: true, via_lan: true, lan_url: "http://192.168.0.10:8765", via_tailscale: ts, tailscale_url: ts ? "http://100.64.0.10:8765" : null })]];
// LAN 표시(H6): 배지 글(또는 휴대폰 막대의 짧은 배지)이 화면에 보이고, 로그아웃이 바로 보이거나 ⋯를 열면 보인다
const LAN = `(async()=>{${wait} if(!(await until(()=>document.querySelector(".lan-badge")))) return "LAN 표시 없음"; await sleep(200);
      const seen=(e)=>{ if(!e) return false; const r=e.getBoundingClientRect(); return r.width>0 && r.height>0 && r.right<=innerWidth+1 && getComputedStyle(e).visibility!=="hidden"; };
      const short=document.querySelector(".more-badge"), full=document.querySelector(".lan-badge"); if(!seen(short) && !seen(full)) return "배지가 보이지 않음";
      if(seen(short) && !/HTTP|Tailscale/.test(short.textContent)) return "짧은 배지 글: "+short.textContent;
      const out=[...document.querySelectorAll(".topbar .btn")].find((b)=>b.textContent==="로그아웃"); if(!out) return "로그아웃 없음";
      if(!seen(out)){ const m=document.getElementById("moreBtn"); if(!m) return "로그아웃에 닿을 수 없음"; m.click(); await sleep(200);
        const ok=seen(out) && seen(full); m.click(); await sleep(200); if(!ok) return "⋯ 안에 로그아웃·LAN 표시가 없음"; }
      return "ok";})()`;
// ⋯ 펼침(H2): need의 모든 것이 닫힌 막대나 펼친 상자에서 보이고, Esc·바깥 누르기로 닫히며, 닫으면 요소가 제자리(부모·순서)로 돌아온다.
// 마지막에 다시 열어 둔 상태로 잰다. 앱이 hidden으로 둔 것(run이 하나뿐 등)은 need에서 뺀다
const MORE = (need, opener = "#moreBtn") => `(async()=>{${wait} const btn=document.getElementById("moreBtn"), box=document.getElementById("moreBox"); if(!btn) return "n/a: ⋯ 없음(전 화면)";
      const seen=(e)=>{ const r=e.getBoundingClientRect(); if(!r.width||!r.height) return false; for(let p=e;p;p=p.parentElement){ const c=getComputedStyle(p); if(c.visibility==="hidden"||c.display==="none") return false; } return r.left>=-1 && r.right<=innerWidth+1; };
      const need=${JSON.stringify(need)}.map((q)=>[q,document.querySelector(q)]).filter(([q,e])=>!(e && e.closest("[hidden]:not(#moreBox)")));
      const gone=need.filter(([q,e])=>!e).map(([q])=>q); if(gone.length) return "없음: "+gone;
      const place=()=>[...document.querySelectorAll("[data-more]")].map((e)=>(e.parentElement.id||e.parentElement.className)+":"+[...e.parentElement.children].indexOf(e)+":"+(e.id||e.className)).join("|");
      const p0=place(), closed=new Set(need.filter(([q,e])=>seen(e)).map(([q])=>q)); if(!seen(btn)) return "⋯가 보이지 않음";
      if(btn.getAttribute("aria-expanded")!=="false" || !box.hidden) return "처음부터 열려 있음";
      const o=document.querySelector(${JSON.stringify(opener)}); o.focus(); o.click(); await sleep(250);
      if(btn.getAttribute("aria-expanded")!=="true" || box.hidden || btn.getAttribute("aria-controls")!=="moreBox") return "열림 표시가 틀림";
      box.scrollTop=0; const miss=need.filter(([q,e])=>!closed.has(q) && !seen(e)).map(([q])=>q); if(miss.length) return "펼쳐도 안 보임: "+miss;
      if(o!==btn && !box.contains(document.activeElement)) return "상자로 초점이 가지 않음";
      box.querySelector("button,select,input,label")?.focus?.(); document.activeElement.dispatchEvent(new KeyboardEvent("keydown",{key:"Escape",bubbles:true})); await sleep(150);
      if(!box.hidden || btn.getAttribute("aria-expanded")!=="false") return "Esc로 닫히지 않음"; if(document.activeElement!==o) return "닫은 뒤 초점이 "+document.activeElement.id;
      if(place()!==p0) return "제자리로 돌아오지 않음: "+p0+" → "+place();
      o.click(); await sleep(150); const m=document.querySelector("main, .split"); m.dispatchEvent(new PointerEvent("pointerdown",{bubbles:true})); await sleep(150);
      if(!box.hidden || place()!==p0) return "바깥을 눌러도 닫히지 않음"; o.click(); await sleep(150); if(o===btn){ o.click(); await sleep(150); if(!box.hidden) return "⋯로 닫히지 않음"; o.click(); await sleep(150); }
      return box.hidden ? "다시 열리지 않음" : "ok";})()`;
const SET_READY = `document.querySelector("#form .set-card") && !document.getElementById("loading") && !document.querySelector("#assistants li.empty")?.textContent.includes("불러오는 중")`;
const GEN_OPEN = `const g=document.getElementById("genMore"); if(g && g.getBoundingClientRect().width && g.getAttribute("aria-expanded")==="false"){ g.click(); await sleep(200); }`;
const BAR = ["#fontSize", "#exportBtn", "#runSelect"];
const NEED = { explain: [...BAR, "#tocSelect", "#sentToggle"], translate: [...BAR, "#trMode", "#trRun", "#trGen"], assistant: [...BAR, "#asWho", "#asRq", "#asConv", "#asNew", "#asDel", "#asInfo"],
  mindmap: [...BAR, "#mmZoomOut", "#mmFit", "#mmZoomIn", "#mmExpand", "#mmCollapse", "#mmRelated", "#mmExportRelated", "#mmExport", "#mmStatus"], related: [...BAR, "#rpView", "#rpTierOnly", "#rpSort", "#rpStatus"],
  tutor: [...BAR, "#tuStages", "#tuRestart", "#tuLine"] };
const TABS_OK = `const t=[...document.querySelectorAll(".pane-tabs [role=tab]")].map((e)=>e.getBoundingClientRect()); if(new Set(t.map((r)=>Math.round(r.top))).size!==1 || t.some((r)=>r.left<0||r.right>innerWidth+0.5)) return "탭이 한 줄이 아님";
      const h=document.getElementById("title").getBoundingClientRect(); if(h.height>30 || h.width<60) return "제목 칸 "+Math.round(h.width)+"×"+Math.round(h.height);`;
const STATES = [
  { id: "list", path: "/", ready: `document.getElementById("counts")?.textContent` },
  { id: "explain", path: P, ready: `document.querySelector("#note h1")` },
  { id: "explain-pdf", path: P, ready: `document.querySelector("#note h1") && document.querySelector("#viewer .page canvas")`,
    setup: click("#viewSwitch [data-view=pdf]"), narrowOnly: true },
  // LAN 모드에서 연 화면의 위 막대(lanbar.js가 붙이는 배지·로그아웃과 같은 요소를 붙여 잰다. 시험 인스턴스는 LAN 모드가 아니다)
  { id: "explain-lan", path: P, ready: `document.querySelector("#note h1")`, mocks: lanMock(), setup: LAN },
  { id: "explain-tailscale", path: P, ready: `document.querySelector("#note h1")`, mocks: lanMock(true), setup: LAN },
  { id: "list-lan", path: "/", ready: `document.getElementById("counts")?.textContent`, mocks: lanMock(), setup: LAN },
  { id: "list-tailscale", path: "/", ready: `document.getElementById("counts")?.textContent`, mocks: lanMock(true), setup: LAN },
  { id: "ideas-lan", path: "/ideas", ready: `document.querySelector("#saved .id-saved-a .btn")`, mocks: lanMock(), setup: LAN },
  { id: "ideas-tailscale", path: "/ideas", ready: `document.querySelector("#saved .id-saved-a .btn")`, mocks: lanMock(true), setup: LAN },
  { id: "explain-fs-large", path: P, ready: `document.querySelector("#note h1")`, setup: click("#fontSize [data-fs=l]"),
    after: click("#fontSize [data-fs=m]") },
  { id: "explain-math", path: "/paper/demo2026math", ready: `document.querySelector("#note .katex")` },
  { id: "explain-demo", path: "/paper/demo2026math", ready: `document.querySelector("#note h1")` },
  { id: "translate-pair", path: `${P}?tab=translate`, ready: `document.querySelector("#trDoc .tr-row")`, setup: click('#trMode [data-mode="pair"]') },
  { id: "translate-ko", path: `${P}?tab=translate`, ready: `document.querySelector("#trDoc .tr-row")`, setup: click('#trMode [data-mode="ko"]'),
    after: click('#trMode [data-mode="pair"]') },
  { id: "assistant", path: `${P}?tab=assistant`, ready: `document.querySelector("#asLog .as-turn")` },
  { id: "mindmap", path: `${P}?tab=mindmap`, ready: `document.querySelector("#mmSvg .mm-node")` },
  // 연관 논문 탭은 마지막 보기를 브라우저에 기억한다(pw.rpView) — 앞 상태의 KCI 보기가 남지 않게 참고문헌을 직접 고른다
  { id: "related", path: `${P}?tab=related`, ready: `document.querySelector("#rpList li")`,
    setup: `(async()=>{${wait} document.querySelector('#rpView [data-view="references"]').click(); return (await until(()=>document.querySelectorAll("#rpList .rp-item").length>0)) ? "ok" : "카드 없음";})()` },
  { id: "related-explore", path: `${P}?tab=related`, ready: `document.querySelector("#rpList li")`, setup: click('#rpView [data-view="explore"]') },
  { id: "related-explore-results", path: `${P}?tab=related`, ready: `document.querySelector("#rpList li")`,
    setup: `(async()=>{${wait} document.querySelector('#rpView [data-view="explore"]').click(); await sleep(300); document.getElementById("rpExGo").click();
      return (await until(()=>document.querySelectorAll("#rpList .rp-item").length>0)) ? "ok" : "결과 없음";})()` },
  { id: "related-kci", path: `${P}?tab=related`, ready: `document.querySelector("#rpList li")`, setup: click('#rpView [data-view="kci"]') },
  { id: "ideas", path: "/ideas", ready: `document.querySelector("#saved .id-saved-a .btn")` },
  { id: "ideas-result", path: "/ideas", ready: `document.querySelector("#saved .id-saved-a .btn")`,
    setup: `(async()=>{${wait} document.querySelector("#saved .id-saved-a .btn").click(); return (await until(()=>document.querySelector("#resDoc h3, #resDoc p"))) ? "ok" : "결과가 열리지 않음";})()` },
  // 읽은 논문 비교(2026-12-01): 목록의 읽음 표시·제안, 고르기, 비교표(3편·20편·긴 값·큰 글자), 보낼 내용 확인, 빈틈·아이디어 기록, 논문 보기의 읽음 단추
  { id: "list-read", path: "/", ready: `document.querySelector("#rows [data-read]")`, mocks: [[/^\/api\/reading$/, () => readMarks()]],
    setup: `(async()=>{${wait} document.querySelector('#scope [data-scope="read"]').click(); await sleep(200); const n=document.querySelectorAll("#rows tr[data-ck]").length, on=document.querySelectorAll('#rows [data-read][aria-pressed="true"]').length; document.querySelector('#scope [data-scope="work"]').click(); await sleep(200);
      return n>0 && n===on && document.querySelector("#rows .p-suggest") ? "ok" : JSON.stringify({n,on});})()` },
  { id: "list-read-problem", path: "/", ready: `document.getElementById("readNote")?.hidden === false`, mocks: [[/^\/api\/reading$/, async () => ({ ...(await readMarks()), marks: {}, suggest: [], problem: `읽음 기록을 읽을 수 없음 ${LONG_TOKEN}` })]] },
  { id: "paper-read", path: P, ready: `document.querySelector("#note h1") && document.getElementById("readBtn")?.hidden === false`, mocks: [[/^\/api\/reading$/, async () => ({ ...(await readMarks(["toy2026paper"])), suggest: ["toy2026paper"] })]] },
  { id: "reading-pick", path: "/reading", ready: `document.querySelectorAll("#reads label").length >= 20`, mocks: [[/^\/api\/papers$/, async (u) => { const d = await real(u); d.papers.push(longPaper(d.papers[0], LONG_CK, LONG_EN)); return d; }], ...readMocks()],
    setup: `(async()=>{${wait} document.getElementById("pickAll").click(); await sleep(300); const n=document.querySelectorAll("#chosen .id-chip").length; return n===20 ? "ok" : "고른 수 "+n;})()` },
  { id: "reading-compare", path: READ_PATH, ready: READ_READY, mocks: readMocks(), setup: `(async()=>{${wait} document.querySelectorAll("#table details").forEach((d)=>{d.open=true;}); await sleep(200); const t=document.getElementById("table").textContent;
      const cols=new Set([...document.querySelectorAll('.rd-dim[data-dim="problem"] .rd-cell')].map((e)=>Math.round(e.getBoundingClientRect().left))).size; return /노트에 없음/.test(t) && cols===(innerWidth<=600?1:innerWidth<=1000?2:3) ? "ok" : "열 "+cols;})()` },
  { id: "reading-compare-20", path: "/reading", ready: `document.querySelectorAll("#reads label").length >= 20`, mocks: readMocks(),
    setup: `(async()=>{${wait} document.getElementById("pickAll").click(); document.getElementById("goCompare").click(); const ok=await until(()=>document.querySelectorAll("#table .rd-cell").length===200); await sleep(300); return ok ? "ok" : "칸 "+document.querySelectorAll("#table .rd-cell").length;})()` },
  { id: "reading-long", path: READ_PATH, ready: READ_READY, mocks: readMocks("gaps", true), setup: `(async()=>{${wait} document.querySelectorAll("#table details").forEach((d)=>{d.open=true;}); await sleep(200); return "ok";})()` },
  { id: "reading-fs-large", path: READ_PATH, ready: READ_READY, mocks: readMocks(), setup: click("#fontSize [data-fs=l]"), after: click("#fontSize [data-fs=m]") },
  { id: "reading-send", path: READ_PATH, ready: READ_READY, mocks: readMocks("gaps", true),
    setup: `(async()=>{${wait} document.getElementById("makeGaps").click(); const ok=await until(()=>document.querySelector("#sendBody .rd-sendpaper")); document.querySelectorAll("#sendBody details").forEach((d)=>{d.open=true;}); await sleep(200); return ok && /Claude/.test(document.getElementById("sendTitle").textContent) ? "ok" : "확인 칸이 열리지 않음";})()` },
  { id: "reading-gaps", path: "/reading?rec=20261201-000000-abcdef", ready: `document.querySelectorAll("#resDoc .rd-gap").length === 3`, mocks: readMocks("gaps"),
    setup: `(async()=>{${wait} await until(()=>document.querySelector("#table .rd-cell")); document.querySelector(".rd-gappick input").click(); document.querySelectorAll("#resDoc details.rd-ev").forEach((d)=>{d.open=true;}); await sleep(300); return document.getElementById("makeIdeas").disabled ? "아이디어 단추가 막힘" : /조건 C16/.test(document.querySelector("#resDoc details.rd-ev").textContent) ? "ok" : "근거가 펼쳐지지 않음";})()` },
  { id: "reading-ideas", path: "/reading?rec=20261201-000000-abcdef", ready: `document.querySelectorAll("#resDoc .rd-gap").length === 2 && document.querySelector("#resDoc .rd-from")`, mocks: readMocks("reading"),
    setup: `(async()=>{${wait} await until(()=>document.querySelector("#table .rd-cell")); document.getElementById("resTitle").scrollIntoView(); document.querySelectorAll("#resDoc details.rd-ev").forEach((d)=>{d.open=true;}); await sleep(300); return [...document.querySelectorAll("#resDoc details.rd-ev")].every((d)=>d.querySelector("li")) ? "ok" : "근거가 펼쳐지지 않음";})()` },
  { id: "reading-lan", path: READ_PATH, ready: READ_READY, mocks: [...readMocks(), ...lanMock()], setup: LAN },
  { id: "more-reading", barOnly: true, path: READ_PATH, ready: READ_READY, mocks: [...readMocks(), ...lanMock()], setup: MORE(["#fontSize"]) },
  // 튜터 탭(2026-11-29): 시작·지도·설명(통과 전·숨긴 응답·다시 설명)·질문(낮은 점수·Codex)·한 장 노트·해설 덮개·큰 글자·키보드 근사
  { id: "tutor-start", path: TP, ready: `document.querySelector("#tuDoc .tu-goals")`, mocks: tutorMock(() => ({ ...tutor("map"), session: null })) },
  { id: "tutor-map", path: TP, ready: `document.querySelector("#tuDoc .tu-nav")`, mocks: tutorMock(() => tutor("explain")), setup: click("#tuStages li:first-child button") },
  { id: "tutor-explain", path: TP, ready: `document.querySelector("#tuDoc .tu-attempt.st-hidden") && !document.getElementById("tuText").hidden`, mocks: tutorMock(() => tutor("explain")) },
  { id: "tutor-explain-fs-large", path: TP, ready: `document.querySelector("#tuDoc .tu-attempt.st-hidden")`, mocks: tutorMock(() => tutor("explain")), setup: click("#fontSize [data-fs=l]"),
    after: click("#fontSize [data-fs=m]") },
  { id: "tutor-questions", path: TP, ready: `document.querySelector("#tuDoc .tu-codex")`, mocks: tutorMock(() => tutor("questions")),
    setup: `(async()=>{${wait} document.querySelectorAll("#tuDoc details").forEach((d)=>{d.open=true;}); await sleep(200); return "ok";})()` },
  // #102 엔진 선택: Codex 튜터 + Claude 표본 검증(카드 글·점수 이름), 손으로 고친 파일의 같은 엔진(검증 단추 막힘·이유 글)
  { id: "tutor-engines", path: TP, ready: `document.querySelector("#tuDoc .tu-codex")`,
    mocks: tutorMock(() => { const d = tutor("questions"); d.limits = { ...d.limits, engine: "codex", model: "gpt-6.1-sol", effort: "medium", verify_engine: "claude", verify_model: "sonnet" };
      d.session.verifications = [{ ...d.session.verifications[0], engine: "claude", model: "sonnet", tokens: null }]; return d; }),
    setup: `(async()=>{${wait} document.querySelectorAll("#tuDoc details").forEach((d)=>{d.open=true;}); await sleep(200); const x=document.querySelector("#tuDoc .tu-codex"); x.scrollIntoView({block:"start"}); await sleep(100); const t=x.textContent;
      return /Claude 표본 검증/.test(t) && /Codex 9 · Claude 5/.test(t) ? "ok" : "엔진 글이 다름";})()` },
  { id: "tutor-pair", path: TP, ready: `document.querySelector("#tuDoc .tu-codex")`,
    mocks: tutorMock(() => { const d = tutor("questions"); d.limits = { ...d.limits, verify_engine: "claude", verify_model: "sonnet",
      pair_problem: `튜터·튜터 표본 검증이(가) 같은 엔진(claude)이다. 작성자와 검증자는 다른 엔진이어야 한다 ${LONG_TOKEN}` }; return d; }),
    setup: `(async()=>{${wait} const d=document.querySelector("#tuDoc .tu-codex"); d.open=true; d.scrollIntoView({block:"start"}); const c=d.querySelector("input[type=checkbox]"); c.checked=true; c.dispatchEvent(new Event("change")); await sleep(150);
      const b=[...d.querySelectorAll("button")].find((x)=>/표본 검증/.test(x.textContent)); return b && b.disabled && /같은 엔진/.test(d.textContent) ? "ok" : "같은 엔진인데 검증 단추가 열림";})()` },
  { id: "tutor-pending", path: TP, ready: `document.getElementById("tuCancel")?.hidden === false`, mocks: tutorMock(() => tutor("explain", { pending: { op: "explain", at: ago(20), target: "c2", label: "설명 확인" } })) },
  { id: "tutor-note", path: TP, ready: `document.querySelector("#tuDoc .tu-evidence")`, mocks: tutorMock(() => tutor("note")) },
  { id: "tutor-cover", path: P, ready: `document.getElementById("explainCover")?.hidden === false`, mocks: tutorMock(() => tutor("explain")) },
  { id: "tutor-cover-open", path: P, ready: `document.getElementById("explainCover")?.hidden === false`, mocks: tutorMock(() => tutor("explain")),
    setup: `(async()=>{${wait} document.getElementById("explainOpen").click(); await sleep(300); const ok=document.getElementById("explainCover").hidden && document.querySelector("#note h1").getBoundingClientRect().width>0;
      sessionStorage.removeItem("pw.tutorOpen.toy2026paper"); return ok ? "ok" : "해설이 열리지 않음";})()` },
  { id: "tutor-keyboard", path: TP, ready: `!document.getElementById("tuText").hidden`, phoneOnly: true, vh: 420, mocks: tutorMock(() => tutor("explain")),
    setup: `(async()=>{${wait} const q=document.getElementById("tuText"), b=document.getElementById("tuSend"); q.focus(); await sleep(400);
      const vis=(e)=>{ const r=e.getBoundingClientRect(), H=visualViewport ? visualViewport.height : innerHeight; const hit=document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);
        return {top: Math.round(r.top), bottom: Math.round(r.bottom), inside: r.top >= 0 && r.bottom <= H + 0.5, on_top: hit===e || e.contains(hit)}; };
      window.__kb={vh: innerHeight, focus: document.activeElement===q, input: vis(q), send: vis(b)}; return "ok";})()` },
  // 튜터 조회가 6초 걸려도 해설이 먼저 열린다 / 호출 중 조회가 한 번 실패해도 다시 물어 결과를 보인다(차례: 호출 중 → 실패 → 끝남)
  { id: "tutor-slow", path: P, ready: `document.querySelector("#note h1")`, mocks: tutorMock(async () => { await sleep(6000); return tutor("explain"); }),
    setup: `(async()=>performance.now() < 5000 ? "ok" : "해설이 " + Math.round(performance.now()) + "ms 뒤에 열림")()` },
  { id: "tutor-poll-fail", path: TP, ready: `document.getElementById("tuText")?.hidden === false`, mocks: tutorMock(() => {
      const k = pollN++ % 3;
      if (k === 1) throw new Error("끊김");
      return tutor("explain", k ? {} : { pending: { op: "explain", at: ago(5), target: "c2", label: "설명 확인" } }); }) },
  // 휴대폰 막대(2026-11-29): 단계 줄의 비용 단추가 ⋯를 열어 자세한 비용·다시 시작을 보인다 / 내려도 막대·LAN 표시가 그대로
  { id: "tutor-info-open", path: TP, ready: `document.querySelector("#tuDoc .tu-nav")`, barOnly: true, mocks: [...tutorMock(() => tutor("explain")), ...lanMock()], setup: MORE(NEED.tutor, "#tuMore") },
  { id: "tutor-lan", path: TP, ready: `document.querySelector("#tuDoc .tu-nav")`, mocks: [...tutorMock(() => tutor("explain")), ...lanMock()], setup: LAN },
  { id: "tutor-scrolled", path: TP, ready: `document.querySelector("#tuDoc .tu-codex")`, barOnly: true, mocks: [...tutorMock(() => tutor("questions")), ...lanMock(true)],
    setup: `(async()=>{${wait} await until(()=>document.querySelector(".lan-badge")); const sc=document.getElementById("tuScroll"), top=()=>Math.round(sc.getBoundingClientRect().top);
      const h0=top(); sc.scrollTop=300; await sleep(400); const h1=top(), y1=sc.scrollTop;
      return h1<=h0 && y1>200 && document.getElementById("title").getBoundingClientRect().width>0 ? "ok" : JSON.stringify({h0,h1,y1});})()` },
  // 보류·비용 임계값은 ⋯를 열지 않아도 본문 맨 위에 보인다
  { id: "tutor-hold", path: TP, ready: `document.querySelector("#tuDoc .tu-nav")`, barOnly: true, mocks: tutorMock(() => ({ ...tutor("explain"), runner: false, hold: { reason: `남은 프로세스 ${LONG_TOKEN}`, since: ago(30) },
      model_warnings: [`모델 설정 파일(models.json)을 쓰지 않고 기본값을 씀: JSON으로 읽을 수 없음 ${LONG_TOKEN}`] })),
    setup: `(async()=>{const e=document.querySelector("#tuDoc .tu-phone-warn"); const r=e&&e.getBoundingClientRect(); if(![...document.querySelectorAll("#tuDoc .tu-phone-warn")].some((x)=>/모델 설정: /.test(x.textContent))) return "튜터의 모델 설정 경고가 본문에 없음";
      return r && r.height>0 && r.top<innerHeight*0.5 && /보류/.test(e.textContent) ? "ok" : "보류 안내가 본문에 없음";})()` },
  // --live 1: 실제 호출 기록이 있는 튜터 시험 인스턴스(demo2026math)를 모의 응답 없이 연다(스크린샷용)
  ...(args.live ? ["map", "explain", "questions", "note"].map((v, k) => ({ id: `tutor-live-${v}`, path: "/paper/demo2026math?tab=tutor", ready: `document.querySelectorAll("#tuStages li").length === 4`,
    setup: click(`#tuStages li:nth-child(${k + 1}) button`) })) : []),
  ...(args.live ? [{ id: "tutor-live-cover", path: "/paper/demo2026math", ready: `document.getElementById("explainCover")?.hidden === false` }] : []),
  // ── 휴대폰 막대(H1~H6, 2026-11-29): 펼침 열림 상태(탭마다·PDF·아이디어·목록), 긴 제목 + LAN, 번역 실행 중, 마인드맵 내보내기 칸 ──
  ...Object.keys(NEED).filter((t) => t !== "tutor").map((t) => ({ id: `more-${t}`, barOnly: true, path: t === "explain" ? P : `${P}?tab=${t}`, mocks: lanMock(),
    ready: { explain: `document.querySelector("#note h1")`, translate: `document.querySelector("#trDoc .tr-row")`, assistant: `document.querySelector("#asLog .as-turn")`, mindmap: `document.querySelector("#mmSvg .mm-node")`, related: `document.querySelector("#rpList li")` }[t], setup: MORE(NEED[t]) })),
  // Canvas 단추(막대에 보임)를 누르면 먼저 ⋯가 열려 선택 칸이 보이고, 상자 안에서 다시 누르면 내보내고 결과 글이 보인다(내보내기 응답은 모의, 서버에 보내지 않음)
  { id: "mindmap-export", barOnly: true, path: `${P}?tab=mindmap`, ready: `document.querySelector("#mmSvg .mm-node")`,
    mocks: [[/^\/api\/runs\/[^/]+\/mindmap-export$/, async () => ({ action: "exported", path: `/x/분석 자료/${LONG_CK}-mindmap.canvas`, reason: "" })]],
    setup: `(async()=>{${wait} const b=document.getElementById("mmExport"); if(!document.getElementById("moreBtn")) return "n/a: 전 화면"; b.click(); await sleep(250); const m=document.getElementById("mmExportMsg"); if(m.textContent) return "선택 칸을 보이기 전에 내보냄"; if(!document.getElementById("mmExportRelated").getBoundingClientRect().height) return "선택 칸이 보이지 않음"; b.click();
      const ok=await until(()=>/내보냄/.test(m.textContent) && m.getBoundingClientRect().height>0 && document.getElementById("moreBox").contains(m)); return ok ? "ok" : "결과 글이 보이지 않음";})()` },
  { id: "more-pdf", barOnly: true, path: P, ready: `document.querySelector("#note h1") && document.querySelector("#viewer .page canvas")`, mocks: lanMock(true),
    setup: `(async()=>{${wait} document.querySelector("#viewSwitch [data-view=pdf]").click(); await sleep(300); const r=await ${MORE([...BAR])}; if(r!=="ok") return r; return document.querySelector("#moreBox .note-toolbar") ? "PDF를 보는데 노트 막대가 들어 있음" : "ok";})()` },
  { id: "more-ideas", barOnly: true, path: "/ideas", ready: `document.querySelector("#saved .id-saved-a .btn")`, mocks: lanMock(), setup: MORE(["#fontSize"]) },
  { id: "more-list", barOnly: true, path: "/", ready: `document.getElementById("counts")?.textContent && document.querySelector(".lan-badge")`, mocks: lanMock(), setup: MORE([".lan-badge"]) },
  // AI 모델 설정(2026-12-03): 처음 상태(모두 기본값 따름), 비싼 조합(fable·max) 경고·목록 밖 값 경고·긴 조교 이름, 깨진 파일(저장·되돌리기 막힘),
  // LAN 막대, 목록·설정 화면의 ⋯ 안 링크
  { id: "settings", path: "/settings", ready: SET_READY },
  { id: "settings-costly", path: "/settings", ready: SET_READY, mocks: [[/^\/api\/settings\/models$/, async (u) => {
      const d = await real(u), pick = { explain: ["fable", "max"], read: ["sonnet", "max"], tutor: ["haiku", "high"], read_check: ["gpt-6.2-astra", "xhigh"] };
      for (const r of d.rows) if (pick[r.key]) [r.model, r.effort] = pick[r.key];
      return { ...d, broken: null, warnings: [`models.json의 tutor.model: 목록 밖 값이라 기본값을 씀 ${LONG_TOKEN}`, `환경변수 CLAUDE_CODE_EFFORT_LEVEL ${LONG_URL}`],
        assistants: [{ name: LONG_KO, engine: "claude", model: LONG_TOKEN, effort: null, available: false }, { name: "보안", engine: "codex", model: "gpt-6.1-sol", effort: "high", available: true }] }; }]],
    setup: `(async()=>{${wait} await sleep(200); const on=[...document.querySelectorAll(".set-costly")].filter((e)=>!e.hidden).map((e)=>e.closest(".set-card").dataset.key).join(",");
      return on==="explain,read" && !document.getElementById("warns").hidden ? "ok" : "경고 "+on;})()` },
  { id: "settings-broken", path: "/settings", ready: SET_READY, mocks: [[/^\/api\/settings\/models$/, async (u) => ({ ...(await real(u)), broken: "JSON이 아님",
      warnings: [`설정 파일을 쓰지 않고 모든 줄을 기본값으로 부릅니다: JSON이 아님. ${LONG_TOKEN}`] })]],
    setup: `(async()=>{${wait} const s=document.getElementById("explain-model"); s.value="opus"; s.dispatchEvent(new Event("change",{bubbles:true})); await sleep(100);
      return document.getElementById("save").disabled && document.getElementById("reset").disabled && !document.getElementById("warns").hidden ? "ok" : "깨진 파일인데 저장·되돌리기가 열림";})()` },
  // #102 엔진 선택: Codex를 고른 줄(목록·상한 글이 그 엔진 것), 짝이 같은 엔진(두 카드에 이유·저장 막힘), 실행 파일이 없는 엔진(그 카드에 이유·저장 막힘)
  { id: "settings-engine", path: "/settings", ready: SET_READY, mocks: [[/^\/api\/settings\/models$/, async (u) => {
      const d = await real(u), pick = { tutor: ["codex", null, null], tutor_verify: ["claude", "sonnet", null], explain: ["codex", "gpt-6.2-astra", "xhigh"] };
      for (const r of d.rows) if (pick[r.key]) [r.engine, r.model, r.effort] = pick[r.key];
      return { ...d, broken: null, warnings: [], installed: { claude: true, codex: true } }; }]],
    setup: `(async()=>{${wait} await sleep(150); document.querySelector(".set-card[data-key=tutor]").scrollIntoView({block:"start"}); const card=(k)=>document.querySelector(\`.set-card[data-key=\${k}]\`), eng=(k)=>card(k).querySelector(".set-engine").textContent;
      const shown=[...document.querySelectorAll(".set-pair,.set-missing")].filter((e)=>!e.hidden).length; const opts=[...document.getElementById("explain-model").options].map((o)=>o.value);
      return eng("tutor")==="Codex" && eng("tutor_verify")==="Claude" && !shown && opts.includes("gpt-6.2-astra") && !opts.includes("opus") && /비용 미확인/.test(card("tutor").querySelector(".set-cap").textContent) ? "ok" : "엔진 카드가 다름";})()` },
  { id: "settings-pair", path: "/settings", ready: SET_READY, mocks: [[/^\/api\/settings\/models$/, async (u) => ({ ...(await real(u)), broken: null, warnings: [], installed: { claude: true, codex: true } })]],
    setup: `(async()=>{${wait} const s=document.getElementById("read-engine"); s.value="codex"; s.dispatchEvent(new Event("change",{bubbles:true})); await sleep(150);
      const on=[...document.querySelectorAll(".set-pair")].filter((e)=>!e.hidden).map((e)=>e.closest(".set-card").dataset.key).join(",");
      document.querySelector(".set-card[data-key=read] .set-pair").scrollIntoView({block:"center"}); await sleep(100);
      return on==="read,read_check" && document.getElementById("save").disabled ? "ok" : "짝 경고 "+on;})()` },
  { id: "settings-missing", path: "/settings", ready: SET_READY, mocks: [[/^\/api\/settings\/models$/, async (u) => ({ ...(await real(u)), broken: null, warnings: [], installed: { claude: true, codex: false } })]],
    setup: `(async()=>{${wait} const s=document.getElementById("explain-engine"); s.value="codex"; s.dispatchEvent(new Event("change",{bubbles:true})); await sleep(150);
      const m=document.querySelector(".set-card[data-key=explain] .set-missing"); m.scrollIntoView({block:"center"}); await sleep(100); return !m.hidden && document.getElementById("save").disabled && /실행 파일 없음/.test(s.selectedOptions[0].textContent) ? "ok" : "설치 안 된 엔진인데 저장이 열림";})()` },
  // #105 agy(Gemini): 꺼짐(켜기 칸이 빈 칸) — 고르면 그 카드에 이유·저장 막힘, 켜짐 — agy를 고른 카드에 격리·대화 기록 안내와 상한 글
  { id: "settings-agy-off", path: "/settings", ready: SET_READY, mocks: [[/^\/api\/settings\/models$/, async (u) => ({ ...(await real(u)), broken: null, warnings: [],
      installed: { claude: true, codex: true, agy: false }, off: ["agy"] })]],
    setup: `(async()=>{${wait} const s=document.getElementById("tutor-engine"); s.value="agy"; s.dispatchEvent(new Event("change",{bubbles:true})); await sleep(150);
      const m=document.querySelector(".set-card[data-key=tutor] .set-missing"); m.scrollIntoView({block:"center"}); await sleep(100);
      const c=document.querySelector(".set-card[data-key=tutor]");
      return !m.hidden && /agy_command/.test(m.textContent) && c.querySelector(".set-agy").hidden && c.querySelector(".set-pair").hidden && document.getElementById("save").disabled && /꺼짐/.test(s.selectedOptions[0].textContent) ? "ok" : "꺼진 agy인데 저장이 열림";})()` },
  { id: "settings-agy-on", path: "/settings", ready: SET_READY, mocks: [[/^\/api\/settings\/models$/, async (u) => {
      const d = await real(u), pick = { tutor: ["agy", null, null], read_check: ["agy", "gemini-4-hydrogen", "high"] };
      for (const r of d.rows) if (pick[r.key]) [r.engine, r.model, r.effort] = pick[r.key];
      return { ...d, broken: null, warnings: [], installed: { claude: true, codex: true, agy: true }, off: [] }; }]],
    setup: `(async()=>{${wait} await sleep(150); const card=(k)=>document.querySelector(\`.set-card[data-key=\${k}]\`); card("read_check").scrollIntoView({block:"start"}); await sleep(100);
      const agy=[...document.querySelectorAll(".set-agy")].filter((e)=>!e.hidden).map((e)=>e.closest(".set-card").dataset.key).sort().join(",");
      const bad=[...document.querySelectorAll(".set-pair,.set-missing")].filter((e)=>!e.hidden).length;
      const picked=document.getElementById("read_check-model").value+"/"+document.getElementById("read_check-effort").value;
      return agy==="read_check,tutor" && !bad && picked==="gemini-4-hydrogen/high" && card("read_check").querySelector(".set-engine").textContent==="Gemini(agy)" && /거부 규칙/.test(card("read_check").querySelector(".set-cap").textContent) ? "ok" : "agy 카드 "+agy+" 문제 "+bad;})()` },
  { id: "settings-lan", path: "/settings", ready: SET_READY, mocks: lanMock(true), setup: LAN },
  { id: "more-settings-list", barOnly: true, path: "/", ready: `document.getElementById("counts")?.textContent`, setup: MORE(['a[href="/settings"]']) },
  { id: "more-settings", barOnly: true, path: "/settings", ready: SET_READY, setup: MORE(['a[href="/ideas"]', 'a[href="/reading"]']) },
  { id: "long-title-lan", path: P, ready: `document.querySelector("#note h1") && document.querySelector(".lan-badge")`, narrowOnly: true,
    mocks: [[/^\/api\/papers\/toy2026paper$/, async (u) => ({ ...(await real(u)), title: `${LONG_EN} / ${LONG_KO}` })], ...lanMock(true)], setup: `(async()=>{${wait} ${TABS_OK} return "ok";})()` },
  { id: "long-title-pdf-lan", path: P, ready: `document.querySelector("#note h1") && document.querySelector("#viewer .page canvas") && document.querySelector(".lan-badge")`, narrowOnly: true,
    mocks: [[/^\/api\/papers\/toy2026paper$/, async (u) => ({ ...(await real(u)), title: `${LONG_EN} / ${LONG_KO}` })], ...lanMock()], setup: click("#viewSwitch [data-view=pdf]") },
  { id: "toc-jump", barOnly: true, path: P, ready: `document.querySelector("#note section") && !document.getElementById("tocSelect").hidden`,
    setup: `(async()=>{${wait} const t=document.getElementById("tocSelect"); if(!document.getElementById("moreBtn")) return "n/a: 전 화면"; document.getElementById("moreBtn").click(); await sleep(200); const id=t.options[4].value; t.value=id; t.dispatchEvent(new Event("change",{bubbles:true})); await sleep(400);
      const s=document.getElementById(id).getBoundingClientRect(), n=document.getElementById("noteScroll").getBoundingClientRect(); return document.getElementById("moreBox").hidden && s.top>=n.top-1 && s.top<n.bottom ? "ok" : "절로 가지 않음";})()` },
  { id: "mode-pick", barOnly: true, path: `${P}?tab=translate`, ready: `document.querySelector("#trDoc .tr-row")`,
    setup: `(async()=>{${wait} if(!document.getElementById("moreBtn")) return "n/a: 전 화면"; document.getElementById("moreBtn").click(); await sleep(200); document.querySelector('#trMode [data-mode="ko"]').click(); await sleep(300);
      const ok=document.getElementById("moreBox").hidden && document.getElementById("trDoc").classList.contains("mode-ko"); document.querySelector('#trMode [data-mode="pair"]').click(); return ok ? "ok" : "고른 뒤 닫히지 않음";})()` },
  { id: "gen-open", barOnly: true, path: "/", ready: `document.querySelectorAll("#jobs .job").length >= 5`, mocks: [[/^\/api\/jobs$/, async () => JOBS()]],
    setup: `(async()=>{${wait} const g=document.getElementById("genMore"); if(!g) return "n/a: 전 화면"; const state=document.getElementById("genState").textContent; g.click(); await sleep(200);
      const a=[g.getAttribute("aria-expanded"), document.getElementById("ckForm").getBoundingClientRect().height>0, document.getElementById("jobs").getBoundingClientRect().height>0, /보류|진행/.test(state)]; g.click(); await sleep(200);
      a.push(g.getAttribute("aria-expanded"), document.getElementById("ckForm").getBoundingClientRect().height===0); return JSON.stringify(a)===JSON.stringify(["true",true,true,true,"false",true]) ? "ok" : JSON.stringify(a);})()` },
  { id: "login", path: "/static/login.html", ready: `document.getElementById("loginForm")` },
  // ── 수정 1회차 상태 ──
  // 1. 작업 줄: 대기·실행 중(단계·회차·취소 중)·실패(긴 사유)·통과(긴 Vault 경로)·보류, 번역 탭 진행 막대
  { id: "jobs-running", path: "/", ready: `document.querySelectorAll("#jobs .job").length >= 5`, mocks: [[/^\/api\/jobs$/, async () => JOBS()]],
    setup: `(async()=>{${wait} ${GEN_OPEN} return /모델 설정: .*목록 밖/.test(document.querySelector("#jobs [data-mw]")?.textContent || "") ? "ok" : "작업의 모델 설정 경고가 없음";})()` },
  { id: "jobs-translate", path: `${P}?tab=translate`, ready: `document.querySelector("#trStatus:not([hidden]) .tr-bar span")`, mocks: [[/^\/api\/jobs$/, async () => JOBS()]] },
  // 논문별 작업 카드(2026-11-30): 실제 데이터로 펼친 모습, 25건(이전 실행을 모두 펼침), 카드 ↔ 행 이동, 옛 API(다시 켜기 전 서버)
  { id: "jobs-open", path: "/", ready: `document.querySelector("#jobs .job") && document.querySelector("#rows .p-title")`, setup: `(async()=>{${wait} ${GEN_OPEN} return "ok";})()` },
  { id: "jobs-many", path: "/", ready: `document.querySelectorAll("#jobs .job").length >= 20`, mocks: [[/^\/api\/jobs$/, async () => MANY_JOBS()]],
    setup: `(async()=>{${wait} ${GEN_OPEN} const n=document.querySelectorAll("#jobs .job").length, d=[...document.querySelectorAll("#jobs details")]; if(!d.length) return "n/a: 전 화면"; d.forEach((e)=>{e.open=true;}); await sleep(2600);
      if(window.__xss || document.querySelector("#jobs img")) return "악성 글자가 요소가 됨"; if(n!==25) return "작업 "+n; const closed=[...document.querySelectorAll("#jobs details:not([open])")].length; if(closed) return "다시 그린 뒤 접힘 "+closed;
      const small=[...document.querySelectorAll("#jobs summary")].filter((e)=>e.getBoundingClientRect().height < (innerWidth<=1024?44:20)).length; return small ? "작은 summary "+small : "ok";})()` },
  { id: "jobs-jump", path: "/", ready: `document.querySelector("#jobs .job") && document.querySelector("#rows .p-title")`,
    setup: `(async()=>{${wait} ${GEN_OPEN} const b=[...document.querySelectorAll("[data-to-paper]")].find((e)=>e.dataset.toPaper==="demo2026math"); if(!b) return "n/a: 전 화면";
      const vis=(e)=>{ const r=e.getBoundingClientRect(); return r.height>0 && r.top<innerHeight && r.bottom>50; };
      document.querySelector('#scope [data-scope="explained"]').click(); const q=document.getElementById("q"); q.value="toy"; q.dispatchEvent(new Event("input",{bubbles:true})); b.click(); await sleep(300);
      const row=document.activeElement; if(row.tagName!=="TR" || row.dataset.ck!=="demo2026math" || !vis(row)) return "행으로 가지 않음"; if(q.value) return "검색이 남음";
      const gm=document.getElementById("genMore"); if(gm.getAttribute("aria-expanded")==="true"){ gm.click(); await sleep(200); }
      row.querySelector("[data-to-jobs]").click(); await sleep(300); const card=document.activeElement; document.querySelector('#scope [data-scope="work"]').click();
      return card.tagName==="LI" && card.dataset.ck==="demo2026math" && vis(card) ? "ok" : "카드로 가지 않음";})()` },
  { id: "jobs-old-api", path: "/", ready: `document.querySelector("#jobs .job") && document.querySelector("#rows .p-title")`, mocks: [[/^\/api\/papers$/, OLD_PAPERS]],
    setup: `(async()=>{${wait} ${GEN_OPEN} const t=document.getElementById("rows").textContent; if(!document.querySelector("[data-to-paper]")) return "n/a: 전 화면"; return /확인 불가/.test(t) && !/웹\s\d/.test(t) && !document.querySelector("#rows .error-box, #jobs .error-box") ? "ok" : "옛 API 화면이 다름";})()` },
  // 작업 기록 파일 알림(2026-12-01): 보관 중(접힌 칸 옆 글이 잘리지 않는지, 펼친 칸), 실행기 없음의 다른 이유
  ...["kept", "kept-open", "blocked"].map((k) => ({ id: `jobs-${k}`, path: "/", ready: `document.querySelector("#jobs .job") && document.querySelector("#rows .p-title")`, mocks: [[/^\/api\/jobs$/, async () => (k === "blocked" ? BLOCKED_JOBS() : KEPT_JOBS())]],
    setup: `(async()=>{${wait} const s=document.getElementById("genState"), n=document.getElementById("jobsNote"), phone=s && s.getClientRects().length>0; if(!n) return "n/a: 전 화면";
      if(phone && !${k === "blocked" ? "/작업 기록 문제로 실행 안 함/" : "/지난 작업 기록 따로 보관.*진행 3건/"}.test(s.textContent)) return "단추 옆 글: "+s.textContent; if(phone && (s.scrollHeight>s.clientHeight+1 || s.scrollWidth>s.clientWidth+1)) return "단추 옆 글이 잘림";
      ${k === "kept" ? "" : GEN_OPEN} const t=${k === "blocked" ? `document.getElementById("jobs").textContent` : "n.textContent"}; if(!/해설·번역 결과는 그대로/.test(t)) return "알림 없음";
      return /웹\s(\d|없음)/.test(document.getElementById("rows").textContent) ? "웹 횟수가 보임" : "ok";})()` })),
  // 허용 길이의 긴 citekey가 든 표·카드(실행 중·실패 코드·긴 run-id와 함께): 문서·표 칸·작업 칸의 가로 초과 0, 글을 자르지 않음. -only는 그 행만 남긴 표(열 너비를 정할 다른 행이 없을 때)
  ...["", "-only", "-old-api"].map((k) => ({ id: `wide-ids${k}`, path: "/", ready: `document.querySelectorAll("#jobs .job").length >= 12 && document.querySelector("#rows .p-title")?.textContent.includes("verylong")`,
    mocks: [[/^\/api\/papers$/, async (u) => { const d = await widePapers(u); if (k === "-only") d.papers = d.papers.slice(0, 4); if (k === "-old-api") for (const p of d.papers) { delete p.translate; delete p.explain.run_ids; } return d; }], [/^\/api\/jobs$/, async () => WIDE_JOBS()]],
    setup: `(async()=>{${wait} ${GEN_OPEN} document.querySelectorAll("#jobs details").forEach((e)=>{e.open=true;}); await sleep(200); ${WIDE_OK}
      for(const s of ["explained","all","work"]){ document.querySelector('#scope [data-scope="'+s+'"]').click(); await sleep(150); const w=document.querySelector(".table-wrap"); if(w.scrollWidth>w.clientWidth) return s+" 표 +"+(w.scrollWidth-w.clientWidth); }
      if(innerWidth>900) document.getElementById("papersTitle").scrollIntoView(); return "ok";})()` })),
  // 창을 줄였다 늘리면 다시 맞춘다: 보통 글만 있는 실제 목록에서 칸 폭 800 → 원래대로(넓은 화면만)
  { id: "table-refit", path: "/", wideOnly: true, ready: `document.querySelector("#jobs .job") && document.querySelector("#rows .p-title")`,
    setup: `(async()=>{${wait} const w=document.querySelector(".table-wrap"), t=document.querySelector("table.papers"), m=document.querySelector(".list-main"), st=()=>[t.classList.contains("tight"), w.scrollWidth-w.clientWidth];
      const a=st(); m.style.width="800px"; await sleep(500); const b=st(); m.style.width=""; await sleep(500); const c=st();
      return JSON.stringify([a,b,c])==="[[false,0],[true,0],[false,0]]" ? "ok" : JSON.stringify([a,b,c]);})()` },
  // 2. 긴 식별자·입력: citekey·URL·DOI·파일 이름·한글/영문 긴 제목·공백 없는 토큰
  { id: "long-ids-list", path: "/", ready: `[...document.querySelectorAll("#rows .p-title")].some((e) => e.textContent.includes("Revisited"))`,
    mocks: [[/^\/api\/papers$/, async (u) => { const d = await real(u); const b = d.papers.find((x) => x.pdf && x.explain?.count) || d.papers[0];
      d.papers.unshift(longPaper(b, LONG_CK, LONG_EN), longPaper(b, `${LONG_CK}ko`, `${LONG_KO} ${LONG_URL}`)); return d; }]] },
  { id: "long-ids-paper", path: P, ready: `document.querySelector("#note h1")?.textContent.includes("Supercal")`,
    mocks: [[/^\/api\/papers\/toy2026paper$/, async (u) => ({ ...(await real(u)), title: `${LONG_EN} / ${LONG_KO}` })],
            [/^\/api\/notes\/[^/]+$/, async (u) => { const d = await real(u); d.title = `${LONG_KO} ${LONG_TOKEN}`;
              d.preface_html = `${d.preface_html || ""}<p>긴 주소 ${LONG_URL} · DOI ${LONG_DOI} · 파일 ${LONG_FILE} · <code>${LONG_CK}</code></p>`; return d; }]] },
  { id: "long-ids-related", path: `${P}?tab=related`, ready: `document.querySelector("#rpList li")`, needsMock: true,
    mocks: [[/^\/api\/related\/paper\/toy2026paper$/, async () => withLongRelated()]],
    setup: `(async()=>{${wait} document.querySelector('#rpView [data-view="references"]').click();
      return (await until(()=>document.querySelector("#rpList .rp-title")?.textContent.includes("Revisited"))) ? "ok" : "긴 카드 없음";})()` },
  { id: "long-ids-ideas", path: "/ideas", ready: `[...document.querySelectorAll("#cands .id-cand-t")].some((e) => e.textContent.includes("Revisited"))`,
    mocks: [[/^\/api\/ideas\/candidates$/, async (u) => { const d = await real(u); d.papers.unshift({ ...d.papers[0], citekey: LONG_CK, title: LONG_EN,
              venue: `${LONG_KO} ${LONG_TOKEN}`, authors: LONG_TOKEN }); return d; }],
            [/^\/api\/ideas$/, async (u) => { const d = await real(u); for (const r of d.records) r.papers = (r.papers || []).map((x) => ({ ...x, citekey: LONG_CK }));
              if (d.records[0]) d.records[0].ideas = [LONG_EN, LONG_KO]; return d; }]],
    setup: `(async()=>{${wait} const c=[...document.querySelectorAll("#cands .id-cand")].find((e)=>e.textContent.includes("Revisited")); c?.querySelector("input")?.click(); await sleep(300);
      return document.querySelector("#chosen .id-chip") ? "ok" : "고르기 실패";})()` },
  // 3. 조교 긴 답(긴 문단·칩 여러 개·긴 URL·DOI·토큰)
  { id: "assistant-long", path: `${P}?tab=assistant`, ready: `document.getElementById("asLog")?.textContent.includes("example.org")`,
    mocks: [[/^\/api\/assistant\/toy2026paper\/conversations\/[^/]+$/, withLongTurn]],
    setup: `(async()=>{${wait} const t=[...document.querySelectorAll("#asLog .as-turn")].pop(); t?.scrollIntoView({block:"start"}); await sleep(200); return "ok";})()` },
  // 4. 업로드: 긴 이름의 PDF를 고르면 citekey 제안 칸이 열린다(제안 응답은 모의, PDF는 브라우저 밖으로 나가지 않는다)
  { id: "upload-suggest", path: "/", ready: `document.getElementById("counts")?.textContent`, mocks: [[/^\/api\/citekey\/suggest$/, async () => SUGGEST]],
    node: async (sid) => {
      const file = join(profile, LONG_FILE);
      copyFileSync(new URL("../tests/fixtures/demo/demo2026math.pdf", import.meta.url), file);
      const { root } = await send("DOM.getDocument", {}, sid);
      const { nodeId } = await send("DOM.querySelector", { nodeId: root.nodeId, selector: "#fileInput" }, sid);
      await send("DOM.setFileInputFiles", { files: [file], nodeId }, sid);
    },
    setup: `(async()=>{${wait} ${GEN_OPEN} const ok=await until(()=>document.querySelector("#ckWhy code") && document.querySelector("#ckCheck ul")); return ok ? "ok" : "제안 칸이 열리지 않음";})()` },
  // 5. 키보드가 열린 상태 근사(실기기 아님): 휴대폰 폭·높이 420에서 조교 입력창에 초점 → 입력창·묻기 단추가 보이는 영역 안인지
  { id: "assistant-keyboard", path: `${P}?tab=assistant`, ready: `document.querySelector("#asLog .as-turn")`, phoneOnly: true, vh: 420,
    setup: `(async()=>{${wait} const q=document.getElementById("asQ"), b=document.getElementById("asSend"); q.focus(); await sleep(400);
      const vis=(e)=>{ const r=e.getBoundingClientRect(), H=visualViewport ? visualViewport.height : innerHeight; const hit=document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);
        return {top: Math.round(r.top), bottom: Math.round(r.bottom), inside: r.top >= 0 && r.bottom <= H + 0.5, on_top: hit===e || e.contains(hit)}; };
      window.__kb={vh: innerHeight, focus: document.activeElement===q, input: vis(q), send: vis(b)}; return "ok";})()` },
  // 연구 아이디어의 칩 링크처럼 /paper/<ck>#page=N으로 열면 좁은 화면은 PDF 그 쪽을 먼저 보이고 초점은 옮기지 않는다
  { id: "hash-page", path: `${P}#page=3`, ready: `document.querySelector("#note h1") && document.querySelector("#viewer .page canvas")`, narrowOnly: true,
    setup: `(async()=>{${wait} await sleep(600); const b=document.getElementById("backToNote");
      window.__hash={view: document.getElementById("split").dataset.view, page: Number(document.getElementById("pageNum").value), back_visible: !b.hidden,
        focus_moved: document.activeElement===b}; b.click(); await sleep(300); window.__hash.after_back=document.getElementById("split").dataset.view; return "ok";})()` },
  { id: "chip-jump", path: P, ready: `document.querySelector("#note button.ptag-fact[data-page]") && document.querySelector("#viewer .page canvas")`,
    narrowOnly: true, setup: `(async()=>{${wait}
      const chips=[...document.querySelectorAll("#note button.ptag-fact[data-page]")]; const chip=chips[Math.floor(chips.length/2)];
      const sc=document.getElementById("noteScroll"); chip.scrollIntoView({block:"center"}); await sleep(200);
      const before={scroll: Math.round(sc.scrollTop), page: Number(chip.dataset.page)};
      chip.click(); await sleep(900);
      const split=document.getElementById("split"), back=document.getElementById("backToNote");
      const jumped={view: split?.dataset.view, back_visible: !!back && !back.hidden && back.getBoundingClientRect().width>0,
        pdf_page: Number(document.getElementById("pageNum").value), note_visible: getComputedStyle(document.querySelector(".note-pane")).visibility};
      back?.click(); await sleep(400);
      const returned={view: split?.dataset.view, scroll: Math.round(sc.scrollTop), focus_is_chip: document.activeElement===chip,
        chip_active: chip.classList.contains("active"), pdf_visible: getComputedStyle(document.querySelector(".pdf-pane")).visibility};
      window.__jump={before, jumped, returned}; return "ok";})()` },
];
const ONLY = args.states ? new Set(args.states.split(",")) : null;

const MEASURE = (EXPECT) => `(() => {
  const W = ${EXPECT}, de = document.documentElement;   // 에뮬레이션 폭(넘치면 모바일 Chrome이 innerWidth를 늘려 축소해 보인다)
  const desc = (e) => e.tagName.toLowerCase() + (e.id ? "#" + e.id : "") + (typeof e.className === "string" && e.className.trim() ? "." + e.className.trim().split(/\\s+/).slice(0, 3).join(".") : "");
  const path = (e) => { const out = []; for (let p = e; p && p !== document.body && out.length < 4; p = p.parentElement) out.unshift(desc(p)); return out.join(" > "); };
  const shown = (e) => { const r = e.getBoundingClientRect(); if (!r.width || !r.height) return false;
    for (let p = e; p; p = p.parentElement) { const s = getComputedStyle(p); if (s.visibility === "hidden" || s.display === "none") return false; } return true; };
  const clipper = (e) => { for (let p = e.parentElement; p && p !== document.body && p !== de; p = p.parentElement) {
    if (getComputedStyle(p).overflowX !== "visible") return p; } return null; };
  const out = { vp: [W, innerHeight], scrollWidth: de.scrollWidth, bodyScrollWidth: document.body.scrollWidth, offscreen: [], hscroll: [] };
  out.page_ok = de.scrollWidth <= W && innerWidth === W;
  out.innerWidth = innerWidth;
  for (const e of document.body.querySelectorAll("*")) {
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    if ((r.right > W + 0.5 || r.left < -0.5) && !clipper(e)) out.offscreen.push({ el: path(e), left: Math.round(r.left), right: Math.round(r.right) });
  }
  // 가로로 스크롤되는 칸: 노트·용어집 표, pre 블록, 수식, 마인드맵, PDF만 허용(목록의 논문 표는 허용하지 않는다, 2026-11-30 M7 수정 1회차)
  // 수정 1회차: 줄 안 code는 허용하지 않는다(줄바꿈돼야 한다). 표·pre 블록·수식·PDF·마인드맵만
  const ALLOWED = ".note table, .tr-gloss table, .note pre, .math, .katex-display, #pdfScroll, .mm-view, .mm-svg";
  for (const e of document.querySelectorAll("*")) {
    const s = getComputedStyle(e);
    if (!["auto", "scroll"].includes(s.overflowX) || e.scrollWidth <= e.clientWidth + 1) continue;
    out.hscroll.push({ el: path(e), over: e.scrollWidth - e.clientWidth, allowed: e.matches(ALLOWED), shown: shown(e) });
  }
  out.hscroll_bad = out.hscroll.filter((h) => !h.allowed && h.shown);
  // 읽기 본문 글자 크기·줄 간격
  const READ = { note: "#note section p, #note section li", translate: "#trDoc .kind-text .tr-ko", assistant: "#asLog .as-answer p, #asLog .as-answer li", ideas: "#resDoc p, #resDoc li", compare: "#table .rd-text", tutor: "#tuDoc .tu-mine, #tuDoc p:not(.small), #tuDoc li", login: ".login p.sub" };
  out.fonts = {};
  for (const [k, sel] of Object.entries(READ)) {
    const e = [...document.querySelectorAll(sel)].find(shown);
    if (!e) continue;
    const s = getComputedStyle(e), fs = parseFloat(s.fontSize);
    out.fonts[k] = { px: Math.round(fs * 10) / 10, lh: Math.round(parseFloat(s.lineHeight) / fs * 100) / 100, width: Math.round(e.getBoundingClientRect().width),
                     chars_per_line: Math.round(e.getBoundingClientRect().width / fs) };
  }
  out.body_px = parseFloat(getComputedStyle(document.body).fontSize);
  // 누르는 곳(40px 미만, 화면에 보이는 것만). ::after(position:absolute)로 넓힌 누르는 영역은 더해서 본다
  const TAP = "button:not(.ptag), .btn, input:not([type=hidden]):not([type=checkbox]):not([type=radio]), select, textarea, [role=tab], .brand, .topbar-link, .toc a, label.switch";
  const small = [];
  let taps = 0;
  for (const e of document.querySelectorAll(TAP)) {
    if (!shown(e) || e.closest(".legend")) continue;
    taps++;
    const r = e.getBoundingClientRect(), a = getComputedStyle(e, "::after");
    const grow = a.content !== "none" && a.position === "absolute" ? [-(parseFloat(a.left) || 0) - (parseFloat(a.right) || 0), -(parseFloat(a.top) || 0) - (parseFloat(a.bottom) || 0)] : [0, 0];
    if (Math.min(r.height + grow[1], r.width + grow[0]) < 40) small.push({ el: path(e), w: Math.round(r.width), h: Math.round(r.height), text: (e.textContent || e.value || "").trim().slice(0, 16) });
  }
  out.tap = { total: taps, under40: small.length, items: small.slice(0, 12) };
  // 잘려서 일부만 보이는 누르는 곳(overflow:hidden 조상 밖으로 2px 넘게 나감): 넘침으로 세지 않지만 누를 수 없다
  out.clipped = [];
  for (const e of document.querySelectorAll(TAP)) {
    if (!shown(e)) continue;
    const r = e.getBoundingClientRect();
    for (let p = e.parentElement; p && p !== document.body; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (cs.overflowX === "visible" && cs.overflowY === "visible") continue;
      const q = p.getBoundingClientRect();
      if (["auto", "scroll"].includes(cs.overflowX) || ["auto", "scroll"].includes(cs.overflowY)) break;   // 스크롤 칸 안은 스크롤로 닿는다
      if (r.left < q.left - 2 || r.right > q.right + 2 || r.top < q.top - 2 || r.bottom > q.bottom + 2) out.clipped.push({ el: path(e), text: (e.textContent || "").trim().slice(0, 16) });
      break;
    }
  }
  const chip = [...document.querySelectorAll("#note button.ptag-fact[data-page], #trDoc .tr-page")].find(shown);
  if (chip) { const r = chip.getBoundingClientRect(), a = getComputedStyle(chip, "::after");
    out.chip = { h: Math.round(r.height), hit_h: Math.round(r.height - 2 * (parseFloat(a.top) || 0)) }; }
  // 좁은 화면: PDF·노트가 동시에 보이지 않는다
  const pdf = document.querySelector(".pdf-pane"), note = document.querySelector(".note-pane");
  if (pdf && note) out.panes = { pdf: shown(pdf), note: shown(note) };
  // 튜터 본문이 보이는 높이(수정 1회차 2026-11-29): 글 칸(#tuScroll)의 높이와 그 위 고정 영역·아래 답 칸
  const tu = document.getElementById("tuScroll");
  if (tu && shown(tu)) { const f = document.getElementById("tuForm");
    out.tutor = { body: Math.round(tu.clientHeight), top: Math.round(tu.getBoundingClientRect().top), form: shown(f) ? Math.round(f.getBoundingClientRect().height) : 0, text: shown(document.getElementById("tuText")) }; }
  // 위쪽 고정 영역(H1): 본문 칸(스크롤되는 글·그림·PDF, 같이 스크롤되는 탐색 칸, 덮개)이 시작하는 높이. 그 위는 모두 막대로 센다
  {
    const H = innerHeight, q = (sel) => [...document.querySelectorAll(sel)].filter(shown);
    const pdfView = document.getElementById("split")?.dataset.view === "pdf" && W <= 900;
    const bodies = q(pdfView ? "#pdfScroll" : "#noteScroll, #trScroll, #asScroll, #mmView, #rpScroll, #rpExplore, #rpKci, #tuScroll, .tab-panel.covered");
    const bar = document.querySelector(".topbar");
    const px = bodies.length ? Math.min(...bodies.map((e) => e.getBoundingClientRect().top)) : bar ? bar.getBoundingClientRect().bottom : 0;
    const box = document.getElementById("moreBox"), open = Boolean(box && shown(box));
    // 실제로 본문이 보이는 줄(가운데 세로선에서 막대·펼침 상자가 아닌 것). 펼침 상자는 본문을 가리므로 따로 센다
    let seen = 0, over = 0, n = 0;
    for (let y = 1; y < H; y += 2) { n++; const e = document.elementFromPoint(W / 2, y); if (!e) continue;
      if (open && box.contains(e)) over++; else if (y >= px && !e.closest(".topbar, .pane-tabs")) seen++; }
    const last = bodies.length ? Math.max(...bodies.map((e) => Math.min(H, e.getBoundingClientRect().bottom))) : H;
    out.top = { px: Math.round(px * 10) / 10, ratio: Math.round(px / H * 1000) / 10, over20: px > H * ${TOP_MAX} + 0.01, open, overlay: open ? Math.round(box.getBoundingClientRect().height) : 0,
      seen: Math.round(seen / n * 1000) / 10, body: Math.round(last - px),
      bars: [...document.querySelectorAll(".topbar, .pane-tabs, .pdf-toolbar, .note-toolbar, .as-info, .tr-status, .mm-status, .rp-status, .rp-form")].filter((e) => shown(e) && !(box && box.contains(e)) && e.getBoundingClientRect().top < px).map((e) => desc(e).split(".").slice(0, 2).join(".") + " " + Math.round(e.getBoundingClientRect().height)) };
    const papers = document.querySelector('section[aria-labelledby="papersTitle"]');           // 목록: 논문 목록이 첫 화면에서 시작하는 높이
    if (papers && shown(papers) && scrollY === 0 && document.getElementById("genMore")?.getAttribute("aria-expanded") !== "true") {
      const y = papers.getBoundingClientRect().top; out.top.list = Math.round(y * 10) / 10; out.top.list_ratio = Math.round(y / H * 1000) / 10; out.top.list_over20 = y > H * ${TOP_MAX} + 0.01; }
  }
  if (window.__jump) out.jump = window.__jump;
  if (window.__hash) out.hash = window.__hash;
  if (window.__kb) out.kb = window.__kb;
  if (${GEOM}) {                                                          // 수정 2회차에 바꾼 규칙의 계산된 값(첫 번째 보이는 요소)
    const cs = (sel, props) => { const e = [...document.querySelectorAll(sel)].find(shown); if (!e) return null; const c = getComputedStyle(e);
      return Object.fromEntries(props.map((k) => [k, c.getPropertyValue(k)])); };
    out.styles = { as_form: cs("#asForm", ["position", "bottom", "z-index"]), badge: cs(".rp-badges .badge", ["white-space", "overflow-wrap", "line-height", "padding-top", "border-radius", "height"]),
      p_title: cs(".p-title", ["overflow-wrap"]), code: cs(":not(pre) > code", ["overflow-wrap"]), error_box: cs(".error-box", ["overflow-wrap"]) };
  }
  if (${GEOM}) out.geom = [...document.body.querySelectorAll("*")].filter((e) => !e.closest("#pdfScroll") && shown(e)).map((e) => {
    const r = e.getBoundingClientRect(); return desc(e) + "|" + [r.left, r.top, r.width, r.height].map((v) => Math.round(v * 2) / 2).join(","); });
  return out;
})()`;

// ── DevTools 파이프 ──
const profile = mkdtempSync(join(tmpdir(), "pw-mobile-check-"));
const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check",
  "--disable-background-networking", "--disable-component-update", "--disable-sync", "--no-pings", "--disable-extensions",
  "--disable-default-apps", "--hide-scrollbars", `--user-data-dir=${profile}`, "about:blank"], { stdio: ["ignore", "ignore", "pipe", "pipe", "pipe"] });
chrome.stderr.on("data", () => {});
const toChrome = chrome.stdio[3], fromChrome = chrome.stdio[4];
let seq = 0, buf = "";
const pending = new Map(), listeners = [];
fromChrome.on("data", (chunk) => {
  buf += chunk.toString("utf8");
  let i;
  while ((i = buf.indexOf("\0")) >= 0) {
    const msg = JSON.parse(buf.slice(0, i));
    buf = buf.slice(i + 1);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
    } else if (msg.method) listeners.forEach((f) => f(msg));
  }
});
function send(method, params = {}, sessionId) {
  const id = ++seq;
  toChrome.write(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }) + "\0");
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function evaluate(sid, expression) {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, sid);
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
}

function mockFile(path) {
  const m = path.match(/^\/api\/related\/paper\/([^/]+)$/);
  const ck = m ? decodeURIComponent(m[1]) : "";
  if (/[\\/]|\.\./.test(ck)) return null;                            // 저장본 폴더 밖 파일을 가리키지 않게
  const f = m ? join(MOCK, `lookup-${ck}.json`) : path === "/api/related/explore" ? join(MOCK, "explore-cited.json") : null;
  return f && existsSync(f) ? f : null;
}

async function main() {
  mkdirSync(OUT, { recursive: true });
  if (SHOTS) mkdirSync(SHOTS, { recursive: true });
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId: sid } = await send("Target.attachToTarget", { targetId, flatten: true });
  const network = {};
  let loaded = 0;
  let stateMocks = [];
  listeners.push((m) => {
    if (m.sessionId !== sid) return;
    if (m.method === "Page.loadEventFired") loaded++;
    if (m.method === "Fetch.requestPaused") {                          // 127.0.0.1 밖 요청은 보내지 않고 기록만
      const u = new URL(m.params.request.url);
      const local = u.protocol === "data:" || u.protocol === "blob:" || u.origin === new URL(BASE).origin;
      const sm = local && stateMocks.find(([re]) => re.test(u.pathname));
      if (sm) {                                                        // 상태별 모의 응답(서버에 보내지 않음)
        network[`STATE MOCK ${u.pathname.replace(/\/conversations\/[^/]+$/, "/conversations/<id>").replace(/\/notes\/[^/]+$/, "/notes/<run>")}`] =
          (network[`STATE MOCK ${u.pathname.replace(/\/conversations\/[^/]+$/, "/conversations/<id>").replace(/\/notes\/[^/]+$/, "/notes/<run>")}`] || 0) + 1;
        Promise.resolve().then(() => sm[1](u.pathname + u.search)).then((obj) => send("Fetch.fulfillRequest", { requestId: m.params.requestId, responseCode: 200,
          responseHeaders: [{ name: "Content-Type", value: "application/json" }], body: Buffer.from(JSON.stringify(obj)).toString("base64") }, sid))
          .catch(() => send("Fetch.failRequest", { requestId: m.params.requestId, errorReason: "Failed" }, sid).catch(() => {}));
        return;
      }
      const mock = MOCK && local && m.params.request.method === "POST" && mockFile(u.pathname);
      if (mock) {                                                      // 저장본으로 응답(서버에 보내지 않음)
        network[`MOCK ${u.pathname}`] = (network[`MOCK ${u.pathname}`] || 0) + 1;
        send("Fetch.fulfillRequest", { requestId: m.params.requestId, responseCode: 200,
          responseHeaders: [{ name: "Content-Type", value: "application/json" }], body: readFileSync(mock).toString("base64") }, sid).catch(() => {});
        return;
      }
      network[local ? u.origin : `BLOCKED ${u.origin}`] = (network[local ? u.origin : `BLOCKED ${u.origin}`] || 0) + 1;
      send(local ? "Fetch.continueRequest" : "Fetch.failRequest", local ? { requestId: m.params.requestId }
        : { requestId: m.params.requestId, errorReason: "BlockedByClient" }, sid).catch(() => {});
    }
  });
  await send("Page.enable", {}, sid);
  await send("Runtime.enable", {}, sid);
  await send("Fetch.enable", { patterns: [{ urlPattern: "*" }] }, sid);
  const results = [];
  for (const [w, h] of SIZES) {
    const mobile = w <= TOUCH_MAX;
    await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile }, sid);
    await send("Emulation.setTouchEmulationEnabled", mobile ? { enabled: true, maxTouchPoints: 5 } : { enabled: false }, sid);
    for (const st of STATES) {
      if (ONLY && !ONLY.has(st.id)) continue;
      const row = { state: st.id, width: w, height: h, size: sizeKey(w, h) };
      if (st.narrowOnly && w > NARROW) { row.skipped = "넓은 화면(나란히 배치)에서는 해당 없음"; results.push(row); continue; }
      if (st.wideOnly && w <= NARROW) { row.skipped = "카드 화면(표가 아님)에서는 해당 없음"; results.push(row); continue; }
      if (st.phoneOnly && w > 760) { row.skipped = "휴대폰 폭에서만 잼"; results.push(row); continue; }
      if (st.barOnly && !isPhone(w, h)) { row.skipped = "휴대폰 막대에서만 잼"; results.push(row); continue; }
      if (st.needsMock && !MOCK) { row.skipped = "--mock-dir 없음"; results.push(row); continue; }
      try {
        stateMocks = st.mocks || [];
        if (st.vh) {
          row.height = st.vh;
          await send("Emulation.setDeviceMetricsOverride", { width: w, height: st.vh, deviceScaleFactor: mobile ? 2 : 1, mobile }, sid);
        }
        if (st.path.includes("#")) {                                 // 주소가 #만 다르면 Chrome이 다시 읽지 않으므로 빈 페이지를 거친다
          const b0 = loaded;
          await send("Page.navigate", { url: "about:blank" }, sid);
          for (let t = 0; t < 30 && loaded === b0; t++) await sleep(100);
        }
        const before = loaded;
        await send("Page.navigate", { url: BASE + st.path }, sid);
        for (let t = 0; t < 100 && loaded === before; t++) await sleep(100);
        let ready = false;
        for (let t = 0; t < 80 && !ready; t++) { ready = Boolean(await evaluate(sid, `Boolean(${st.ready})`)); if (!ready) await sleep(150); }
        row.ready = ready;
        await sleep(500);
        if (st.node) await st.node(sid);
        if (st.setup) row.setup = await evaluate(sid, st.setup);
        row.m = await evaluate(sid, MEASURE(w));
        if (SHOTS && SHOT_WIDTHS.has(w) && (!SHOT_STATES || SHOT_STATES.has(st.id)) && !String(row.setup || "").startsWith("n/a")) {
          const { data } = await send("Page.captureScreenshot", { format: "png" }, sid);
          row.shot = join(SHOTS, `${PREFIX}${st.id}-${args.sizes ? `${w}x${h}` : w}.png`);
          writeFileSync(row.shot, Buffer.from(data, "base64"));
        }
        if (st.after) await evaluate(sid, st.after);
      } catch (e) {
        row.error = String(e.message || e);
      }
      stateMocks = [];
      if (st.vh) await send("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: mobile ? 2 : 1, mobile }, sid);
      results.push(row);
      process.stdout.write(`${w} ${st.id}: ${row.error || row.skipped || (row.m ? `${row.m.page_ok ? "ok" : "넘침"} 밖${row.m.offscreen.length} 칸${row.m.hscroll_bad.length} 잘림${row.m.clipped.length} 작은탭${row.m.tap.under40}${isPhone(w, row.height) && row.m.top ? ` 위 ${row.m.top.px}px ${row.m.top.ratio}%${topBad(row) ? " ✗" : ""}` : ""}${row.setup !== undefined && row.setup !== "ok" ? ` [${row.setup}]` : ""}` : "-")}\n`);
    }
  }
  writeFileSync(join(OUT, "results.json"), JSON.stringify(results, null, 1));
  writeFileSync(join(OUT, "network.json"), JSON.stringify(network, null, 1));
  writeFileSync(join(OUT, "summary.md"), summary(results, network));
  return results;
}

// 390×844에서 튜터 본문 높이 목표(수정 1회차): 지도·설명 450px, 질문(답 칸 펼침) 350px
const TU_MIN = { "tutor-map": 450, "tutor-explain": 450, "tutor-questions": 350 };
const tuLow = (r) => r.m?.tutor && r.width === 390 && r.height === 844 && r.m.tutor.body < (TU_MIN[r.state] || 0);

// H1: 세로 휴대폰(760px 이하)은 위쪽 고정 영역·목록 시작이 20% 이하, 가로 휴대폰은 본문 높이 120px 이상. 화면 높이를 바꾼 키보드 근사 상태는 빼고 본다
const MIN_BODY = 120;
const topBad = (r) => { const t = r.m?.top; if (!t || !isPhone(r.width, r.height) || (r.state.endsWith("-keyboard"))) return false;
  return r.width <= 760 && r.height > r.width ? Boolean(t.over20 || t.list_over20) : t.body < MIN_BODY; };

function summary(results, network) {
  const states = [...new Set(results.map((r) => r.state))];
  const cell = (r) => {
    if (!r) return "–";
    if (r.skipped) return "해당 없음";
    if (r.error) return `오류`;
    if (String(r.setup || "").startsWith("n/a")) return "n/a";
    const m = r.m, bad = !m.page_ok || m.offscreen.length || m.hscroll_bad.length || m.clipped.length || !r.ready || (r.setup !== undefined && r.setup !== "ok");
    return `${bad ? "✗" : "✓"} ${m.scrollWidth}/${m.innerWidth}${m.offscreen.length ? ` 밖${m.offscreen.length}` : ""}${m.hscroll_bad.length ? ` 칸${m.hscroll_bad.length}` : ""}${m.clipped.length ? ` 잘림${m.clipped.length}` : ""}${r.ready ? "" : " 준비X"}${r.setup !== undefined && r.setup !== "ok" ? ` 동작X(${r.setup})` : ""}`;
  };
  const lines = ["# 모바일 점검 결과", "", `- 기준: ${BASE}, 생성 ${new Date().toISOString()}`,
    "- 칸: `✓|✗ scrollWidth/innerWidth`, `밖N` = 잘라 내는 조상 없이 화면 밖으로 나간 요소 수, `칸N` = 표·pre 블록·수식·마인드맵·PDF가 아닌데 가로로 스크롤되는 칸 수(줄 안 code 포함), `준비X` = 준비 조건 미충족", "",
    `| 상태 | ${SIZES.map(([w, h]) => sizeKey(w, h)).join(" | ")} |`, `|---|${SIZES.map(() => "---").join("|")}|`];
  for (const s of states) lines.push(`| ${s} | ${SIZES.map(([w, h]) => cell(results.find((r) => r.state === s && r.size === sizeKey(w, h)))).join(" | ")} |`);
  const tops = SIZES.filter(([w, h]) => isPhone(w, h));
  if (tops.length) {
    lines.push("", "## 위쪽 고정 영역(H1, 본문 칸이 시작하는 높이 px · 화면 높이 대비 %)", "",
      `- 상한 ${TOP_MAX * 100}%(세로). '펼침'은 ⋯를 연 상태 — 막대 높이는 그대로이고 상자가 본문을 덮는 높이를 +로 적음. '목록'은 논문 목록이 시작하는 높이(첫 화면). 가로는 본문 높이(px)만 ${MIN_BODY} 이상인지 봄`, "",
      `| 상태 | ${tops.map(([w, h]) => sizeKey(w, h)).join(" | ")} |`, `|---|${tops.map(() => "---").join("|")}|`);
    for (const s of states) {
      const rs = tops.map(([w, h]) => results.find((r) => r.state === s && r.size === sizeKey(w, h)));
      if (!rs.some((r) => r?.m?.top)) continue;
      lines.push(`| ${s} | ${rs.map((r) => { const t = r?.m?.top; if (!t) return "–"; if (String(r.setup || "").startsWith("n/a")) return "n/a";
        return `${topBad(r) ? "✗ " : ""}${t.px} · ${t.ratio}%${t.open ? ` (펼침 +${t.overlay})` : ""}${t.list !== undefined ? ` · 목록 ${t.list} · ${t.list_ratio}%` : ""}${r.height < r.width ? ` · 본문 ${t.body}` : ""}${r.state.endsWith("-keyboard") ? " (키보드 근사)" : ""}`; }).join(" | ")} |`);
    }
    const worst = results.filter((r) => r.m?.top && r.width <= 760 && r.height > r.width && !r.state.endsWith("-keyboard") && !String(r.setup || "").startsWith("n/a"));
    if (worst.length) { const m = worst.reduce((a, b) => (b.m.top.ratio > a.m.top.ratio ? b : a)); lines.push("", `- 가장 큰 값: ${m.state} ${m.size} ${m.m.top.px}px ${m.m.top.ratio}% (막대: ${m.m.top.bars.join(", ")}) · 20% 초과 ${worst.filter(topBad).length}건 / ${worst.length}건`); }
  }
  lines.push("", "## 읽기 본문 글자(px / 줄 간격 / 한 줄 글자 수 근사)", "", `| 상태 | 폭 | 본문 |`, "|---|---|---|");
  for (const r of results) if (r.m && Object.keys(r.m.fonts).length) {
    lines.push(`| ${r.state} | ${r.width} | ${Object.entries(r.m.fonts).map(([k, f]) => `${k} ${f.px}px/${f.lh}/${f.chars_per_line}자`).join(" · ")} |`);
  }
  lines.push("", "## 누르는 곳 40px 미만(보이는 것만)", "", "| 상태 | 폭 | 수/전체 | 예 |", "|---|---|---|---|");
  for (const r of results) if (r.m && r.width <= TOUCH_MAX) {
    lines.push(`| ${r.state} | ${r.width} | ${r.m.tap.under40}/${r.m.tap.total} | ${r.m.tap.items.slice(0, 4).map((i) => `${i.text || i.el.split(" > ").pop()} ${i.w}×${i.h}`).join(", ")} |`);
  }
  const jumps = results.filter((r) => r.m?.jump);
  if (jumps.length) {
    lines.push("", "## 칩 → PDF → 노트로(좁은 화면)", "", "| 폭 | 누르기 전 | 누른 뒤 | 돌아온 뒤 |", "|---|---|---|---|");
    for (const r of jumps) lines.push(`| ${r.width} | ${JSON.stringify(r.m.jump.before)} | ${JSON.stringify(r.m.jump.jumped)} | ${JSON.stringify(r.m.jump.returned)} |`);
  }
  const hashes = results.filter((r) => r.m?.hash);
  if (hashes.length) {
    lines.push("", "## #page=N 주소로 열기(좁은 화면)", "", "| 폭 | 결과 |", "|---|---|");
    for (const r of hashes) lines.push(`| ${r.width} | ${JSON.stringify(r.m.hash)} |`);
  }
  const kbs = results.filter((r) => r.m?.kb);
  if (kbs.length) {
    lines.push("", "## 키보드가 열린 상태 근사(휴대폰 폭 × 높이 420, 조교 입력창에 초점 — 실기기 아님)", "", "| 폭×높이 | 초점 | 입력창(위·아래·보임·가림 없음) | 묻기 단추 |", "|---|---|---|---|");
    for (const r of kbs) { const k = r.m.kb, f = (x) => `${x.top}~${x.bottom} ${x.inside ? "보임" : "밖"} ${x.on_top ? "가림없음" : "가림"}`;
      lines.push(`| ${r.width}×${k.vh} | ${k.focus} | ${f(k.input)} | ${f(k.send)} |`); }
  }
  const tus = results.filter((r) => r.m?.tutor);
  if (tus.length) {
    lines.push("", "## 튜터 본문이 보이는 높이(px, 위 고정 영역 / 본문 / 아래 글 칸)", "", "| 상태 | 폭×높이 | 위 | 본문 | 글 칸 | 목표(390) |", "|---|---|---|---|---|---|");
    for (const r of tus) lines.push(`| ${r.state} | ${r.width}×${r.height} | ${r.m.tutor.top} | ${r.m.tutor.body} | ${r.m.tutor.form}${r.m.tutor.text ? "(입력 칸 보임)" : ""} | ${r.width === 390 && r.height === 844 && TU_MIN[r.state] ? `${TU_MIN[r.state]} ${tuLow(r) ? "✗" : "✓"}` : ""} |`);
  }
  const panes = results.filter((r) => r.m?.panes && r.width <= NARROW);
  lines.push("", `## 좁은 화면 PDF·노트 동시 표시: ${panes.filter((r) => r.m.panes.pdf && r.m.panes.note).length}건 / ${panes.length}건`);
  lines.push("", "## 요청 출처(BLOCKED = 127.0.0.1 밖, 보내지 않음 · MOCK = --mock-dir 저장본 · STATE MOCK = 상태별 모의 응답, 둘 다 브라우저 안에서 응답)", "", "```", JSON.stringify(network, null, 1), "```");
  const bad = results.filter((r) => r.m && (!r.m.page_ok || r.m.offscreen.length || r.m.hscroll_bad.length || r.m.clipped.length));
  if (bad.length) {
    lines.push("", "## 넘침 상세(처음 5개씩)", "");
    for (const r of bad) lines.push(`- ${r.state} ${r.width}: scrollWidth ${r.m.scrollWidth}; 밖: ${r.m.offscreen.slice(0, 5).map((o) => `${o.el}[${o.left}~${o.right}]`).join("; ")}; 칸: ${r.m.hscroll_bad.slice(0, 5).map((o) => `${o.el}(+${o.over})`).join("; ")}; 잘림: ${r.m.clipped.slice(0, 5).map((o) => `${o.el}「${o.text}」`).join("; ")}`);
  }
  return lines.join("\n") + "\n";
}

let code = 0;
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => { chrome.kill(); rmSync(profile, { recursive: true, force: true }); process.exit(130); });
main().then((res) => {
  code = res.some((r) => r.error || tuLow(r) || topBad(r) || (r.m && (!r.ready || (r.setup !== undefined && r.setup !== "ok") || !r.m.page_ok || r.m.offscreen.length || r.m.hscroll_bad.length || r.m.clipped.length
    || (r.m.kb && !(r.m.kb.focus && r.m.kb.input.inside && r.m.kb.send.inside && r.m.kb.input.on_top && r.m.kb.send.on_top))))) ? 1 : 0;
}).catch((e) => { console.error(e); code = 2; }).finally(async () => {
  try { await send("Browser.close"); } catch { /* 이미 닫힘 */ }
  await sleep(300);
  chrome.kill();
  rmSync(profile, { recursive: true, force: true });
  process.exit(code);
});
