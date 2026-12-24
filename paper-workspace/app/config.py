"""경로·설정. paper-pipeline은 읽기만 하고, 이 서버가 직접 쓰는 곳은 자료 폴더의 web/ 아래로 한정한다."""
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

PROJECT = Path(__file__).resolve().parent.parent          # paper-workspace
sys.path.append(str(PROJECT.parent / "config"))          # 설치 폴더의 paper_paths.py(위치를 정하는 한 곳, paper-pipeline도 같은 파일을 읽는다)
from paper_paths import LIBRARY, PAPERS, RECORDS, REPO, RESULTS, SETTINGS, WEB, config_file, summary as places  # noqa: E402,F401  places: 서버 첫 줄
import paper_os  # noqa: E402,F401  다른 모듈이 config에서 가져다 쓴다

if REPO != PROJECT.parent:                               # 사본이 다른 설치 폴더의 paper_paths를 집으면 그쪽 자료를 읽게 된다
    raise RuntimeError(f"config: 이 설치 폴더({PROJECT.parent})가 아닌 곳의 paper_paths를 읽었다: {REPO}")
DATA = WEB


def weekly_place():
    """주간 학습(선택 기능)의 안내 폴더 → (폴더 또는 None, 문제 글 또는 None). 커리큘럼이 없으면 (None, None) = 꺼짐.
    paper-pipeline weekly_paper.Paths.guide_dir와 같은 규칙: 이미 있는 폴더의 절대 경로(~ 허용, 링크 아님, 실제 경로로) / 비면 <노트 폴더>/weekly /
    그 밖은 문제(이유를 화면에 보인다)."""
    f = config_file("curriculum.yaml")
    if not f.is_file():
        return None, None
    try:
        cur = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        given = str(cur.get("guide_dir") or "").strip() if isinstance(cur, dict) else None
    except (OSError, ValueError, yaml.YAMLError) as e:
        return None, f"커리큘럼을 읽지 못함({type(e).__name__})"
    if given is None:
        return None, "커리큘럼이 '이름: 값' 형식이 아님"
    if not given:
        return Path(SETTINGS["notes_dir"]) / "weekly", None
    g = Path(given).expanduser()
    if not g.is_absolute():
        return None, f"커리큘럼 guide_dir가 절대 경로가 아님: {given}"
    if not g.is_dir() or paper_os.is_link(g):
        return None, f"커리큘럼 guide_dir가 없는 폴더이거나 링크임: {given}"
    return g.resolve(), None


WEEKLY_DIR, WEEKLY_PROBLEM = weekly_place()
HOST = "127.0.0.1"                                       # 이 소켓은 늘 127.0.0.1. --lan일 때만 LAN IP 소켓 1개를 더 연다(app/lan.py)
DEFAULT_PORT = 8765


@dataclass(frozen=True)
class Source:
    """explain·read run을 읽어 오는 곳. runs_root = records/runs, out_root = results/runs."""
    label: str
    runs_root: Path
    out_root: Path


