"""서버를 켜고 브라우저를 연다(start.bat이 부른다). 켜고 끈 것과 오류 종류를 support-log.txt에 남긴다."""
import json
import os
import sys
import traceback
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import install  # noqa: E402
import support_log as slog  # noqa: E402

WEB = slog.ROOT / "paper-workspace"


def last_jobs(web):
    """지난번까지의 작업 [{종류, 상태, 실패 코드}](논문 이름·내용 없음). 읽지 못하면 None."""
    try:
        jobs = json.loads((web / "jobs" / "jobs.json").read_text(encoding="utf-8"))
        return [{"op": j.get("op") or "explain", "status": j.get("status"), "failure": (j.get("failure") or {}).get("code")} for j in jobs[-10:] if isinstance(j, dict)]
    except FileNotFoundError:
        return []
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def main(argv):
    os.chdir(WEB)
    sys.path.insert(0, str(WEB))
    slog.write("start", "BEGIN", **slog.system())
    try:
        try:
            from app import server
            from app.config import DATA
            if install.WINDOWS:
                install.check_windows_place(install.ROOT)
                install.library()
        except (RuntimeError, slog.Stop) as e:             # 자료 폴더·설정·설치 위치 문제: 우리가 쓴 글이다
            print(f"\n[멈춤] {e}", file=sys.stderr)
            slog.write("start", getattr(e, "code", "SETTINGS"), **getattr(e, "facts", {}))
            return 1
        jobs = last_jobs(DATA)
        if jobs is None:
            slog.write("start", "JOBS_UNREADABLE")
        for j in jobs or []:
            slog.write("start", "LAST_JOB", **j)
        print("창을 닫으면 꺼집니다. 해설·번역이 도는 중이면 화면에서 먼저 취소하거나 끝난 뒤에 닫으세요.\n", flush=True)
        code = server.main(["--open", *argv])
    except SystemExit as e:
        if isinstance(e.code, str):
            print(f"\n[멈춤] {e.code}", file=sys.stderr)
        code = e.code if isinstance(e.code, int) else int(e.code is not None)
    except KeyboardInterrupt:
        code = 0
    except Exception as e:
        traceback.print_exc()                              # 원문은 화면에만
        slog.error(e, "start")
        print(f"\n[멈춤] 켜지 못했습니다({type(e).__name__}). install.bat을 다시 실행해 보고, 계속되면 README의 '자주 나는 문제' 절을 보세요(기록은 {slog.LOG.name}).", file=sys.stderr)
        return 1
    slog.write("start", "STOPPED", exit=code)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
