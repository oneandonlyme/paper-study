# paper-pipeline

논문 PDF 1편을 다루는 실행기(`scripts/paper_run.py`)와 선택 기능(주간 학습·국내 수집)이다. 설치·위치·설정은 저장소 루트 `README.md`. 명령은 설치 폴더에서 `./paper-run …`(Windows `paper-run.bat …`)으로 부른다. 스크립트별 설명은 `scripts/README-scripts.md`, 판정 규칙·독립성 증거·한계는 `scripts/paper_run.py` 맨 위 docstring.

## 폴더 구성

| 경로 | 내용 |
|---|---|
| `scripts/` | 실행기와 점검기. `paper_run.py`가 공통 진입점이고 결과를 JSON으로 표준 출력한다 |
| `scripts/sources/` | 수집 어댑터(선택 기능) |
| `config/prompts/` | 모델 지시문(일반화돼 있다. 내 연구 맥락은 자료 폴더의 `research.md`·`codebook.md`에서 넣는다) |
| `config/templates/` | 독해 노트 양식 |
| `skills/` | Claude Code 스킬 원본(`{{PAPER_RUN}}` 틀. `./install.sh --with-skills`가 경로를 채운 사본을 만든다) |
| `tests/` | 시험(자료 폴더를 임시 폴더로 바꾸고 모델을 부르지 않는다) |

## 명령

| 하는 일 | 명령 |
|---|---|
| 빠른 해설: 전처리 → Claude 해설(한국어 8개 절 + 나의 메모, 문장마다 `[사실-p.N]`·`[해석]`·`[배경]`) → 기계 점검(`explain_check`) → 불통과면 1회 더 → 통과만 저장, 통과하면 노트 폴더에 사본 | `./paper-run explain <citekey 또는 PDF>` (`--no-export`로 사본 끔) |
| 독해·독립 검증 노트(Codex 필요): 전처리 → Codex 1단계 독립 추출 → Claude 독해 → 인용·형식 대조·Codex 2단계·Spin 검토 → 불일치 재독해(최대 2회) → 저장 | `./paper-run read <citekey 또는 PDF>` |
| 기존 노트 재검증(원래 노트는 읽기만) | `./paper-run verify <노트.md>` |
| 번역·원문 대조 | `./paper-run translate <citekey 또는 PDF>` (중단되면 `./paper-run resume <run-id>`) |
| 해설 사본 내보내기·마인드맵 | `./paper-run export <run-id>` · `./paper-run mindmap <run-id>`(쓰기 없음) · `./paper-run mindmap-export <run-id>` |
| 웹 화면이 부르는 1회 호출 | `ask`(조교) · `ideas`(연구 아이디어) · `reading`(읽은 논문) · `tutor`·`tutor-export`(튜터) · `register`(관심 논문 추가) · `citekey`(PDF citekey 제안). 요청은 표준 입력 JSON, 형식·상한은 `paper_run.py` docstring |
| 상태·이어 하기 | `./paper-run status [<run-id>]` · `./paper-run resume <run-id>` |
| 환경 점검(모델 호출 없음) | `./paper-run doctor` (CLI 위치·판·로그인·옵션, 설정 판·위치, 선택 기능) |
| 주간 학습(선택 기능) | `./paper-run weekly status|prepare|guide|check|fetch …` (아래 "주간 논문 학습") |

- 입력 PDF 경로는 명령을 실행한 위치 기준이다. 절대 경로가 가장 확실하다. citekey로 주면 PDF 폴더의 `<citekey>.pdf`를 쓴다(이름의 한글 정규화 차이는 맞춰 찾는다).
- 산출물: 실행 기록 `<기록 폴더>/runs/<run-id>/`(state.json에 입력·모델·단계·상태·결과 경로·실패 사유), 최종 노트·보고 `<결과 폴더>/runs/<run-id>/`. 실패·중단이면 최종 노트 없이 `status-<시각>.md`만 남는다.
- 자동 판정: `pipeline: verified`는 스크립트 대조(인용·쪽·형식)·독립 Codex 검증·Spin 검토를 통과했다는 자동 판정이다. 조건 누락·해석 오류는 잡지 못한다. 재독해 2회 뒤에도 남으면 `needs-fix`와 `verify.reason`.