@dataclass(frozen=True)
class Settings:
    workspace: Path
    pipeline_root: Path
    pipeline_python: Path
    papers_dir: Path
    data_dir: Path
    sources: tuple = ()
    extra_pdf_roots: tuple = ()          # 시험(demo) 노트의 PDF 위치 등
    demo: bool = False
    job_timeout: int = 7200              # 해설 1건 전체 제한(초). paper_run의 호출당 제한(1800초×최대 2회)보다 길다
    max_queued: int = 3                  # 대기열 상한(실행 중 1건 제외)
    max_upload_mb: int = 200
    extra: dict = field(default_factory=dict)
    translate_source: Source = None      # 번역 run을 만들·이어 할 기록 폴더(시험 인스턴스 전용. None이면 main_source = 실제 기록)
    translate_timeout: int = 6 * 3600    # 번역 1건 전체 제한(초). 덩어리마다 호출(호출당 1800초, 불통과면 2회)
    # 조교(app/assistant.py). 웹 요청·설정 파일로 올릴 수 없다(코드에서만 바꾼다)
    assistants_file: Path = None         # 조교 정의(None이면 자료 폴더 config/assistants.yaml)
    ask_timeout: int = 600               # 질문 1회 paper_run ask 모델 호출 제한(초). 웹은 +60초까지 기다린 뒤 끝낸다
    ask_question_chars: int = 2000       # 질문 1회 글자 상한(paper_run도 4,000자로 다시 본다)
    ask_history_turns: int = 6           # 프롬프트에 넣는 이전 답 수(답 하나는 4,000자에서 자름)
    ask_history_chars: int = 24000       # 이전 대화 전체 글자 상한(넘으면 오래된 것부터 뺀다)
    ask_max_calls: int = 20              # 대화당 호출 수 상한(호출 직전 예약 포함, 대화를 만들 때 고정)
    ask_max_cost_usd: float = 3.0        # 대화당 확인된 비용 상한(다음 호출 전 판단하는 임계값, 절대 청구 상한 아님)
    # 연관 논문(app/openalex.py·related.py·kci.py). 웹 요청·설정 파일로 올릴 수 없다(코드에서만 바꾼다)
    venues_file: Path = None             # 탑티어·탐색·관련도 낱말(None이면 자료 폴더 config/venues.yaml)
    env_file: Path = None                # 앱만 읽는 .env(None이면 자료 폴더 config/.env). OPENALEX_API_KEY·KCI_API_KEY만 읽는다
    related_ttl_days: int = 7            # 응답 캐시 유효 기간(일)
    related_min_budget_usd: float = 0.01   # 남은 일일 예산 헤더가 이보다 낮으면 초기화(UTC 자정)까지 바깥 조회를 멈춘다
    related_daily_requests: int = 300    # 이 서버의 하루(UTC) 바깥 요청 수 상한(캐시 적중은 세지 않음)
    related_lookup_requests: int = 6     # 화면 조회 1회(연관 논문·탐색·KCI·관심 논문 추가)가 보낼 수 있는 바깥 요청 수
    related_timeout: int = 15            # 바깥 요청 1건 제한(초)
    related_refs_max: int = 200          # 참고문헌 목록 상한(100개씩 묶어 조회)
    related_cited_n: int = 25            # 피인용 상위 N
    register_target: tuple = None        # 관심 논문 추가의 (등록부, PDF 폴더). 시험 인스턴스 전용. None이면 paper-pipeline 기본(공용)
    register_timeout: int = 300          # paper_run register(등록부 쓰기 + 공개 PDF 내려받기) 제한(초)
    # 연구 아이디어(app/ideas.py). 웹 요청·설정 파일로 올릴 수 없다(코드에서만 바꾼다)
    ideas_model: str = "opus"            # paper_run ideas의 Claude 모델(별칭). 도구 없이 1회
    ideas_timeout: int = 900             # 생성 1회 paper_run ideas 모델 호출 제한(초). 웹은 +60초까지 기다린 뒤 끝낸다
    ideas_max_papers: int = 5            # 한 번에 고를 수 있는 논문 수(paper_run도 5편으로 다시 본다)
    ideas_related_max: int = 40          # 프롬프트에 넣는 캐시된 연관 서지 수(고른 논문 수로 나눔, paper_run 상한 60)
    ideas_daily_calls: int = 10          # 하루(이 컴퓨터 날짜) 호출 수 상한(호출 직전 예약 포함)
    ideas_daily_cost_usd: float = 5.0    # 하루 확인된 비용 상한(다음 호출 전 판단하는 임계값, 절대 청구 상한 아님)
    # 튜터(app/tutor.py). 웹 요청·설정 파일로 올릴 수 없다(코드에서만 바꾼다)
    tutor_model: str = "opus"            # paper_run tutor의 Claude 모델(별칭). 도구 없이 1회. 작업별 시간·출력·1회 비용 상한은 paper_run TUTOR_OPS
    tutor_codex_model: str = "gpt-6.1-sol"   # Codex 표본 검증(기본 꺼짐, 논문마다 하루 1회)
    tutor_codex_effort: str = "medium"
    tutor_text_chars: int = 1200         # 설명·답 1회 글자 상한(paper_run도 다시 본다)
    tutor_daily_cost_usd: float = 3.0    # 하루(이 컴퓨터 날짜) 확인된 비용 상한(다음 호출 전 판단하는 임계값, 절대 청구 상한 아님)
    tutor_paper_cost_usd: float = 10.0   # 논문 1편 확인된 비용 상한(같은 방식)
    tutor_daily_calls: int = 80          # 하루 호출 수 상한(비용을 알 수 없는 호출이 쌓이는 것을 막는 안전 장치)
    tutor_export_target: tuple = None    # 한 장 노트 내보내기의 (폴더, 기록 파일). 시험 인스턴스 전용. None이면 paper_run 기본(노트 폴더/)

    # 읽은 논문(app/reading.py·ideas.py). 웹 요청·설정 파일로 올릴 수 없다(코드에서만 바꾼다)
    vault_dir: Path = None               # 노트 폴더(설정 notes_dir). None이면 읽지 않는다(시험 기본값)
    weekly_dir: Path = None              # 주간 안내 폴더(선택 기능, 커리큘럼 guide_dir). None이면 읽지 않는다(시험 기본값)
    weekly_problem: str = None           # 커리큘럼은 있으나 안내 폴더를 정할 수 없을 때 그 이유(화면에 보인다)
    reading_max_papers: int = 20         # 비교·빈틈 찾기에 고를 수 있는 논문 수(paper_run reading도 20편)

    @property
    def vault_notes(self):
        """이 서버가 읽는 노트 폴더. data_dir을 바꾼 시험 인스턴스는 진짜 노트 폴더를 읽지 않는다."""
        if self.vault_dir is None or (self.vault_dir == SETTINGS["notes_dir"] and self.data_dir != DATA):
            return None
        return Path(self.vault_dir)

    @property
    def weekly_notes(self):
        """이 서버가 읽는 안내 폴더. data_dir을 바꾼 시험 인스턴스는 진짜 안내 폴더를 읽지 않는다."""
        if self.weekly_dir is None or (self.weekly_dir == WEEKLY_DIR and self.data_dir != DATA):
            return None
        return Path(self.weekly_dir)

    @property
    def related_dir(self):
        return self.data_dir / "related"

    @property
    def venues_path(self):
        return Path(self.venues_file) if self.venues_file else config_file("venues.yaml")

    @property
    def env_path(self):
        return Path(self.env_file) if self.env_file else config_file(".env")

    @property
    def assistants_path(self):
        return Path(self.assistants_file) if self.assistants_file else config_file("assistants.yaml")

    @property
    def translate_runs(self):
        """번역 작업이 paper_run translate --runs-dir/--out-dir로 쓰는 곳. 기본은 공용(main_source)."""
        return self.translate_source or self.main_source

    def all_sources(self):
        """목록이 읽는 출처: sources + (따로 둔) 번역 시험 기록 폴더."""
        extra = (self.translate_source,) if self.translate_source and self.translate_source not in self.sources else ()
        return tuple(self.sources) + extra

    @property
    def registry(self):
        return self.main_source.runs_root.parent / "registry.json"

    @property
    def keypoints_dir(self):
        """핵심 표시 결과(paper_run keypoints가 쓰는 기록 폴더 keypoints/, 읽기만)."""
        return self.main_source.runs_root.parent / "keypoints"

    @property
    def paper_run(self):
        return self.pipeline_root / "scripts" / "paper_run.py"

    @property
    def uploads_dir(self):
        return self.data_dir / "uploads"

    @property
    def jobs_dir(self):
        return self.data_dir / "jobs"

    @property
    def main_source(self):
        return self.sources[0]

    @property
    def legacy_notes_dir(self):
        """실행 기록이 없는 검증 노트(<citekey>.md) 위치."""
        return self.main_source.out_root.parent

    def pdf_roots(self):
        """PDF를 내보낼 수 있는 폴더(이 밖의 파일은 보내지 않는다)."""
        return (self.papers_dir, self.uploads_dir) + tuple(self.extra_pdf_roots)


def default_settings(demo=False):
    pipeline = REPO / "paper-pipeline"
    sources = [Source("pipeline", RECORDS / "runs", RESULTS)]
    extra_pdf = []
    if demo:                                             # 시험용 고정 노트(수식 렌더링 확인용). 읽기만 한다
        demo_dir = PROJECT / "tests" / "fixtures" / "demo"
        sources.append(Source("demo", demo_dir / "runs", demo_dir / "outputs"))
        extra_pdf.append(demo_dir)
    return Settings(
        workspace=LIBRARY,
        pipeline_root=pipeline,
        pipeline_python=Path(sys.executable),
        papers_dir=PAPERS,
        data_dir=DATA,
        vault_dir=SETTINGS["notes_dir"],
        weekly_dir=WEEKLY_DIR,
        weekly_problem=WEEKLY_PROBLEM,
        ideas_model=SETTINGS["claude_model"],
        tutor_model=SETTINGS["claude_model"],
        tutor_codex_model=SETTINGS["codex_model"],
        sources=tuple(sources),
        extra_pdf_roots=tuple(extra_pdf),
        demo=demo,
    )
