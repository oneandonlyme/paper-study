# 논문 작업공간 (paper-study) 사용 설명서

[← README](../README.md)

논문 PDF를 올리면 **자기 컴퓨터에서** 자기 Claude 계정으로 한국어 해설·번역·조교·튜터·아이디어를 만들고, 원문 쪽과 나란히 보는 프로그램이다. 웹 화면은 이 컴퓨터(127.0.0.1)에서만 열린다.

> **확인 범위**: macOS(Apple 칩, macOS 27, Python 3.14.3)에서 설치·실행을 확인했다. Linux는 GitHub Actions 자동 시험(`ubuntu-latest`, x86_64, 가짜 AI)으로 확인한다. 설치 프로그램은 glibc 2.28 이상의 aarch64도 받지만 그 조합은 자동 시험에 들어 있지 않다. 실제 Claude·Codex 호출과 설치 파일 실행은 각자 컴퓨터에서 처음 확인된다.
>
> **도움말**: 막히면 [자주 나는 문제](#자주-나는-문제)를 본다. 보안 결함 신고는 [SECURITY.md](../SECURITY.md).

## 준비물

| 무엇 | 필요한 것 |
|---|---|
| 컴퓨터 | macOS(Apple 칩) 또는 Linux(glibc 2.28 이상의 x86_64·aarch64. Ubuntu 20.04·Debian 10 이상 등). 빈 공간 1GB 이상(받는 부품은 macOS에서 136MB였다. Python·Claude Code와 논문은 따로). PDF 부품(PyMuPDF)의 고정판이 Mac에서는 Apple 칩용만 있어 Apple 칩 Mac이 필요하다 |
| Python | 3.14 (64비트). macOS는 [Python 3.14 최신판 페이지](https://www.python.org/downloads/latest/python3.14/) 아래쪽 Files의 "Download macOS installer"를 받는다(python.org 첫 화면의 큰 단추는 다른 판이다. 2026.12.25. 확인). 설치 뒤 새 터미널에서 `python3.14 --version`. Debian·Ubuntu는 `python3.14-venv` 패키지도 필요하다 |
| Claude Code | 필수. [설치 안내](https://code.claude.com/docs/ko/setup)(영어 https://code.claude.com/docs/en/setup)대로 설치하고(macOS·Linux: `curl -fsSL https://claude.ai/install.sh \| bash`), 새 터미널에서 `claude --version`을 본 뒤 `claude`를 한 번 실행해 브라우저에서 로그인한다. 이 로그인은 claude.ai 웹 로그인과 따로 한다. 로그인이 끝나면 Control+C를 두 번 눌러 Claude를 끝내고, 줄 끝에 `%`가 보이면 다음으로 간다. Claude 유료 계정(Pro·Max·Ultra·Team·Enterprise) 또는 Console API 키가 필요하다(공식 문서, 2026.12.25. 확인) |
| Codex | 선택. 독해 노트의 독립 검증, 튜터 표본 검증, Codex 조교에만 쓴다. https://learn.chatgpt.com/docs/codex/cli |

## 받기

- **터미널 열기(macOS)**: Command(⌘)+Space → "터미널" 입력 → Enter. 이 설명서의 명령은 터미널에 한 줄씩 붙여 넣고 Enter로 실행한다. 처음이면 [터미널 가이드](https://code.claude.com/docs/ko/terminal-guide)를 본다.
- GitHub 저장소 페이지에서 받는다: **Releases**의 최신 zip, 또는 **Code → Download ZIP**. `git clone`으로 받아도 된다. 로그인이나 초대는 필요 없다.
- **zip**: 받은 zip을 공백·한글이 들어도 되는 폴더에 푼다(예: `~/Documents/paper-study`). macOS에서는 Finder에서 두 번 눌러 푼다(터미널 `unzip`은 한글 이름 파일에서 멈추는 것을 확인했다).
- **푼 폴더로 들어가기**: 터미널에 `cd `(cd와 빈칸 하나)를 치고, Finder에서 푼 폴더를 터미널 창으로 끌어다 놓은 뒤 Enter. `ls`를 쳐서 `install.sh`·`run.sh`·`paper-run`이 보이면 맞는 폴더다. 다음 절의 명령은 모두 이 폴더에서 실행한다.
- **git**: `git clone https://github.com/oneandonlyme/paper-study.git` → `cd paper-study`. macOS에서 git을 처음 치면 Apple 개발자 도구 설치 창이 뜰 수 있다. 설치한 뒤 같은 명령을 다시 친다.

## 계정과 약관

- 각 사용자가 Anthropic(Codex를 쓰면 OpenAI도)의 로그인 화면에서 **자기 계정으로 직접** 로그인한다. 원하면 Claude Console의 API 키로 로그인해도 된다.
- 이 프로그램은 로그인 정보나 토큰을 읽거나 저장하거나 전달하지 않고, 설치된 Claude Code를 수정하지 않고 그대로 부른다.
- (선택) agy(Gemini)는 기본 꺼짐이다. 켜려면 아래 "agy(Gemini)" 절대로 학습 사용을 먼저 끄고 터미널에서 `agy`를 한 번 실행해 자기 Google 계정으로 로그인한다.
- Claude Code를 부르는 이런 프로그램에 구독 계정을 쓰는 것을 Anthropic이 **명시적으로 허용한다고 확인한 것은 아니다(회색지대)**. 각 서비스의 약관과 사용 한도는 사용자가 확인한다. 공식 안내: https://code.claude.com/docs/en/legal-and-compliance (확인일 2026.12.03.)

## 설치 → 실행

| | macOS·Linux |
|---|---|
| 설치 | 터미널에서 `./install.sh` |
| 점검 | `./paper-run doctor`(설치 끝에 한 번 나온다) |
| 켜기 | `./run.sh` (브라우저까지 열려면 `./run.sh --open`) |
| 주소 | http://127.0.0.1:8765/ |
| 끄기 | 켜 둔 터미널 창에서 Ctrl-C(Control+C) |
| 다시 켜기 | 터미널을 열고 설치 폴더로 들어가(`cd `+폴더 끌어다 놓기) `./run.sh --open`. 설치는 다시 하지 않는다 |
| 실행기 | `./paper-run …` |

- `./paper-run doctor`는 모델을 부르지 않고 Claude Code·Codex의 위치·판·로그인·필요한 옵션, 설정 판과 쓰는 위치, 켜진 선택 기능을 보여 준다. 문제가 있으면 무엇을 고칠지 적는다.

- 설치는 이 폴더의 `.venv`(부품)와 자료 폴더 `library/`만 만든다. 관리자 권한을 쓰지 않고 시스템·셸·레지스트리 설정을 바꾸지 않는다. **여러 번 실행해도 자료와 설정을 지우거나 덮어쓰지 않는다.**
- `.venv` 안 어디에든(site-packages와 그 안의 패키지 폴더 …) 링크(심볼릭 링크)가 있거나, 열어 볼 수 없는 폴더가 있어 확인하지 못하면 설치와 켜기(`run.sh`·`paper-run`)를 멈춘다(macOS venv가 만드는 `bin/python` 링크는 정상). `library`와 그 안의 쓰는 폴더·설정 자리도 같다.
- Releases에서 받은 zip은 지문(SHA-256)을 Release 설명에 적힌 값과 비교한다(Code → Download ZIP에는 적어 둔 값이 없다). macOS는 `shasum -a 256 <받은 zip>`, Linux는 `sha256sum <받은 zip>`.
- 받는 부품은 판과 해시가 고정돼 있다(`requirements.lock.txt`). 해시가 다르면 설치하지 않는다.
- 자료 폴더를 다른 곳에 두려면 환경변수 `PAPER_STUDY_LIBRARY`에 절대 경로를 넣고 **설치할 때도 켤 때도** 같은 값을 쓴다. 폴더 이름에 공백·한글이 있어도 된다. PDF·기록·결과·웹 상태·노트 사본만 따로 두려면 아래 "자료의 자리"처럼 설정 파일의 위치 칸을 쓴다.
- Linux에서는 자료 폴더를 로컬 디스크에 둔다(네트워크 디스크 NFS·SMB에서는 파일 잠금을 믿기 어렵다).
- 설치 폴더나 자료 폴더를 나중에 옮겨도 결과 노트는 기록의 run 폴더 이름으로 지금 결과 폴더(`runs/<run-id>/`)에서 찾는다(이어 하기·해시 확인·해설과 번역 참고·내보내기·주간 안내). 기록이 run 폴더 꼴이 아니거나 그 run 폴더·결과 파일이 링크이면 옛 자리로 돌아가지 않고 거절한다(해설·번역 참고는 이유를 경고로 남기고 뺀다). 다만 PDF와 `verify`에 넣은 원래 노트는 기록에 적힌 절대 경로 그대로 확인하므로, 그 자리가 바뀌면 "이어 하기"가 실패한다(끝난 run은 모델을 다시 부르지 않고 결과·입력만 확인해, 다르면 0이 아닌 코드로 알린다). 처음부터 둘 곳에 두고 설치하는 것이 안전하다.

## 첫 논문부터 순서대로

1. **PDF 올리기와 해설**: 목록 화면의 "PDF 올리기"에서 파일을 고른다 → citekey(파일 별명)를 제안하면 확인하고 "올리고 생성". 몇 분 걸리고 "작업" 칸에 진행이 보인다. 또는 PDF를 `library/papers/<citekey>.pdf`로 넣고 목록에서 "해설 생성".
2. **보기**: 목록에서 논문을 누르면 왼쪽 PDF, 오른쪽 해설이 나온다. 노트 파일의 `[사실-p.N]` = 원문에 있는 내용, `[해석]` = AI의 풀이, `[배경]` = 논문 밖 일반 지식이다. 해설 탭에서는 사실 문장 끝에 작은 밑줄 `p.N`이 붙고(누르면 PDF가 그 쪽으로 간다. 한 문단에서 같은 쪽 문장이 이어지면 끝에 한 번만), 해석·배경 문장에는 문장마다 「AI 해석」·「배경」이 붙는다. 긴 문단은 화면에서만 나눠 보인다(노트 파일은 그대로). 통과한 해설·번역을 새로 만들려면 그 탭의 "해설 다시 생성"·"번역 다시 생성"(휴대폰은 ⋯ 안)을 누른다. 비용이 다시 들고, 먼저 만든 결과는 지우지 않는다.
   - **핵심 표시**: 해설 탭 맨 위 「핵심 요약」(무슨 문제인가·무엇을 했나·결과는·주의할 점·내 연구에 쓸 것)과 본문의 노란 밑칠·굵은 글씨 문장은 AI가 노트의 문장 가운데 고른 것이다. AI는 문장 번호만 고르고 글은 노트 그대로 보인다(맞는 문장이 없는 칸은 보이지 않는다). 「핵심만 보기」를 누르면 핵심 문장이 있는 절의 그 문장만 남고(이 브라우저에 기억), 「전체 보기」로 돌아온다. 바꿔도 읽던 절에 머문다. 넓은 화면은 이 단추가 읽는 동안 본문 위에 붙어 있고, 휴대폰은 「Aa」(읽기 설정)의 「해설 보기」에서도 바꾼다. 목차로 접힌 절을 고르면 전체 보기로 돌아간다. 새 해설은 점검을 통과하면 핵심 표시를 자동으로 고르고(AI를 1회 부르고 답의 형식이 틀리면 1회 더 부르므로 비용이 든다. 실패해도 해설은 그대로), 그 전에 만든 해설은 상자 자리의 「핵심 표시 만들기」나 `./paper-run keypoints <run-id>`로 만든다. 같은 노트로 이미 만들었으면 AI를 부르지 않는다(다시 고르려면 `--remake`). 고른 문장이 정말 핵심인지는 AI의 판단이다.
3. **번역**: "번역" 탭 → "번역 생성". 쪽 묶음마다 한 번씩 부르므로 긴 논문은 시간과 비용이 더 든다.
4. **조교**: "조교" 탭에서 묻는다. 답에도 태그가 붙는다.
5. **튜터**: "튜터" 탭 → "지도 만들기". 내가 먼저 설명하고 AI는 한 단계씩만 알려 준다.
6. **마인드맵·연관 논문**: 탭에서 본다. 연관 논문은 OpenAlex(https://openalex.org)에 제목·DOI를 물어본다.
7. **검증 노트(선택, Codex 필요)**: 터미널에서 `./paper-run read <citekey>`. PDF가 `library/papers/<citekey>.pdf`에 있어야 한다. Claude가 쓴 노트를 Codex가 원문만 보고 따로 검증한다. 수십 분 걸릴 수 있다. 기존 노트 재검증은 `./paper-run verify <노트.md>`.
8. **읽은 논문 비교·아이디어**: 논문 화면에서 "읽음으로 표시" → 위쪽 "읽은 논문 비교"에서 검증 노트와 내 글을 나란히 보고 빈틈·아이디어를 만든다. 보낼 내용을 확인한 뒤에만 나간다. 원문으로 바로 만드는 것은 "연구 아이디어".

Claude Code 안에서 `/paper-explain` 같은 스킬로 쓰려면 `./install.sh --with-skills`. 홈의 Claude Code 스킬 폴더에 새 폴더를 만든다. 설치 폴더를 옮기면 다시 만들어야 한다(옛 폴더를 지우고 다시 실행).

## 꼭 알 것

- **혼자 쓰는 컴퓨터에서만 쓴다.** 로그인이 없어서, 켜 두면 같은 컴퓨터에 로그인한 다른 계정의 프로그램도 127.0.0.1로 논문·노트를 보고 실행을 걸 수 있다. 다른 사람 계정이 함께 있는 컴퓨터나 공용 컴퓨터에서는 쓰지 않는다.
- **PDF 원문과 내가 쓴 질문·설명이 내 Claude 계정으로 나간다.** Codex 기능을 쓰면 내 Codex(ChatGPT) 계정으로도 나간다. 밖으로 보내면 안 되는 문서는 올리지 않는다.
- 논문 저작권과 이용 조건은 쓰는 사람이 지킨다.
- **비용 상한은 절대 상한이 아니다.** 다음 호출을 하기 전에 지금까지 확인된 비용으로 멈출지 정하므로, 마지막 호출이나 비용을 알 수 없는 호출(취소 등)은 막지 못한다. 구독 계정이면 사용량 한도가 닳는다.
- **기계 점검은 형식·쪽·숫자만 본다.** 조건 누락이나 해석 오류는 잡지 못한다. 중요한 문장은 원문 쪽을 열어 확인한다. "점검 통과"는 "맞다"가 아니다.

## 설정 바꾸기

`library/config/`의 파일을 고친다(설치할 때 예시에서 복사됨. 원본 예시는 `config/examples/`). UTF-8로 저장한다. 파일이 없으면 예시로 대신하지 않고 멈춘다 — 설치를 다시 실행하면 없는 것만 만든다.

| 파일 | 내용 | 언제 적용 |
|---|---|---|
| `settings.yaml` | 자료의 자리(위치 칸), 노트 사본 폴더(Obsidian Vault 안의 폴더를 절대 경로로 적으면 그곳에 내보냄), Claude·Codex 명령과 모델 이름, (선택) agy를 켜는 `agy_command` | 서버를 다시 켤 때 |
| `research.md` | 내 연구 주제(해설의 "내 연구와의 연결", 조교·아이디어) | 다음 호출부터 |
| `codebook.md` | 독해 노트의 관련도 기준·칸 | 다음 호출부터 |
| `venues.yaml` | 탑티어 학회·저널, 탐색 검색어, 관련도 낱말(예시는 정보보안 분야) | 화면 새로 고침 |
| `assistants.yaml` | 조교의 관점·모델 | 다음 질문부터 |
| `.env` | (선택) `OPENALEX_API_KEY=…`, `KCI_API_KEY=…`, `NOTION_TOKEN=…` | 서버를 다시 켤 때 |
| `curriculum.yaml` | (선택 기능) 주간 학습 커리큘럼. 있으면 주간 학습이 켜진다 | 다음 명령부터 |
| `weekly-tutor.yaml` | (선택 기능) 주간 학습의 7일 튜터 계획과 튜터 링크 주소. 있으면 월요일 안내에 계획이 들어간다 | 다음 명령부터 |
| `sources/*.yaml` | (선택 기능) 국내 수집 대상·기간. 있으면 수집이 켜진다 | 다음 명령부터 |

- 모델 이름이 틀리거나 계정에 권한이 없으면 실패 이유에 고칠 파일이 나온다. 설정 파일에 틀린 칸이 있으면 켜지지 않고 이유를 알린다.

### AI 모델·추론 강도 (웹 화면 "AI 모델 설정", `/settings`)

웹 화면 위 막대(휴대폰은 ⋯ 안)의 **AI 모델 설정**에서 기능마다 **엔진 → 모델 → 추론 강도** 순서로 고른다. 모델·강도 목록은 고른 엔진의 것이다. 저장은 `<web_dir>/settings/models.json` 하나이고(`settings.yaml`은 고치지 않는다) 서버를 다시 켜지 않아도 다음 호출부터 쓴다.

| 줄 | 기본 엔진 | Claude를 고르면 | Codex를 고르면 |
|---|---|---|---|
| 해설·번역·정밀 독해·재검증 작성(spin 검토 포함) | Claude | `opus`·`sonnet`·`haiku`·`fable`, 강도 기본·`low`~`xhigh`·`max` | `gpt-6.1-sol`·`gpt-6.2-sol`·`gpt-6.2-astra`·`gpt-6-luna`, 강도 `low`~`xhigh` |
| 정밀 독해·재검증 검증 | Codex | `opus`·`sonnet`·`haiku`, 강도 기본·`low`~`xhigh`(`fable`·`max` 없음. 도구 없이, 원문 쪽은 프롬프트에) | 위와 같음 |
| 튜터·아이디어(연구 아이디어 + 읽은 논문 빈틈) | Claude | `opus`·`sonnet`·`haiku`, 강도 기본·`low`~`high` | 위와 같음(강도 "기본값 따름" = `medium`) |
| 튜터 표본 검증 | Codex | `opus`·`sonnet`·`haiku`, 강도 기본·`low`~`high` | 위와 같음 |

- **agy(Gemini)를 켜면**(아래 절, 기본 꺼짐) 모든 줄에서 세 번째 엔진으로 `gemini-4-neon`·`gemini-4-carbon`·`gemini-4-hydrogen`, 강도 `low`~`high`를 고를 수 있다("기본값 따름" = `gemini-4-neon`·`medium`). 꺼져 있으면 목록에 "꺼짐"으로 보이고 고르면 저장하지 않는다(400).

- **처음엔 모든 줄이 "기본값 따름"**이고 지금과 똑같이 부른다(엔진은 작성 Claude·검증 Codex, `settings.yaml`의 모델, Claude 강도는 넘기지 않음 = CLI 기본). 바꾸고 싶은 줄만 바꾼다.
- **작성자와 검증자는 다른 엔진이어야 한다.** 짝은 튜터 ↔ 튜터 표본 검증, 정밀 독해 작성 ↔ 검증이다(agy ↔ agy도 거절, agy ↔ Claude·Codex는 된다). "기본값 따름"을 푼 뒤 같은 엔진이면(모델이 달라도) 화면이 저장하지 않고(400, 두 줄 이름과 이유), 파일을 손으로 고쳤어도 `paper_run`·튜터가 모델을 부르기 전에 거절한다(입력 오류, 비용 0). 튜터는 세션을 시작할 때 두 엔진을 고정한다.
- **Codex는 비용을 알려 주지 않는다.** 달러 상한이 있는 줄(튜터·아이디어·번역)에서 Codex를 고르면 그 줄은 "비용 미확인 · 호출 수 상한만"이다(카드에 보인다). 호출마다 토큰 수만 기록한다. **API 키로 Codex를 쓰면 실제 달러 상한이 없다**(호출 수 상한만 걸린다). 튜터 표본 검증을 Claude로 하면 1회 $1 상한(코드 값)이 붙고 튜터 비용과 함께 센다.
- **독해 검증을 Claude로 고르면** 도구 없이(`--tools ""`) 빈 작업 폴더에서 원문 쪽·노트를 프롬프트에 넣어 부르고, 응답 꼴을 기존 검사로 강제한다. 독립성 증거(도구 없음, 세션이 작성과 다름, 프롬프트 구성)는 `state.json`과 `report.md`에 남는다. 독해 작성을 Codex로 고르면 읽기 전용 샌드박스에서 글만 받으며, 명령을 하나라도 실행하면 그 단계를 멈춘다.
- **우선순위: 명시한 인자 > 이 화면 > `settings.yaml`.** 터미널·스킬(`/paper-read`·`/paper-verify`·`/paper-explain`)에서 `--claude-model`·`--claude-effort`·`--codex-model`·`--codex-effort`를 주면 그 값이 이긴다. 해설·번역은 `--engine claude|codex|agy`로 엔진을 고르고, 모델 인자만 주면 그 인자의 엔진(`--claude-*` = Claude, `--codex-*` = Codex, `--agy-model`·`--agy-effort` = agy)이다(두 엔진의 인자를 함께 주면 거절). 모델은 그 줄·엔진의 목록이나 `settings.yaml`의 `claude_model`·`codex_model` 값만 받는다(아니면 모델을 부르지 않고 거절). 이어 하기(`resume`)는 처음 run의 값을 그대로 쓴다.
- **주간 준비(목·토 22:00)는 엔진을 따르지 않는다.** 주간 준비는 커리큘럼의 `claude_model`을 `--claude-model`로 넘기므로 독해·재검증은 작성 Claude·검증 Codex로 고정되고, Claude 강도와 Codex 모델·강도는 이 화면의 독해 작성·검증 줄 값이다(독해 작성 줄에 `max`를 고르면 사람이 보지 않는 주간 준비도 `max`로 부른다). 화면에서 그 줄의 엔진을 바꿨으면 그 줄의 모델·강도는 다른 엔진 것이라 `settings.yaml` 기본값을 쓰고, 대체 경고를 실행 기록(`state.json`)과 `report.md`에 남긴다. 월요일 안내 글(산문)은 이 화면을 읽지 않는다.
- **`fable`·`max`는 비용이 크다.** 해설·번역·정밀 독해 작성 줄에만 있다. Fable은 Opus의 약 2배 단가다. 번역은 run 확인 비용 $10에서 멈출 수 있고, 정밀 독해·해설은 달러 상한이 없다. 비용 상한 값은 이 화면으로 바뀌지 않는다.
- 실행 파일이 없는 엔진(`settings.yaml`의 `claude_command`·`codex_command`·`agy_command`가 PATH에 없음)과 꺼진 agy(`agy_command`가 빈 칸)는 고를 수 없다(저장 400, 파일을 손으로 고쳤어도 `paper_run`이 모델을 부르기 전에 거절). 조교는 `assistants.yaml` 값을 쓰고 이 화면에는 읽기 전용으로만 보인다.
- 파일이 깨졌으면(JSON 아님·형식 다름·64 KiB 초과·링크) 그 파일은 쓰지 않고 모든 줄을 기본값으로 부르며, 한 칸만 목록 밖이면 그 칸만 기본값이다. 어느 쪽이든 화면·터미널 표준 오류에 한 줄로 알리고 실행 기록(`state.json`의 `models.*.source`·`model_warnings`)과 독해 보고서(`report.md`)에 남는다. 화면은 깨진 파일을 덮어쓰지 않는다(고치거나 옮기면 다시 저장된다). 웹의 해설·번역 작업 줄, 아이디어·읽은 논문 결과, 튜터 화면에도 그 경고 문장이 보인다. 엔진 칸이 없는 이전 판(1판) 파일은 모든 줄을 기본 엔진으로 읽고, 화면에서 저장하면 2판으로 쓴다. 이전 판 프로그램은 2판 파일을 "형식이 다름"으로 보고 모든 줄을 기본값으로 부른다.
- 웹의 해설·번역은 작업을 줄에 넣을 때 그 서버의 화면 값을 고정해, 고른 칸만 `--engine`·`--claude-*`·`--codex-*`·`--agy-*`로 넘긴다(실행 기록의 출처는 `page`). `data_dir`을 바꾼 시험 인스턴스도 그 폴더의 화면 값이 이렇게 적용된다. 다만 "기본값 따름" 칸은 넘기지 않으므로 paper_run이 실제 `<web_dir>/settings/models.json`의 그 칸을 읽는다.
- 환경변수 `CLAUDE_CODE_EFFORT_LEVEL`을 두었으면 화면의 Claude 강도보다 먼저 쓰일 수 있다(`./paper-run doctor`와 화면이 알린다).
- 상한(하루 호출 수·비용, 파일 크기, 시간)은 설정 파일로 올릴 수 없게 했다. 바꾸려면 `paper-workspace/app/config.py`의 `Settings`(조교 `ask_*`, 아이디어 `ideas_*`, 튜터 `tutor_*`)와 `paper-pipeline/scripts/paper_run.py`의 `TRANSLATE_LIMITS`·`ASK_LIMITS`·`TUTOR_OPS`(튜터 표본 검증을 Claude로 할 때의 1회 상한 `TUTOR_OPS["verify"]["budget_usd"]` = $1 포함)·`KEYPOINTS_BUDGET_USD`(핵심 표시를 Claude로 고를 때의 1회 상한 $0.5)·`KEYPOINTS_TIMEOUT`(핵심 표시 호출 1회 600초)를 고치고 서버를 다시 켠다.

### agy(Gemini) (선택, 기본 꺼짐)

Antigravity CLI(`agy`, 시험한 판 1.5.30)로 Gemini 모델을 7줄 어디에나 고를 수 있다. **기본은 꺼짐**이고, 꺼져 있으면 agy를 실행하지 않으며 지금과 똑같이 동작한다. macOS·Linux에서 쓴다.

- **켜기 전에 학습 사용을 끈다.** 개인 Google 계정(무료·Plus·Pro·Ultra)은 기본으로 대화(Interactions)를 Google이 제품·모델 개선에 쓰고 사람이 볼 수 있다. 끄는 곳은 Antigravity 설정 → Account → Enable Telemetry다(끈 뒤에도 서비스 제공에는 쓰인다). 업무 계정은 늘 꺼져 있다. 이 프로그램은 계정 설정을 확인할 수 없다. 약관은 기밀 정보를 보내지 말라고 한다.
- **켜는 법**: `library/config/settings.yaml`에 `settings_version: 3`과 `agy_command: "agy"`(또는 절대 경로)를 적고 서버를 다시 켠 뒤 `./paper-run doctor`로 판·옵션·로그인·모델·거부 규칙·크레딧 설정을 확인한다.
- **격리는 Claude·Codex보다 약하다.** agy에는 도구를 0개로 끄는 스위치가 없다. 그래서 겹으로 막는다.
  - 매 호출에 세션 설정 파일(저장되지 않음)로 파일 읽기·쓰기·URL 읽기·URL 실행·명령·MCP를 모두 거부하고 `toolPermission: strict`와 AI 크레딧(유료 초과 사용) 끔을 건다.
  - 매 호출의 임시 작업 폴더에 모든 도구를 거부하는 훅을 둔다: `.agents/hooks.json`의 `paper-deny-all`(PreToolUse, matcher `*`, `deny.sh`가 늘 deny)과 표식 훅 `paper-alive`(PreInvocation, `alive.sh`). 스크립트는 훅 입력(프롬프트 전문이 든다)을 읽어 버리고 고정 낱말 한 줄만 기록한다. 규칙에 없는 도구(웹 검색 등)도 이 훅이 실행 전에 막는다(1.5.30 실제 시험). 이 훅은 그 작업 폴더에서만 실리고 사용자 Antigravity 설정·신뢰 설정은 바꾸지 않는다.
  - 모델을 부르기 전에 스크립트를 따로 한 번씩 돌려 보고, `/permissions`로 거부 규칙이, `/hooks`로 우리 두 훅이 쓴 그대로 실렸는지 본다(쿼터를 쓰지 않는다. 이 확인이 모델 턴이 되면 그 대화를 지우고 멈춘다). `/hooks`의 사람용 글에는 전역 훅 명령이 들어 있어 기록하지 않는다(다른 훅은 개수만).
  - 호출 뒤에는 표식 기록(1줄 이상), deny 기록 줄 수 = 훅이 거부한 도구 단계 수, 작업 폴더에 우리 파일만 있는지와 출력 사건을 본다. 도구 단계는 모두 "거부로 끝남"(훅 거부 글이나 거부 규칙 글)일 때만 받는다. 이때는 답을 받고 거부된 시도 수·이름을 기록과 보고서 사용량 줄에 남긴다(실행된 도구 없음). 실행된 도구·끝나지 않은 도구·모르는 사건·거부된 동작·stderr 경고가 하나라도 있으면 답을 쓰지 않고 멈춘다(작성 줄 `tool_used`, 검증 줄 `independence`). 프롬프트는 git 밖 임시 폴더에서 stdin으로 넘긴다.
  - **남는 위험(받아들임)**: agy의 훅은 스크립트 실행 오류·시간 초과(20초) 때 막지 않고 통과시킨다(fail-open). 그 사이 거부 규칙에 없는 도구(웹 검색 등)가 실행되면 질의는 이미 나간 뒤이고, 이 프로그램은 표식·deny 기록·감사로 그 호출의 답을 쓰지 않을 뿐이다. 사전 확인은 그 가능성을 줄이지만 없애지 못한다.
- **답한 모델은 확인되지 않는다.** agy 출력에는 요청한 모델만 있고 실제로 답한 모델 칸이 없다. agy로 검증한 문헌노트는 `verified`로 남되 노트·보고서에 "검증 엔진 Gemini(agy), 거부 규칙·감사, 모델 미확인"이 붙는다.
- **입력 상한**: agy는 메시지 글 175,104바이트(UTF-8, 한글 약 58,000자) 상한이다. 넘으면 부르지 않고 `input`으로 거절한다(agy 1.5.30은 긴 입력을 알리지 않고 끝을 자른다). 튜터·아이디어(읽은 논문의 빈틈·아이디어 포함)는 넣을 원문·내 글만으로 넘으면 해설·번역 읽기와 프롬프트 조립 전에 같은 셈으로 미리 `limit_exceeded`로 거절하고(호출 수에 넣지 않음), 읽은 논문은 보낼 내 글·빈틈만으로 넘으면 작업을 만들지 않는다. 설정 화면의 agy 선택지에 이 상한이 보인다. 조교(묻기)는 agy를 고를 수 없다(`assistants.yaml`의 엔진은 claude·codex).
- **비용**: agy는 금액을 알려 주지 않는다. Codex처럼 "비용 미확인 · 호출 수 상한만"이고 토큰 수만 기록한다. 쿼터는 계정 전체(5시간마다 채워지고 주 상한이 있음)라 다른 agy 사용과 나눠 쓴다. 한도에 걸리면 `usage_limit`로 멈춘다(남은 양은 `agy usage`).
- **대화 기록**: agy는 대화를 `~/.gemini/antigravity-cli/` 아래에 남긴다. 이 프로그램은 호출마다 그 대화를 ID로 지운다(`agy --log-file <임시 폴더>/… conversations clean --yes <ID>`). 시간 초과·취소(Ctrl+C)로 끝나도 그때까지 받은 출력의 대화 ID로 지우고, 정리 결과는 실행 기록의 `…-agy-conversation.json`에 남는다(doctor는 화면에 알린다).
  - 지워지는 것: 대화 목록 항목과 `conversations/<ID>.db`, 그리고 대화를 지웠을 때만 이 프로그램이 따로 지우는 `brain/<ID>` 폴더. agy 실행 로그는 판 확인(`--version`)까지 모두 `--log-file`로 끝나면 지워지는 임시 폴더에 둔다.
  - 남는 것: `implicit/`의 파일(어느 대화 것인지 이름으로 알 수 없어 지우지 않는다). 모델 턴이 없는 실행(사전 확인·doctor의 슬래시 명령)도 `implicit/`에 작은 파일(수백 바이트)을 1~2개 남긴다(1.5.25 관찰, 용도는 확인하지 못함). 이 프로그램은 지우지 않는다. 다만 agy가 스스로 돌려 쓴다: 새 작업 폴더의 첫 agy 실행마다 1개가 생기고, 100개에 닿은 뒤에는 가장 오래된 1개를 agy가 지웠다(1.5.30 관찰, 문서 근거 없음). 이 프로그램은 호출마다 새 임시 폴더를 쓰므로 agy 호출 1번마다 기존 `implicit/` 파일이 1개씩 사라질 수 있다. 남겨 두려면 따로 옮겨 둔다. 그 밖에 `cache/last_conversations.json`의 변경(턴이 있을 때), `conversation_summaries.db`의 시각 변경. agy는 대화 제목을 프롬프트 첫머리로 만들므로, 대화를 지운 뒤에도 그 요약·캐시(`conversation_summaries.db`·`cache/last_conversations.json`)에 프롬프트 첫머리가 남을 수 있다(이 프로그램은 그 파일의 내용을 열어 확인하지 않았다).
  - 지우지 못하면 실행 기록에 `cleaned: false`와 이유를, brain은 `지움`·`없음`·`실패`·`건너뜀`·`안 함`을 남기고 계속한다. brain 폴더는 확인한 뿌리 폴더를 열어 둔 채 그 안에서만 지우고, 뿌리가 도중에 바뀌면 `실패`로 남긴다. 이렇게 지울 수 없는 OS에서는 지우지 않고 `건너뜀`으로 남긴다. Linux의 `brain` 자리는 확인하지 못했다(그 자리에 폴더가 없으면 지우지 않고 `실패`로 남긴다).
  - Google 계정 쪽 기록은 지워지지 않는다(계정 화면에서 따로 지운다).
- **알아 둘 것**: 사용자 전역 설정의 훅은 매 호출에 실행되고 같은 훅 입력(프롬프트 전문)을 받는다(`doctor`가 개수를 보인다). `doctor`는 임시 폴더에 같은 훅 파일을 써 두고 `/hooks`에 실리는지도 본다. agy는 실행할 때 사용자 `settings.json`을 정규화해 다시 쓸 수 있다. 자동 업데이트는 이 프로그램이 부를 때만 끈다(`AGY_CLI_DISABLE_AUTO_UPDATE=true`). 판이 시험한 판과 다르면 `doctor`와 독해 보고서가 알리지만 실행은 막지 않는다(출력 꼴이 바뀌면 감사가 실패로 잡는다). 주간 준비는 agy를 따르지 않는다.
- 공식 안내: https://antigravity.google/docs/cli/headless/ , https://antigravity.google/docs/settings/?tab=cli , https://antigravity.google/docs/cli/conversations/ , https://antigravity.google/terms (5절 Interactions, 6절 헤드리스 호출) (확인일 2026.12.07.). 각 서비스의 약관과 한도는 사용자가 확인한다.

### 자료의 자리 (settings.yaml 위치 칸)

```yaml
settings_version: 3
papers_dir: ""     # 원본 PDF. 비우면 <자료 폴더>/papers
records_dir: ""    # 실행 기록·등록부. 비우면 <자료 폴더>/records
results_dir: ""    # 결과 노트(runs/는 손으로 고치지 않는다). 비우면 <자료 폴더>/results
web_dir: ""        # 웹 화면의 상태. 비우면 <자료 폴더>/web
notes_dir: ""      # 사람이 읽고 쓰는 사본. 비우면 <자료 폴더>/notes
```

- 값은 **이미 있는 폴더의 절대 경로**(`~` 허용)다. 상대 경로·없는 폴더·링크(바로 가기 폴더)·설치 폴더 안의 일반 폴더(기록이 git에 들어갈 수 있다)는 거절하고, `records_dir`·`results_dir`·`web_dir`가 같거나 한쪽이 다른 쪽 안이면 멈춘다. 멈출 때 파일·칸·고칠 예가 나온다. 조용히 기본 자리로 바꾸지 않는다.
- 실행 기록에는 쓸 때의 절대 경로가 들어 있다. 결과 노트는 그 경로 대신 run 폴더 이름으로 **지금** `results_dir`의 `runs/` 아래에서 찾으므로, `results_dir`를 바꾸면 `runs/`와 바로 아래 검증 노트(`<citekey>.md`)도 함께 옮긴다(옮기지 않으면 옛 run의 이어 하기·해시 확인이 실패하고, 해설·번역 참고는 경고와 함께 빠지며, 내보내기는 거절되고 주간 근거가 빠진다. 옛 자리를 따로 찾아 읽지 않는다). PDF와 `verify` 입력 노트는 기록에 적힌 자리 그대로 확인하므로, 그 자리가 바뀌면 "이어 하기"가 실패한다. 옮기지 않고 설정에 지금 자리를 적는 것이 가장 안전하다.
- **판 번호**: 새 판의 코드를 받아도 옛 설정 파일은 그대로 쓸 수 있다(새 칸은 비어 있는 것으로 보고 서버 첫 줄과 `doctor`에 한 번 알린다. 파일은 고치지 않는다). 설정이 코드보다 새 판이면 멈추고 코드를 새로 받으라고 알린다.

### LAN 모드 (macOS, 집 네트워크에서)

같은 Wi-Fi의 휴대폰에서 보려면 `./run.sh --set-password`로 비밀번호를 정하고 `./run.sh --lan`으로 켠다. 127.0.0.1과 이 컴퓨터의 사설 주소 하나에만 열리고 로그인해야 한다. 암호화되지 않은 HTTP라 같은 Wi-Fi에서 엿볼 수 있으므로 **믿는 집 네트워크에서만** 쓴다. 인터넷에 열기(포트 포워딩, Tailscale Funnel, 터널)는 하지 않는다. Tailscale이 켜져 있으면 그 주소로도 열린다. macOS 방화벽이 Python 수신을 물으면 허용해야 다른 기기에서 열린다. 이 모드는 macOS에서 켠다.

### KCI (선택)

국내 논문 조회는 KCI Open API 인증키를 `library/config/.env`에 `KCI_API_KEY=…`로 넣었을 때만 켜진다. 키가 없어 실제 응답은 확인하지 못했다.

## 선택 기능 (기본 꺼짐)

설정 파일을 두면 켜지고, 없으면 아무것도 읽거나 쓰지 않는다. 켰는지는 `./paper-run doctor`가 보여 준다.

- **주간 논문 학습**(macOS·Linux): `config/examples/curriculum.yaml`을 `library/config/curriculum.yaml`로 복사해 고친다 → `./paper-run weekly status`로 확인 → `./paper-run weekly prepare`(다음 논문을 미리 독해·검증, Codex 필요) → 월요일에 `./paper-run weekly guide`(이번 주 안내를 노트 폴더의 `weekly/`, 또는 커리큘럼 `guide_dir`에 새 파일로). 저장된 안내 점검 `./paper-run weekly check "<안내.md>"`. 7절(나의 정리·질문)은 직접 쓴다.
  - 정기 실행은 직접 등록한다(자동으로 서비스를 만들지 않는다). cron 예: `0 22 * * 4,6 cd "<설치 폴더>" && ./paper-run weekly precheck prepare && ./paper-run weekly prepare >> weekly.log 2>&1`, `0 7 * * 1 cd "<설치 폴더>" && ./paper-run weekly precheck guide && ./paper-run weekly guide >> weekly.log 2>&1`. macOS에서는 launchd를 써도 된다.
  - 7일 튜터 계획(선택): `config/examples/weekly-tutor.yaml`을 `library/config/weekly-tutor.yaml`로 복사하면 월요일 안내에 하루 한 단계씩의 튜터 계획(1일 지도·2~4일 설명·5~6일 질문·7일 한 장 노트)과 튜터 탭 링크가 들어가고, `./paper-run weekly status`에 주차마다 진행(`tutor`)이 보인다. 모델을 부르지 않고 아무것도 쓰지 않는다(튜터 호출 비용은 튜터 상한 그대로). 링크는 웹 화면이 켜져 있을 때만 열린다.
  - Notion 사본(선택): 커리큘럼에 `notion:` 블록(데이터베이스 ID)을 두고 `library/config/.env`에 `NOTION_TOKEN=…`을 넣으면 안내의 AI 결과 절을 Notion에 올린다. 안내 본문이 Notion으로 나간다.
- **국내 수집**: `config/examples/sources/example.yaml`을 `library/config/sources/<이름>.yaml`로 복사해 대상·기간을 고친다. 순서는 `paper-pipeline/scripts/README-scripts.md` "수집 순서". 등록부를 다시 만드는 명령이 있어 먼저 `--dry-run`으로 본다.

## 갱신·삭제

- **갱신(git)**: 서버를 끈 뒤 `git pull` → `./install.sh` → `./paper-run doctor`. `library/`는 git에 들어가지 않아 그대로다.
- **`git clean -x` 계열(`-fdx` 등)·저장소를 지우고 다시 받기 전에** `library/`를 저장소 밖으로 먼저 복사한다. `library/`는 git에서 빠져 있어 이런 명령 한 번에 논문·기록·결과 노트·설정이 함께 지워진다.
- **갱신(zip)**: 새 zip을 다른 폴더에 풀고, 옛 폴더의 `library`를 새 폴더로 옮긴 뒤 설치를 다시 실행한다(위 "옮기면" 참고). 자료를 처음부터 따로 두려면 `PAPER_STUDY_LIBRARY`나 위치 칸을 쓴다.
- **삭제**: 폴더를 지우면 된다. **`library/`에 논문·노트·기록이 있으니 먼저 따로 보관한다.** 스킬을 연결했으면 홈의 Claude Code 스킬 폴더에서 `paper-read`·`paper-verify`·`paper-explain`도 지운다. Claude Code·Python은 각자의 방법으로 지운다.

## 자주 나는 문제

| 증상 | 할 일 |
|---|---|
| 무엇이 문제인지 모르겠음 | `./paper-run doctor`(모델을 부르지 않는다)의 '문제' 줄을 본다 |
| `no such file or directory: ./install.sh`(또는 `./run.sh`·`./paper-run`) | 터미널이 설치 폴더 밖에 있다. `cd `를 치고 폴더를 끌어다 놓은 뒤 Enter, `ls`로 `install.sh`가 보이는지 확인한다(위 "받기") |
| `permission denied: ./install.sh`(또는 `./run.sh`·`./paper-run`) | 그 폴더에서 `chmod +x install.sh run.sh paper-run`을 실행한 뒤 다시 한다 |
| `command not found: python3.14`·`command not found: claude` | 아직 설치하지 않았거나 설치 전에 연 터미널이다. 설치한 뒤 **새 터미널 창**에서 `python3.14 --version`·`claude --version`을 확인한다 |
| `Python 3.14를 찾지 못했습니다`, `python3 --version`이 3.14가 아님(3.15 등) | 설치 프로그램은 `python3.14`를 먼저 찾으므로 다른 판이 함께 있어도 된다. 위 "준비물"의 3.14 페이지에서 3.14를 설치한다. 다른 곳에 있으면 `PYTHON=/경로/python3.14 ./install.sh` |
| `설정 파일 …: …` | 나온 칸을 고친다(위 "자료의 자리"). 위치 칸은 이미 있는 폴더의 절대 경로여야 한다 |
| `이 Linux에 맞는 PDF 부품(PyMuPDF)이 없습니다` | glibc 2.28 이상의 x86_64·aarch64 배포판에서 설치한다 |
| `부품을 받지 못했습니다` | 인터넷과 pypi.org 접속을 확인하고 다시 실행한다 |
| `cli_missing` | Claude Code(또는 Codex)를 찾지 못함. 설치하고 **새 터미널**에서 `claude --version`을 확인한 뒤 다시 켠다. 다른 곳에 있으면 `settings.yaml`에 절대 경로를 적는다 |
| `not_logged_in` | 터미널에서 `claude`(또는 `codex`)를 실행해 로그인한다. Claude는 로그인이 끝나면 Control+C를 두 번 눌러 끝내고, 줄 끝에 `%`가 보이면 다음으로 간다 |
| `model_unavailable` | 웹 화면 "AI 모델 설정"에서 그 줄을 다른 모델이나 "기본값 따름"으로 바꾸거나, 계정에서 쓸 수 있는 모델 이름으로 `settings.yaml`(조교는 `assistants.yaml`)을 바꾼다 |
| `링크(바로 가기 폴더·정션)라 쓰지 않는다` | 나온 자리를 진짜 폴더·파일로 바꾸거나 새 폴더에 다시 설치한다 |
| `.venv 폴더 안에 열어 볼 수 없는 폴더가 있어 … 확인하지 못했습니다`(`could not be checked`) | `.venv` 안 폴더의 권한이 바뀌었거나 백신이 막고 있다. 새 폴더에 다시 받거나 압축을 풀고 설치한다 |
| `usage_limit` | 사용량 한도다. 풀린 뒤 다시 한다. 다른 모델로 자동으로 바꾸지 않는다 |
| `check_failed` | 기계 점검에 두 번 걸렸다. 다시 만들면 통과할 수도 있다 |
| 스캔본이라고 거절 | 쪽마다 글자가 평균 100자 미만인 PDF다. 글자 인식(OCR)을 거친 PDF로 바꿔 올린다 |
| `포트 8765을(를) 열 수 없습니다` | 이미 켜 둔 창이 있는지 본다. 아니면 `--port 8766` |
| 번역이 "실행 중"에서 멈춤(강제로 끈 뒤) | 화면에서는 이어 할 수 없다. `./paper-run resume <run-id>` 또는 새로 만든다 |

### 작업 기록이 깨졌을 때

`library/web/jobs/jobs.json`을 읽지 못하면 원본을 `jobs.json.broken-<시각>`으로 남기고 빈 목록으로 시작한다. 논문·해설은 그대로다.

### 다음 작업 보류가 풀리지 않을 때

취소한 작업의 하위 프로그램이 끝났는지 확인하지 못하면 다음 작업을 시작하지 않는다. 화면에 남은 프로세스 번호가 나오면 그것이 끝났는지 보고, 끝났으면 서버를 다시 켠다.

그래도 막히면 설치 폴더의 `support-log.txt`를 열어 본다. 시각, 단계 이름, 정해 둔 코드(뜻은 `setup/support_log.py`의 `CODES`), 판 번호, 종료 코드, 고정 목록의 부품 이름·판만 들어 있다. 하위 프로그램이 찍은 글·예외 글·경로·파일 이름·주소·환경변수는 적지 않고 화면에만 보인다. 이 파일은 어디로도 자동 전송되지 않는다.

## 구조

그림으로 보는 구성과 처리 흐름은 [구성도](architecture.md)에 있다.

| 폴더 | 내용 |
|---|---|
| `paper-workspace/` | 웹 화면(Flask). 실행기를 하위 프로세스로만 부른다 |
| `paper-pipeline/` | 실행기(`scripts/paper_run.py`), 지시문(`config/prompts/`), 스킬 |
| `config/` | 위치(`paper_paths.py`)·설정(`paper_settings.py`)·운영체제 차이(`paper_os.py`)를 정하는 한 곳, 설정 예시 |
| `setup/` | 설치·켜기 스크립트 |
| `tools/` | 개발 도구: 개인 정보 검사(`privacy_scan.py`), 전환 전후 대조(`snapshot_check.py`) |
| `.github/workflows/` | GitHub Actions 시험(Linux) |
| `library/` | 내 자료: `papers` PDF, `results` 결과 노트(손으로 고치지 않음), `notes` 사람이 읽고 쓰는 사본, `records` 실행 기록, `web` 화면 상태·업로드, `config` 설정 |

### 업무별로 보면

실행은 대부분 `paper-pipeline/scripts/paper_run.py`의 하위 명령(`./paper-run <명령>`)이고 웹 화면은 그것을 하위 프로세스로 부른다(주간 학습은 `weekly_paper.py`가 따로 받고, 국내 수집은 스크립트를 직접 실행한다). 지시문은 `paper-pipeline/config/prompts/`, 설정 파일(`research.md`·`codebook.md`·`*.yaml`·`.env`)은 `library/config/`에 있고, 자료 위치는 `settings.yaml`의 위치 칸 이름(`<papers_dir>`·`<records_dir>`·`<results_dir>`·`<web_dir>`·`<notes_dir>`)으로 적었다.

| 업무 | 쓰는 곳(화면·명령·스킬) | 웹 모듈 (`paper-workspace/app`) | 실행기 (`paper-pipeline/scripts`) | 지시문·설정 | 상태·결과가 쌓이는 곳 |
|---|---|---|---|---|---|
| 해설 | 목록의 "해설 생성", 해설 탭, `explain`·`export`·`keypoints`, 스킬 `paper-explain` | `jobs.py`·`keypoints.py`·`notes.py` | `explain_check.py`·`explain_export.py`, 핵심 표시 번호 규칙 `config/paper_keypoints.py` | `explain.md`·`keypoints.md`, `research.md` | `<records_dir>/runs/`, `<results_dir>/runs/`, `<notes_dir>`의 해설 사본, `<records_dir>/exports/vault-export.jsonl`, 핵심 표시 `<records_dir>/keypoints/` |
| 번역 | 번역 탭, `translate`·`resume` | `jobs.py` | `translate_segment.py`·`translate_check.py` | `translate.md`·`translate-glossary.md` | `<records_dir>/runs/`, `<results_dir>/runs/` |
| 조교 | 조교 탭, `ask` | `assistant.py` | `ask_check.py` | `ask.md`, `assistants.yaml`, `research.md` | `<web_dir>/assistant/` |
| 튜터 | 튜터 탭, `tutor`·`tutor-export` | `tutor.py` | `tutor_check.py`·`tutor_export.py` | `tutor.md` | `<web_dir>/tutor/`, `<notes_dir>`의 한 장 노트, `<records_dir>/exports/tutor-export.jsonl` |
| 연구 아이디어·읽은 논문 비교 | "연구 아이디어"(`/ideas`)·"읽은 논문 비교"(`/reading`) 화면, `ideas`·`reading` | `ideas.py`·`readideas.py`·`reading.py`·`readmarks.py` | `ideas_check.py`·`reading_check.py`·`reading_notes.py` | `ideas.md`·`reading.md`, `research.md` | `<web_dir>/ideas/`, `<web_dir>/reading/` |
| 정밀 독해·재검증(검증 노트) | `read`·`verify`, 스킬 `paper-read`·`paper-verify` | - | `pass1_pages.py`·`check_quotes.py`·`lint_notes.py` | `pass1.md`·`pass2-reader.md`·`verifier.md`·`verifier-extract.schema.json`·`verifier-compare.schema.json`·`spin-check.md`·`spin-recheck.md`, `paper-pipeline/config/templates/literature-note.md`, `codebook.md` | `<records_dir>/runs/`, `<results_dir>/runs/` |
| 마인드맵 | 마인드맵 탭, `mindmap`·`mindmap-export` | `mindmap.py` | `mindmap.py` | - | `<notes_dir>`의 Canvas 파일, `<records_dir>/exports/mindmap-export.jsonl` |
| 연관 논문 | 연관 논문 탭 | `related.py`·`openalex.py`·`kci.py` | - | `venues.yaml`, `.env` | `<web_dir>/related/` |
| 논문 등록·PDF·citekey | PDF 올리기, 연관 논문 탭의 관심 논문 추가, `register`·`citekey` | `citekeys.py`·`jobs.py`·`catalog.py` | `register_paper.py`·`resolve_meta.py`·`fetch_pdf.py`·`citekey_suggest.py` | - | `<papers_dir>`, `<records_dir>/registry.json`, `<web_dir>/uploads/` |
| 주간 학습(선택) | `./paper-run weekly …` | `config.py`·`reading.py`(안내 읽기) | `weekly_paper.py`·`weekly_tutor.py`·`notion_sync.py` | `guide.md`, `curriculum.yaml`, `weekly-tutor.yaml`, `research.md`, `.env` | `<records_dir>/weekly/`, 안내 폴더(`<notes_dir>/weekly/` 또는 커리큘럼 `guide_dir`) |
| 국내 수집(선택) | `README-scripts.md` "수집 순서"의 명령 | - | `sources/lab_pages.py`·`resolve_meta.py`·`merge_pass1.py`·`sync_notes.py`·`fetch_pdf.py` | `sources/*.yaml` | `<records_dir>/_collect/`, `<records_dir>/registry.json`, `<papers_dir>` |
| AI 모델 설정 | "AI 모델 설정" 화면(`/settings`) | `modelprefs.py` | `paper_run.py`가 읽는다 · agy 호출은 `agy_cli.py`(도구 거부 훅·사전 확인·출력 감사) | `config/paper_models.py`, `settings.yaml` | `<web_dir>/settings/models.json` |
| 공통(작업 줄·목록·로그인·위치) | 첫 화면 목록, LAN 로그인, `status`·`resume`·`doctor` | `server.py`·`jobs.py`·`catalog.py`·`notes.py`·`proctree.py`·`lan.py`·`config.py` | `paper_run.py`·`common.py`·`extract_pdf.py`·`doctor.py`·`bash_gate.py`·`agy_cli.py` | `config/paper_paths.py`·`paper_settings.py`·`paper_os.py`, `settings.yaml` | `<web_dir>/jobs/`, `<web_dir>/lan/` |

시험: 설치한 뒤 `cd paper-pipeline && ../.venv/bin/python -B -m unittest discover -s tests -t tests`, `cd paper-workspace && ../.venv/bin/python -B -m unittest discover -s tests`. 자료 폴더를 임시 폴더로 바꾸고 모델을 부르지 않는다. GitHub Actions(`.github/workflows/test.yml`)가 Linux에서 같은 시험을 돈다.

개발할 때: AI 세션 규칙은 `AGENTS.md`(이 컴퓨터만의 규칙은 git 밖 `library/config/AGENTS.local.md`). 커밋·배포 전에 `.venv/bin/python tools/privacy_scan.py`로 개인 정보가 git에 들어가지 않았는지 본다(0건이어야 한다. 이 컴퓨터만의 낱말은 `library/config/privacy-terms.txt`에 한 줄씩). 배포 zip은 `tools/privacy_scan.py zip <파일.zip>`으로 보며, 맨 위에 폴더 하나만 있는 꼴(`git archive --format=zip --prefix=paper-study/`)만 받는다. 맨 위에 파일·폴더가 둘 이상인 zip(체크섬 파일·`__MACOSX` 동봉, 최상위 폴더 없음)은 검사 불완전(종료 2)으로 거절하니 그런 zip은 다시 만들어 검사한다.

## 라이선스

Copyright (C) 2026 paper-study 작성자 (paper-study authors). **AGPL-3.0-only**([`LICENSE`](../LICENSE) 전문, 표시는 [`COPYRIGHT`](../COPYRIGHT)). 보증이 없다. **받은 zip에 이 판의 소스가 모두 들어 있다**(빌드 없이 그대로 실행). 다시 나눠 줄 때는 이 폴더 전체를 `LICENSE`·`COPYRIGHT`·`THIRD_PARTY.md`와 함께 준다. 고친 판을 LAN으로 다른 사람에게 열면 그 사람에게 고친 소스를 받을 길을 알려 준다(13조). 다른 사람의 부품은 `THIRD_PARTY.md`.
