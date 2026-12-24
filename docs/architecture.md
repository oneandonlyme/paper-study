# 논문 작업공간 (paper-study) 구성도

[← README](../README.md) · [사용 설명서](manual.md) · **한국어** | [English](architecture.en.md)

이 프로그램이 어떤 부분으로 이루어져 있고, 논문 한 편이 어떻게 처리되며, 데이터가 어디에 남고 어디로 나가는지 그림으로 정리한 글입니다. 폴더 이름 수준까지만 적었고, 설치·설정은 [사용 설명서](manual.md)를 봅니다.

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/architecture-dark.svg">
  <img src="images/architecture.svg" width="640" alt="브라우저가 웹 서버(paper-workspace, 127.0.0.1:8765)에 접속하고, 웹 서버가 실행기(paper-pipeline)를 하위 프로세스로 실행한다. 웹 서버와 실행기는 자료 폴더(library/)를 읽고 쓰며, 실행기만 AI 엔진 CLI(Claude Code·Codex·agy)를 부른다. 웹 서버는 연관 논문 탭에서 OpenAlex를 조회한다.">
</picture>
</div>

## 1. 전체 구성

<details>
<summary>글로 된 도표 (mermaid)</summary>

```mermaid
flowchart LR
    B["브라우저<br>이 컴퓨터 · 선택: 같은 Wi-Fi의 휴대폰"]

    subgraph PC["내 컴퓨터"]
        W["웹 서버<br>paper-workspace<br>127.0.0.1:8765"]
        P["실행기·점검 스크립트<br>paper-pipeline"]
        L[("자료 폴더 library/<br>PDF · 결과 · 기록 · 설정")]
    end

    subgraph AI["AI 엔진 CLI · 각자 로그인한 계정"]
        C["Claude Code<br>작성 (기본)"]
        X["Codex<br>독립 검증 (선택)"]
        G["agy · Gemini<br>대체 엔진 (선택, 기본 꺼짐)"]
    end

    O["OpenAlex<br>연관 논문 탭"]

    B <--> W
    W -- "하위 프로세스로 실행" --> P
    W <--> L
    P <--> L
    P -- "프롬프트·원문" --> C
    P -- "프롬프트·원문" --> X
    P -- "프롬프트·원문" --> G
    W -- "제목 · DOI · 검색어" --> O
```

</details>

- 웹 서버는 실행기를 **하위 프로세스로만** 부릅니다. AI 엔진을 직접 부르는 것은 실행기뿐입니다.
- 실행기는 AI 서비스의 로그인·토큰을 다루지 않습니다. 이 컴퓨터에 설치·로그인된 CLI를 부를 뿐입니다.
- 켜는 조건이 있는 선택 기능(agy, 같은 Wi-Fi에서 열기, KCI, 주간 학습, Notion 사본)은 조건(설정 파일·`--lan` 옵션)을 갖추기 전까지 꺼져 있고, 꺼져 있으면 아무것도 읽거나 쓰지 않습니다. Codex 검증은 Codex를 설치·로그인해 두어야 쓸 수 있습니다.

## 2. 논문 한 편이 처리되는 흐름

해설·번역을 만드는 기본 흐름입니다. 「검증 노트」(터미널의 `./paper-run read`)를 쓰면 4단계(선택)가 붙습니다. 해설은 5단계에서 저장한 뒤 핵심 표시(아래 표의 「5 뒤」)가 이어집니다.

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/architecture-flow-dark.svg">
  <img src="images/architecture-flow.svg" width="640" alt="논문 한 편의 처리 6단계: PDF 올리기, 전처리, 작성과 기계 점검, 독립 검증(선택, 독해 노트만), 저장, 화면에서 읽기. 해설과 번역은 4단계 없이 저장으로 간다.">
</picture>
</div>

<details>
<summary>글로 된 도표 (mermaid)</summary>

```mermaid
flowchart TD
    A["1. PDF 올리기<br>자료 폴더 library/ 에 저장"] --> B["2. 전처리<br>쪽별 글 추출 · 번역은 문단 재구성"]
    B --> C["3. 작성<br>해설 또는 번역 (기본 Claude)"]
    C --> D{"기계 점검<br>형식 · 쪽 번호 · 숫자"}
    D -- "오류 있음: 오류 목록을 붙여 한 번 다시" --> C
    D -- "통과: 독해 노트" --> V["4. 독립 검증 (선택)<br>작성과 다른 엔진이 원문만 보고 대조"]
    D -- "통과: 해설·번역" --> S
    V --> S["5. 저장<br>library/ 의 결과·기록"]
    S --> R["6. 화면에서 읽기<br>p.N 을 누르면 PDF의 그 쪽으로"]
```

</details>

