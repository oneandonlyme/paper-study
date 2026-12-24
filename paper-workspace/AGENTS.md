# paper-workspace 작업 지침

- 목적: 논문 해설·번역·조교·튜터·마인드맵·연관 논문·아이디어를 PDF 원문과 나란히 보는 로컬 웹 화면(Flask, 사용자 1명). 사람용 설명은 `README.md`.
- 먼저 저장소 루트 `AGENTS.md`(와 자료 폴더 `config/AGENTS.local.md`가 있으면 그것)를 읽는다.
- 읽는 곳(읽기만): 기록 폴더의 등록부·실행 기록·핵심 표시(`keypoints/`), 결과 폴더의 `runs/`, PDF 폴더, 노트 폴더(`notes_dir`)와 주간 안내 폴더(커리큘럼 `guide_dir`, 주간 학습이 켜졌을 때만)의 **바로 아래 .md만**(해설 사본의 "나의 메모", 튜터 한 장 노트, 주간 안내 7.1·7.2 절만. 하위 폴더·링크·큰 파일·다른 citekey는 거절, `data_dir`을 바꾼 시험 인스턴스는 읽지 않음). 검증 노트는 `paper_run reading`(op notes)이 읽어 준 것만 쓴다.
- 쓰는 곳: 웹 상태 폴더(`web_dir`, 코드에서는 `settings.data_dir`)만. 업로드·작업·조교·아이디어·튜터·연관 논문 캐시·읽음 표시·LAN 설정이 그 아래에 있다.

## 지키는 규칙

1. **기본은 127.0.0.1 전용**: 옵션 없이 켜면 `127.0.0.1`에만 묶는다(`app/config.py` HOST). `--lan`(macOS만)일 때만 이 컴퓨터의 사설 IPv4 하나와 Tailscale 주소 하나를 더 묶고 그쪽은 비밀번호 로그인을 거친다(규칙은 `app/lan.py` docstring). 0.0.0.0·IPv6·공인 IP 바인딩, 인터넷 공개·포트 포워딩, 로그인 해제·허용 대역 확대는 하지 않는다. Host 머리글·쓰기 요청 머리글(X-Paper-Workspace)·출처·사설 대역 검사를 끄지 않고, 프록시 머리글을 믿지 않는다. 비밀번호는 해시로만 둔다. 상시 실행 서비스(launchd 등)를 만들지 않는다.
2. **paper-pipeline은 `paper_run` 하위 명령 호출만**: 그 코드를 import하지 않고(`tests/test_paths.py`가 확인), 그 폴더의 코드·기록·노트를 고치지 않는다. 실행 중 취소는 paper_run 프로세스 그룹에만 신호를 보낸다(`app/proctree.py`). 시험 인스턴스용 인자(`--runs-dir`·`--out-dir`·`--registry`·`--papers-dir`·`--vault-dir`)는 `Settings`의 시험 칸에서만 붙인다.
3. **노트 폴더에 직접 쓰지 않음**: 해설·마인드맵·튜터 노트 사본은 paper_run(export·mindmap-export·tutor-export)이 새 파일로만 쓴다.
4. **새 외부 전송 없음**: 화면 자원(PDF.js·KaTeX)은 `app/static/vendor`의 로컬 사본만 쓴다(CSP `'self'`를 넓히지 않는다). 이 컴퓨터 밖으로 나가는 것은 paper_run이 부르는 Claude·Codex·agy(Gemini, `agy_command`를 켰을 때만), 연관 논문의 OpenAlex(`app/openalex.py`, DOI·제목·ID·검색어만, 개인정보 금지)와 KCI(`.env`의 `KCI_API_KEY`가 있을 때만), 관심 논문 추가의 공개 PDF 받기(robots.txt)뿐이다. 읽은 논문의 내 글은 사용자가 "보낼 내용 확인"에서 고른 것만, 서버가 글 해시로 다시 확인한 뒤 보낸다. 화면 요청 값으로 바깥 주소를 만들지 않는다.
5. **비밀값 기록 금지**: `.env`·토큰을 읽거나 출력하지 않는다. 로그·작업 기록·커밋에 비밀값을 남기지 않는다.
6. 금지: 삭제·이동(사용자가 화면에서 고른 조교 대화·아이디어 기록의 삭제만 예외), 원본 PDF 수정, 사용자 칸("나의 메모") 자동 작성. AI 세션은 실제 등록부·PDF 폴더에 관심 논문을 대신 추가하지 않는다(시험은 사본·임시 폴더).
7. 코드를 고치면 `tests/`를 돌린다(`../.venv/bin/python -B -m unittest discover -s tests`).
