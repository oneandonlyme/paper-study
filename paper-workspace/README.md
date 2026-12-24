# paper-workspace — 논문 분석 웹 작업공간

paper-pipeline이 만든 해설·번역·검증 노트를 PDF 원문과 나란히 읽고, 조교·튜터·마인드맵·연관 논문·연구 아이디어를 쓰는 로컬 웹 화면(Flask)이다. 사용자 혼자 쓴다. 설치·켜기·설정은 저장소 루트 `README.md`.

## 실행

- 켜기: 설치 폴더에서 `./run.sh`(Windows `start.bat`) → http://127.0.0.1:8765/ . 첫 줄에 쓰는 위치(자료 폴더·PDF·기록·결과·웹 상태·노트 사본)가 나온다.
- 옵션: `--port N`, `--open`(브라우저로 열기), `--demo`(시험용 수식 노트 표시), `--set-password`·`--lan [--lan-ip IP]`(LAN 모드, macOS만).
- 시험: `cd paper-workspace && ../.venv/bin/python -B -m unittest discover -s tests`. 자료 폴더를 임시 폴더로 바꾸고 모델을 부르지 않는다(`config/test_library.py`). 화면 함수 시험 일부는 `node`가 있을 때만 돈다(없으면 건너뜀).
- 목록 순서: "생성" 칸(최근 해설 실행의 생성 시각, 실패·중단 포함)이 있는 논문이 최신순으로 위(같으면 citekey순), 시각이 없는 논문은 그 아래에 해설 있음 → PDF·업로드 → verified → citekey. 연구 아이디어의 논문 고르기 목록도 같은 순서다.
- 다시 생성: 통과한 해설이 있는 논문은 목록 행에 "생성" 단추가 없다. 논문 화면의 "해설 다시 생성"(PDF 폴더에 PDF가 있을 때)·"번역 다시 생성"에서 한 번 확인한 뒤 만든다. 넓은 화면은 각 탭의 도구줄, 휴대폰은 ⋯ 안에 있다. 만드는 동안과 실패·취소한 뒤에도 기존 결과가 그대로 보인다.

## 구조

| 경로 | 내용 |
|---|---|
| `app/server.py` | 라우트·guard(Host 머리글·쓰기 요청 머리글 X-Paper-Workspace·Origin)·바인딩(127.0.0.1, `--lan`이면 LAN·Tailscale 소켓 추가) |
| `app/config.py` | 위치·상한(`Settings`). 위치는 `config/paper_paths.py`에서, 상한은 코드에서만 바꾼다 |
| `app/catalog.py`·`notes.py`·`keypoints.py` | 목록(등록부·PDF·실행 기록 합침), 해설 노트 렌더링(태그·쪽 표시·수식·화면에서만 문단 나누기), 핵심 표시 읽기(번호 규칙은 `config/paper_keypoints.py`) |
| `app/jobs.py`·`proctree.py` | 해설·번역·핵심 표시 작업 큐(한 번에 1건)와 취소(paper_run 프로세스 그룹과 자손 회수, 신원 확인) |
| `app/assistant.py`·`ideas.py`·`tutor.py`·`reading.py`·`readideas.py`·`readmarks.py` | 조교·연구 아이디어·튜터·읽은 논문 비교(paper_run 하위 명령을 부른다) |
| `app/openalex.py`·`related.py`·`kci.py`·`mindmap.py`·`citekeys.py` | 연관 논문(OpenAlex·KCI, 캐시·예산)·마인드맵·업로드 citekey 제안 |
| `app/lan.py` | LAN 모드(비밀번호 해시·세션·사설 대역·Tailscale 주소 확인, macOS만) |
| `app/static/` | 화면(HTML·CSS·JS)과 로컬 사본 `vendor/`(PDF.js·KaTeX, 바깥 CDN 없음) |
| `tests/` | 시험(가짜 논문 `tests/fixtures/demo`) |
| `tools/` | 개발 도구: 화면 점검(`mobile_trial.py` 시험 인스턴스 + `mobile_check.mjs` headless Chrome), 화면 자원 받기 |

각 기능의 규칙·상한·한계는 그 모듈의 맨 위 docstring에 있다.

## 데이터 경계

- 읽기: 기록 폴더의 등록부·실행 기록·핵심 표시(`keypoints/`), 결과 폴더의 `runs/`, PDF 폴더, 노트 폴더(`notes_dir`)와 주간 안내 폴더(커리큘럼 `guide_dir`, 주간 학습이 켜졌을 때만)의 바로 아래 `.md`(해설 사본의 "나의 메모", 튜터 한 장 노트, 주간 안내 7.1·7.2만).
- 쓰기: 웹 상태 폴더(`web_dir`)만 — `uploads/`(올린 PDF), `jobs/`(작업 상태), `assistant/`·`ideas/`·`tutor/`(대화·기록·잠금), `related/`(연관 논문 캐시·예산), `reading/`(읽음 표시), `lan/`(비밀번호 해시·접속 기록·IP 설정).
- 실행기(paper-pipeline)는 import하지 않고 `paper_run` 하위 프로세스로만 부른다. 노트 폴더의 사본은 paper_run이 새 파일로만 쓴다.
- 바깥으로 나가는 것: paper_run이 부르는 Claude·Codex·agy(Gemini, `agy_command`를 켰을 때만), OpenAlex(DOI·제목·ID·검색어만), KCI(`.env`의 `KCI_API_KEY`가 있을 때만), 관심 논문 추가의 공개 PDF(robots.txt). 읽은 논문의 내 글은 "보낼 내용 확인"에서 고른 것만.

## LAN 모드 (macOS만)

`./run.sh --set-password`로 비밀번호를 정하고 `./run.sh --lan`으로 켠다. 127.0.0.1 + 이 컴퓨터의 사설 IPv4 하나 + (있으면) Tailscale 주소 하나에만 묶고, 바깥 쪽은 로그인해야 한다. HTTP라 믿는 집 네트워크에서만 쓴다. 포트 포워딩·Funnel·터널은 하지 않는다. macOS 방화벽이 Python 수신을 물으면 허용해야 다른 기기에서 열린다. Windows·Linux에서는 켜지 않는다(인터페이스 확인·소켓 묶기가 macOS 전용). 규칙은 `app/lan.py` docstring.

## 알려진 한계

- 로그인이 없어 같은 컴퓨터의 다른 계정 프로그램도 127.0.0.1로 열 수 있다. 혼자 쓰는 컴퓨터에서만 쓴다.
- 비용 상한은 다음 호출 전에 확인된 비용으로 판단하는 임계값이다(절대 청구 상한이 아니다).
- 기계 점검은 형식·쪽·숫자만 본다. 조건 누락·해석 오류는 잡지 못한다.