## 번역 결과 형식 (paper_run translate)

`<citekey>-ko.json`(화면용, `format: "paper-translation/1"`)과 `<citekey>-ko.md`(사람용)를 같은 run 폴더에 새 파일로 둔다. 둘 다 translate_check 전체 점검을 통과한 것만 쓴다. 노트 폴더로 내보내지 않는다(내보내는 것은 해설·마인드맵·튜터 노트뿐).

| JSON 칸 | 뜻 |
|---|---|
| `citekey`·`title`·`run_id`·`pdf`·`pages`·`created`·`model`·`check: "passed"` | 서지·실행 정보 |
| `paragraphs[]` | 읽기 순서대로 모든 문단. `id`(문단 ID `p<쪽>-<쪽 안 순번 두 자리>`, 예 `p3-02`), `page`(시작 쪽 = PDF 물리 쪽, 화면 쪽 이동 기준), `pages`(쪽을 넘어간 문단이면 두 쪽), `kind`, `src`(원문), `ko`(번역), `chunk`(번역한 덩어리) |
| `kind`와 `ko` | `text`·`heading`·`caption` → 번역문 / `figure`(그림·표 안 글자, 표 칸 수치 포함)·`math`(추출하다 깨진 수식) → `"[원문 p.N 참조]"` / `references`(참고문헌)·`furniture`(머리말·꼬리말·쪽 번호·여백의 arXiv 표시) → `null`(번역하지 않고 원문만 둔다) |
| `glossary[]` | `en`·`ko`·`aliases`(같은 개념의 다른 표기)·`first`(그 용어가 원문에서 처음 나오는 번역 대상 문단 ID — 모델이 아니라 점검기가 계산)·`occurrences`(처음부터 끝까지 그 용어가 나온 번역 문단 수)·`consistent`(그중 처음 문단은 "한국어(영문)", 나머지는 같은 한국어를 쓴 수)·`misses`·`excluded`(세지 않은 등장: URL·큰따옴표 인용 문자열·더 긴 용어 안) |
| `glossary_step` | 용어집 사전 단계(덩어리 번역 전에 문서 전체로 1회)의 용어 수·회차·시간·비용·경고(원문에 없거나 일부만 겹쳐 뺀 용어) |
| `chunks[]`·`chunk_rule`·`totals`·`limits` | 덩어리별 쪽·문단 수·회차·재시도·시간·비용, 덩어리 규칙(글자·쪽 상한), 합계(용어집 포함 호출·재시도·중단·확인된 비용·비용 미확인 호출 수), 이 run의 상한 |
| `reading_order` | 2단으로 본 쪽, 번역 문단의 순서를 추출 순서와 다르게 다시 맞춘 쪽 |
| `check_report` | 전체 점검 결과(오류 0, 경고 목록, 통계, 쪽별 글자 대조) |