| 단계 | 하는 일 | 코드 위치 |
|---|---|---|
| 1 | PDF를 올리면 citekey(파일 별명)를 정하고 자료 폴더에 저장합니다. | `paper-workspace`, `paper-pipeline/scripts` |
| 2 | PDF에서 쪽별 글을 추출합니다(PDF 파일의 물리 쪽 번호 기준). 번역은 문단 단위로 다시 나눕니다. 모델을 부르지 않습니다. | `paper-pipeline/scripts` |
| 3 | 지시문과 원문을 AI 엔진에 보내 해설(8개 절과 「나의 메모」. 노트 파일에는 문장마다 `[사실-p.N]`·`[해석]`·`[배경]` 표시) 또는 번역을 받습니다. | `paper-pipeline/config/prompts` |
| 3의 점검 | 코드가 형식·태그·쪽 번호·숫자를 확인합니다. 모델을 쓰지 않습니다. 걸리면 오류 목록과 함께 한 번 다시 받고, 그래도 걸리면 저장하지 않고 멈춥니다. 의미 오류까지 잡지는 못합니다. | `paper-pipeline/scripts` (`*_check.py`) |
| 4 | 독해 노트는 다른 엔진이 원문만 보고 먼저 추출한 뒤 노트와 대조합니다. 불일치만 다시 읽고(최대 2회) 다시 검증합니다. 해설·번역에는 없는 단계입니다. 작성과 검증을 같은 엔진으로 고를 수 없습니다. | `paper-pipeline/scripts`, `config/paper_models.py` |
| 5 | 점검을 통과한 결과를 저장합니다. 결과 노트의 `runs/`는 해시로 고정돼 사람도 고치지 않습니다. | `library/results`, `library/records` |
| 5 뒤 (해설만) | 점검을 통과한 해설에서 AI가 「핵심 요약」 5칸과 본문 핵심 문장의 **번호만** 고릅니다. 1회 부르고, 답의 형식이 틀리면 1회 더 부릅니다. 고른 번호는 코드가 확인하고 따로 저장하며, 화면의 글은 해설 그대로입니다. 이 단계가 실패해도 해설은 그대로 남습니다. | `paper-pipeline/scripts`(`keypoints`), `config/paper_keypoints.py`, `paper-pipeline/config/prompts/keypoints.md` |
| 6 | 브라우저에서 PDF(PDF.js)와 해설·번역을 나란히 봅니다. 해설 탭은 사실 문장 끝에 쪽 표시 `p.N`을, 해석·배경 문장에 「AI 해석」·「배경」을 붙이고, 맨 위에 「핵심 요약」을 보입니다. `p.N`을 누르면 PDF가 그 쪽으로 가고, 번역은 PDF를 같은 쪽으로 따라가게 할 수 있습니다. | `paper-workspace/app/static` |

## 3. 부분별 역할

| 부분 | 역할 | 폴더 |
|---|---|---|
| 웹 화면·서버 | 목록, PDF와 해설·번역·조교·튜터·마인드맵·연관 논문 화면, 작업 줄(한 번에 1개), 모델 설정 화면. 기본은 127.0.0.1 전용, `--lan`일 때만 같은 Wi-Fi에 열고 로그인 | `paper-workspace/` |
| 실행기 | `./paper-run`의 하위 명령(해설·번역·독해·검증·조교 등). 지시문을 채워 AI 엔진을 부르고, 점검하고, 저장 | `paper-pipeline/scripts/` |
| 지시문·틀 | 작업별 지시문, 검증 응답 형식, 문헌노트 틀 | `paper-pipeline/config/` |
| Claude Code 스킬(선택) | `/paper-explain`·`/paper-read`·`/paper-verify`. `./install.sh --with-skills`로 홈에 복사 | `paper-pipeline/skills/` |
| 공통 설정 코드 | 폴더 위치, 설정 판, 운영체제 차이, 모델 허용 목록을 한 곳에서 정함 | `config/` |
| 설치·켜기 | `install.sh`·`run.sh`의 실제 처리 | `setup/` |
| 개발 도구 | 개인 정보 검사, 시험 | `tools/`, `.github/workflows/` |
| 자료 폴더 | 내 PDF·결과·기록·설정(git에 들어가지 않음) | `library/` |

AI 엔진은 이 프로그램의 일부가 아니라 각자 설치·로그인하는 외부 프로그램입니다. 기본은 Claude Code이고, 독해 검증과 튜터 표본 검증의 기본은 Codex입니다. 웹 화면의 「AI 모델 설정」에서 줄마다 엔진·모델·강도를 고를 수 있으며, agy(Gemini)는 `settings.yaml`에서 켠 뒤에만 고를 수 있습니다.

## 4. 데이터는 어디에 남고, 무엇이 나가나

| 구분 | 내용 |
|---|---|
| **이 컴퓨터에 남는 것** | 원본 PDF, 실행 기록·등록부, 결과 노트, 화면 상태(작업·대화·튜터·아이디어·읽음), 사람이 읽는 사본. 모두 자료 폴더(`library/`, 위치는 `settings.yaml`에서 바꿀 수 있음) 아래이고 git에 들어가지 않습니다 |
| **AI 서비스로 나가는 것** | 해설·번역·조교·튜터를 만들 때 논문 원문과 내가 쓴 질문·설명이, 핵심 표시를 만들 때 해설 문장이 내 계정의 Claude로 갑니다. Codex 검증을 쓰면 원문과 노트가 내 Codex 계정으로, agy를 켜면 선택한 작업의 내용이 내 Google 계정으로 갑니다 |
| **그 밖에 나가는 것** | 연관 논문 탭은 제목·DOI·검색어를 OpenAlex에 보냅니다(KCI는 선택). 그 밖의 선택 기능은 켠 서비스로만 나갑니다 |
| **열려 있는 길** | 127.0.0.1 화면은 로그인이 없습니다. 혼자 쓰는 컴퓨터에서만 씁니다. `--lan`은 같은 Wi-Fi(와 Tailscale)에서 로그인해 열며 macOS에서만 됩니다 |

밖으로 보내면 안 되는 문서는 올리지 않습니다. 계정·약관·한도는 [사용 설명서](manual.md#계정과-약관)에 있습니다.
