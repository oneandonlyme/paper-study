# paper-pipeline 작업 지침

- 목적: 논문 PDF 1편의 해설·번역·조교·튜터·아이디어와, 독해 노트의 독립 검증(Claude 독해 → Codex 검증) 실행기. 사람용 설명은 `README.md`, 스크립트별 명령은 `scripts/README-scripts.md`. 판정 규칙·한계는 `scripts/paper_run.py` 맨 위 docstring.
- 먼저 저장소 루트 `AGENTS.md`(와 자료 폴더 `config/AGENTS.local.md`가 있으면 그것)를 읽는다.
- 쓰는 곳(실행기만): 기록 폴더(`records_dir`, 실행 기록·등록부·주간 진행·해설 핵심 표시 `keypoints/`), 결과 폴더(`results_dir`, `runs/<run-id>/`는 해시 고정), 노트 폴더(`notes_dir`, 통과한 해설·마인드맵·튜터 노트의 사본을 새 파일로만). PDF 폴더(`papers_dir`)에는 관심 논문 추가·주간 fetch가 공식 공개 경로의 PDF를 새 파일로만 더한다. 그 밖은 읽기만 한다. 위치는 설정(`config/paper_paths.py`)에서 온다.
- 출력: 실행 기록 `<기록 폴더>/runs/<run-id>/state.json`, 노트·보고 `<결과 폴더>/runs/<run-id>/`. 손으로 고치지 않는다. 사람이 읽고 고치는 것은 노트 폴더의 사본이다.
- 역할 분리: Claude가 독해하면 Codex가 원문만 보고 독립 검증한다. 검증자는 노트를 먼저 보지 않는다(1단계 격리 `STAGE1_FORBIDDEN`·작업 폴더 구성·명령 기록 감사).
- 모델 호출: Claude는 도구 없이(`--tools ""`·`--safe-mode`), Codex는 읽기 전용 샌드박스, agy(선택, 기본 꺼짐)는 도구 거부 규칙 + 사전 확인 + 출력 감사(`scripts/agy_cli.py`). 호출 방식과 옵션을 바꾸면 `scripts/doctor.py`의 옵션 목록과 시험도 고친다.
- 선택 기능(기본 꺼짐): 주간 학습 `scripts/weekly_paper.py`(커리큘럼이 있을 때, macOS·Linux)와 그 안의 7일 튜터 계획 `scripts/weekly_tutor.py`(`config/weekly-tutor.yaml`이 있을 때. status만 웹 상태 폴더의 튜터 기록을 읽기만 한다), 국내 수집 `scripts/sources/`·`resolve_meta.py`·`merge_pass1.py`·`sync_notes.py`·`fetch_pdf.py`(수집 설정이 있을 때), Notion 사본 `scripts/notion_sync.py`(커리큘럼 `notion:` 블록 + `.env` 토큰), 무인 실행 게이트 `scripts/bash_gate.py`(사용자가 `paper-pipeline/.claude/settings.json`에 훅을 등록했을 때, git 제외).
- 무인 실행(자동화)의 에이전트: 프롬프트가 지정한 명령 1개만 실행하고 출력 JSON을 보고한다. PDF·검증 노트·생성된 안내를 열지 않고, 파일을 직접 만들거나 고치지 않으며, 실패해도 다시 실행하지 않는다. 안전 분류기 중단은 우회하지 않는다. 게이트 훅·차단 목록을 끄거나 우회하지 않는다.
- 주간 안내의 7절(나의 정리·질문·원문 대조)은 사용자 작성란이다. AI는 채우지 않고, 안내를 다시 만들 때는 기존 파일을 고치지 않고 `--new-version`으로 v2를 만든다.
- 금지: 삭제·이동, 기존 `runs/` 수정, PDF·등록부를 손으로 수정, 기존 안내·노트 사본 수정, 비밀값 출력.
- 코드를 고치면 `tests/`를 돌린다(`../.venv/bin/python -B -m unittest discover -s tests -t tests`).