- **참고문헌은 번역하지 않고 원문 그대로 둔다**(건너뛰지 않음. 쪽마다 한 문단, 항목마다 줄바꿈). "References"·"Bibliography"·"참고문헌" 제목 뒤부터 다음 제목(부록 등) 전까지다.
- 그림 안의 글자·표 칸·깨진 수식은 번역하지 않고 `[원문 p.N 참조]`로 둔다(실행기가 붙이고 모델은 쓰지 않는다). 캡션은 본문처럼 번역한다. 인라인 수식·변수·코드·식별자·URL은 번역 안에 원문 그대로 옮긴다.
- 읽기 순서: 2단 편집은 쪽 가운데선 기준 왼쪽 단 → 오른쪽 단(가로지르는 제목·넓은 그림을 띠 경계로)으로, 1단은 위→아래로 다시 맞춘다. 단·쪽을 넘어가는 문장(앞이 문장 끝이 아니고 다음이 소문자)은 한 문단으로 잇는다. 3단 이상·떠 있는 상자·단을 걸친 그림 속 글은 바로잡지 못한다. 규칙과 한계는 `scripts/translate_segment.py` docstring, 점검 항목은 `scripts/translate_check.py` docstring.
- `-ko.md`: frontmatter(`type: source`, `kind: paper-translation`, `source_run`, `check: passed`, `status: draft`) → 안내문 → 쪽마다 `## p.N`, 문단마다 `**\[ID\]** 번역` 아래 `> 원문`(제목 문단은 `### 번역` + `<!-- ID -->`) → `## 용어집` 표 → `## 점검 결과`(통과·덩어리·호출·재시도·비용·용어·상한·읽기 순서·경고). 원문·번역·용어·경고·제목은 Markdown·HTML 문법을 글자로 바꿔 넣는다(`&`·`<`·`>`는 문자 참조, `\ ` * _ [ ] ( ) ! | ~ $ # + { }`는 역슬래시, 줄 머리 `-`·`숫자.`도). 그래서 원문에 `![](…)`·`[](…)`·`<img>` 같은 글이 있어도 이미지·링크·HTML로 열리지 않는다. 맨 URL을 뷰어가 자동 링크로 보이는 것(클릭해야 열림)은 막지 않는다.
- 용어 규칙: 용어집은 덩어리 번역 전에 문서 전체의 번역할 문단으로 정하고(`config/prompts/translate-glossary.md`), 처음 나오는 문단에서는 "한국어(영문)", 그 밖의 모든 등장 문단(제목·캡션 포함)에서는 같은 한국어를 쓰는지 점검하며 어기면 불통과다(덩어리 1회 다시, 그래도 남으면 실패). 자세한 규칙은 `scripts/translate_check.py` docstring "용어 규칙".

### 비용·출력 상한

| 상한 | 기본값 | 넘으면 | 바꾸는 법 |
|---|---|---|---|
| 쪽 수 | 150 | 모델을 부르기 전에 거절(`limit_exceeded`) | `--max-pages N` |
| 추출 글자 | 400,000 | 같음 | (고정) |
| 번역할 글자(본문·제목·캡션) | 200,000 | 같음 | `--max-chars N` |
| 덩어리 수 | 60 | 같음 | `--max-chunks N` |
| 한 쪽의 번역할 글자 | 덩어리 글자(6,000) | 그 쪽만 문단 경계에서 여러 덩어리로 나눔 | `--chunk-chars N` |
| 한 문단 | 12,000자 | 거절(문단 재구성 이상 추정) | (고정) |
| run 누적 호출 | 호출할 덩어리 × 3 + 3 | 다음 호출 전에 멈춤(`budget_exceeded`), resume해도 같은 상한 | `--max-calls N` |
| run 누적 확인 비용 | $10 | 같음 | `--max-cost-usd X` |
| 모델 출력 한 번 | 262,144바이트 | 형식 오류(1회 다시) | (고정) |
| 문단 번역 길이 | 원문의 4배·200자 중 큰 값 | 형식 오류 | (고정) |
| 용어집 | 사전 단계 80개, 덩어리 추가 20개, 전체 150개 | 형식 오류 | (고정) |
| CLI 출력 받기(stdout / stderr) | 1,048,576 / 65,536바이트 | 그 즉시 하위 프로세스를 끝내고 앞부분만 log에 "잘림" 표시와 함께 남긴 뒤 멈춤(`output_too_large`, 다시 부르지 않음). CLI는 새 세션으로 띄우고 상한·시간 초과·취소로 끝낼 때 그 그룹과 자손까지 신원(PID·시작 시각·명령)을 확인해 회수하며, 남은 프로세스는 log·사유에 적는다 | (고정) |

- 상한은 run을 만들 때 `state.json translate_limits`에 고정되고 `resume`도 같은 값을 쓴다(이어 하기로 올릴 수 없다). 올리려면 새 run을 `--max-…`로 만든다. 웹 화면의 "번역 생성"은 이 옵션을 붙이지 않으므로 항상 기본값이다(요청 본문으로 바꿀 수 없다).
- 입력 상한(쪽·추출 글자·번역할 글자·한 문단·덩어리)은 segment 단계와, 매 실행(`resume` 포함) 첫 모델 호출 전에 재사용한 문단 재구성·덩어리 계획으로 다시 검사한다. 상한 기록이 없는 이전 run은 현재 기본값을 state에 정해 넣고 검사한다.
- 호출 수는 모델을 부르기 직전에 회차를 `pending`(비용 미확인)으로 state에 먼저 적어 센다. 응답을 읽지 못함(5,000자리 정수 같은 값 포함)·점검·저장 실패·취소·강제 종료가 나도 그 회차는 이미 쓴 호출로 남으므로 `resume`이 `--max-calls`를 넘지 않는다. 강제 종료로 `pending`만 남은 회차는 다음 실행이 `lost`로 바꿔 계속 센다.
- `--max-cost-usd`는 **다음 호출을 시작하기 전에 지금까지 확인된 비용**으로 판단하는 임계값이다. 마지막 한 번의 호출이 임계값을 넘기는 비용과, 비용을 확인하지 못한 호출(취소·강제 종료·`lost`)은 막지 못하므로 절대 청구 상한이 아니다.
- 추출(PyMuPDF)은 상한 검사 전에 메모리를 쓴다. 상한은 과금 호출과 저장·수신 크기를 막는 장치이고 네이티브 파서의 순간 메모리 상한은 아니다. 출력 받기는 위 CLI 상한까지만 메모리에 둔다(read·verify·explain은 기존 방식 그대로).

## 주간 논문 학습 (선택 기능, 기본 꺼짐)

`<자료 폴더>/config/curriculum.yaml`이 있으면 켜진다(예시 `config/examples/curriculum.yaml`). macOS·Linux만. 커리큘럼에 따라 다음 논문을 미리 독해·검증하고(`prepare` → `paper_run read`, Codex 필요), 매주 월요일 기준 읽기 안내를 안내 폴더(`guide_dir`, 비우면 `<노트 폴더>/weekly`)에 새 파일로 만든다.

| 하는 일 | 명령 |
|---|---|
| 상태 보기(주차별 PDF·준비·안내, 7일 튜터 계획을 켰으면 튜터 진행) | `./paper-run weekly status` |
| 다음 논문 준비(멈춘 run은 resume) | `./paper-run weekly prepare` (`--dry-run` 대상만, `--week N` 지정) |
| 이번 주 안내 생성(full·reading-only·skeleton) | `./paper-run weekly guide` (`--out DIR` 시험 저장, `--new-version` v2, `--skeleton` 모델 없이) |
| 저장된 안내 점검 | `./paper-run weekly check "<안내.md>"` |
| PDF 내려받기(공식 공개 경로, robots.txt 준수) | `./paper-run weekly fetch --week N` |
| 정기 실행 전 확인 | `./paper-run weekly precheck guide|prepare` (0 할 일 있음, 1 없음·꺼짐, 2 게이트 확인 실패) |

- 안내의 사실 문장은 verified 검증 노트의 행 ID·쪽으로만 쓰고, 산문(1·2·5.3·6절)은 도구 없는 Claude 1회(점검 불통과면 1회 더)로 받아 guide_check(근거 행·쪽·숫자 글자 일치, 7절 보존)를 통과한 것만 싣는다. 7절은 사용자 작성란이다.
- 커리큘럼 칸: `connection_elements`(6절 연결 요소, 목록 또는 `이름: 표시 이름`), `guide_dir`(절대 경로), `notion:`(선택), `gate`(선택), `curriculum_label`·`prepare_slot`(안내 글에 덧붙이는 말). 연구주제 요약은 `research.md`에서 넣는다.
- 기록: `<기록 폴더>/weekly/progress.jsonl`(추가만), 잠금 `weekly/lock`, 산문 원본·프롬프트·로그 `weekly/{prose,prompts,raw,logs}`.
- 7일 튜터 계획(선택, `scripts/weekly_tutor.py`): `<자료 폴더>/config/weekly-tutor.yaml`이 있으면(예시 `config/examples/weekly-tutor.yaml`) 안내 0절 뒤에 "이번 주 7일 계획 (튜터)" 절(1일 지도·2~4일 설명·5~6일 질문·7일 한 장 노트와 끝낸 것으로 보는 기준, 튜터 탭 링크 `<바탕 주소>/paper/<citekey>?tab=tutor`)을 넣고, status 주차마다 `tutor`(state·day_today·done_through·behind·개념·질문 개수·내보냄 여부)를 더한다. 모델 호출·쓰기 없음. status만 웹 상태 폴더의 튜터 기록(`tutor/sessions/`)과 `<기록 폴더>/exports/tutor-export.jsonl`을 읽는다(사용자 글은 출력에 넣지 않음). 링크 주소(`links`, 1~3개)는 웹 화면의 Host 검사가 받는 꼴(127.0.0.1·localhost·사설 IPv4·Tailscale 100.64.0.0/10)만 받고, 틀리면 멈추지 않고 안내·status에 오류를 보인다. 커리큘럼 칸이 아니라 별도 파일인 것은 코드를 되돌려도 옛 판이 멈추지 않게 하려는 것이다.
- 정기 실행은 사용자가 cron·launchd·작업 관리 도구에 직접 등록한다(자동으로 등록하지 않는다). 무인으로 AI 에이전트가 명령을 부르게 할 때는 `scripts/bash_gate.py`를 Claude Code PreToolUse 훅으로 `paper-pipeline/.claude/settings.json`에 등록하고(git 제외), 커리큘럼에 `gate: true`(정확히 true)를 두면 precheck가 그 파일을 검사한다: `disableAllHooks`·`allowManagedHooksOnly`가 켜져 있지 않고, matcher `Bash`의 `type: "command"` 훅이 이 설치의 `scripts/bash_gate.py`를 실행 가능한 Python으로 부르며, 훅 항목에 `"onFailure": "block"`이 있고(없거나 `"continue"`·다른 값이면 거절. 훅이 실패하면 명령이 막히게 한다, Claude Code v2.1.295 이상), `async`·`asyncRewake`·`if`·5초 미만 `timeout`이 없어야 한다(아니면 종료 2). 이미 쓰던 settings.json에 이 줄이 없으면 더할 때까지 precheck가 멈춘다.
  - **정적 검사의 한계**: 그 파일 하나만 본다. 사용자·local·관리자 설정과 실행 인자(`--settings` 등)가 정한 실제 값, 훅이 실제로 막는지는 알 수 없다. 처음 켤 때와 설정을 바꿀 때는 무인 세션에서 허용 목록 밖 명령이 실제로 막히는지 직접 확인한다.
  - **게이트가 통과시키는 명령**: 설치 폴더의 `.venv/bin/python`(절대 경로 글자 그대로. 경로에 공백·따옴표·한글 등이 있으면 `shlex.quote` 꼴)으로 부르는 `scripts/weekly_paper.py guide|prepare|status|precheck guide|precheck prepare`(`--today` 선택, 앞에 `cd <paper-pipeline 절대 경로> && ` 선택)와 `ls`(옵션·경로는 영문·숫자·`. _ / -`만, 셸 확장 글자 없이)·`date`·`date +%Y-%m-%d`뿐이다. 자동화 프롬프트의 명령도 이 꼴로 쓴다(다른 Python·상대 경로·링크로 돌아 친 경로는 막힌다). 훅 명령의 Python도 같은 `.venv/bin/python`을 쓴다.
- Notion 사본(선택): 커리큘럼 `notion: {weekly_db, papers_db, path_root}`와 `<자료 폴더>/config/.env`의 `NOTION_TOKEN`이 모두 있으면 안내의 AI 결과 절(7절 제외)을 Notion 주간 학습 행에 올린다(`scripts/notion_sync.py`). 없으면 skipped.

## 국내 수집 (선택 기능, 기본 꺼짐)

`<자료 폴더>/config/sources/<이름>.yaml`이 있으면 켜진다(예시 `config/examples/sources/example.yaml`, 기간 `period`). 순서는 `scripts/README-scripts.md` "수집 순서". `resolve_meta.py`를 직접 실행하면 등록부를 입력 행으로 다시 만들므로 먼저 `--dry-run`으로 본다.
