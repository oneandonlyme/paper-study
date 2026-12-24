# scripts 설명

설치 폴더에서 `PY=.venv/bin/python`(Windows `.venv\Scripts\python.exe`)으로 부른다. 대부분 결과를 JSON으로 표준 출력하고, 파싱 규칙·판정 기준은 각 스크립트 맨 위 docstring에 있다. 위치는 설정에서 온다(`<기록 폴더>` = `records_dir`, `<결과 폴더>` = `results_dir`, `<노트 폴더>` = `notes_dir`, `<PDF 폴더>` = `papers_dir`).

| 스크립트 | 하는 일 |
|---|---|
| `paper_run.py` | 공통 실행기(`./paper-run`). read·verify·explain·keypoints·translate·export·mindmap·register·citekey·ask·ideas·reading·tutor·resume·status·doctor. 규칙은 맨 위 docstring |
| `doctor.py` | 환경 점검(`./paper-run doctor`, 모델 호출 없음): CLI 위치·판·로그인·실행기가 쓰는 옵션, 설정 판·위치, 선택 기능, `.env` 키 이름 |
| `common.py` | 공용: 위치(`config/paper_paths.py`에서), 문자열 정규화, 노트 frontmatter, `paper_pdf`(citekey → PDF, 한글 정규화 차이 허용) |
| `extract_pdf.py` | PDF → `<기록 폴더>/<citekey>/pages.txt`·`meta.json`(쪽 라벨·인쇄 쪽·추출 경고) |
| `pass1_pages.py` | Pass1 입력 쪽 선택(p.1, p.2, 결론 쪽) |
| `check_quotes.py` | 노트의 `[사실-p.N]` 인용문을 해당 쪽과 대조(`--verifier`는 검증자 JSON) |
| `lint_notes.py` | 노트 폴더 점검(필수 필드, 쪽 없는 사실, 태그 없는 요약, 깨진 링크, verify, key_results) |
| `explain_check.py`·`explain_export.py` | 해설 점검(절·태그·쪽·숫자 글자 일치)과 노트 폴더 사본(덮어쓰지 않음, 같은 run이면 건너뜀, 다르면 `-v2`…) |
| `translate_segment.py`·`translate_check.py` | 번역의 문단 재구성(읽기 순서·쪽 대조)과 점검(용어·숫자·쪽) |
| `mindmap.py` | 통과한 해설의 구조 → 트리 JSON / Obsidian Canvas |
| `register_paper.py` | 관심 논문 추가: 후보 행 1개를 등록부에 병합(원본 사본·원자적 쓰기·되돌림), 공개 PDF는 `fetch_pdf.fetch` |
| `citekey_suggest.py` | PDF 메타데이터·1쪽 텍스트로 citekey 제안(외부 조회 없음) |
| `ask_check.py`·`ideas_check.py`·`reading_notes.py`·`reading_check.py`·`tutor_check.py`·`tutor_export.py` | 조교·아이디어·읽은 논문·튜터 응답 점검과 튜터 한 장 노트 |
| `resolve_meta.py` | 후보 행 병합·citekey 부여(관심 논문 추가가 쓰는 규칙). 직접 실행하면 수집(선택 기능): 기간 판정·Pass2 적격·초록 조회(`--online`), 등록부·meta.json 저장 |
| `fetch_pdf.py` | 공개 PDF 받기(robots.txt RFC 9309, Crawl-delay, 리다이렉트 단계별 확인). 직접 실행하면 등록부의 `pdf_url` 전체(`--only`·`--limit`) |
| `merge_pass1.py`·`sync_notes.py` | (수집) `<기록 폴더>/<citekey>/pass1.json` → 등록부 Pass1 칸, 노트 frontmatter → 등록부 상태 |
| `sources/lab_pages.py` | (수집 어댑터) `<기록 폴더>/_collect/*.json` → 표준 후보 행 + 기간 판정(`config/sources/*.yaml`의 period) |
| `weekly_paper.py` | (주간 학습) precheck·prepare·guide·check·status·fetch. 규칙은 맨 위 docstring |
| `weekly_tutor.py` | (주간 학습) 7일 튜터 계획 절과 status의 튜터 진행(`config/weekly-tutor.yaml`이 있을 때만, 읽기만) |
| `notion_sync.py` | (주간 학습) 안내 → Notion 읽기 전용 사본 |
| `bash_gate.py` | (무인 실행 게이트) Claude Code PreToolUse 훅. bypassPermissions 세션에서 허용 목록의 명령만 통과 |

## 수집 순서 (선택 기능)

| 순서 | 명령 | 비고 |
|---|---|---|
| 1 | `$PY paper-pipeline/scripts/sources/lab_pages.py > <임시>/candidates.json` | 조사 결과 → 후보 행(설정이 없으면 "꺼져 있음", 종료 1) |
| 2 | `$PY paper-pipeline/scripts/resolve_meta.py <임시>/candidates.json --online --dry-run` 확인 뒤 `--dry-run` 없이 | 등록부를 입력 행으로 다시 만든다. 기존 항목의 citekey·status·Pass1 칸·verify·fixes는 이어받는다. `--online`을 빼면 Crossref 날짜가 빠져 기간 판정이 달라질 수 있다 |
| 3 | `$PY paper-pipeline/scripts/merge_pass1.py` | Pass1 결과 반영 |
| 4 | `$PY paper-pipeline/scripts/sync_notes.py` | 노트의 pipeline·verify → 등록부 상태 |
| 5 | `$PY paper-pipeline/scripts/fetch_pdf.py --only <citekey>` → `./paper-run read <citekey>` | 필요할 때 |

- 다섯 명령 모두 수집 설정(`<자료 폴더>/config/sources/*.yaml`)이 없으면 "꺼져 있다"로 끝나고(종료 1) 아무것도 읽거나 쓰지 않는다. 관심 논문 추가(`paper-run register`)가 쓰는 단건 내려받기·병합에는 이 조건이 없다.
- 등록부(`<기록 폴더>/registry.json`)를 지우지 않는다. 지우면 citekey가 다시 만들어지고 이어받을 값이 없어진다.
- 사람이 확인해 고친 서지는 등록부 항목에 `"fixes": {"<필드>": {"value": "...", "source": "확인 출처·일자"}}`로 적는다. resolve_meta가 매번 다시 적용한다.
