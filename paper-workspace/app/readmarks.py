"""'읽음' 표시. web/reading/read.json 하나에 논문마다 {"read": 켬·끔, "at": 바꾼 시각}을 둔다.

- 켜고 끄는 것은 사용자가 누른 것뿐이다. 내 기록이 있는 논문은 화면이 제안만 하고, 사용자가 끈 논문에는 다시 제안하지 않는다(끔도 기록한다).
- 폴더 0700·파일 0600. 링크는 읽지도 쓰지도 않는다. 새 임시 파일에 다 쓴 뒤 바꾼다(원자적). 같은 서버는 잠금, 다른 서버는 flock으로 차례를 지킨다.
- 파일이 깨졌으면(JSON 아님·형식 다름·너무 큼) 409로 거절하고 덮어쓰지 않는다. 사용자가 파일을 고치거나 옮기면 다시 된다.
"""
import json
import os
import stat
import threading
import time
from pathlib import Path

from .assistant import now_iso
from .config import paper_os
from .jobs import JobError, UnsafePath, _why, ensure_real_dir, open_nofollow

FORMAT = "paper-reading/1"
MAX_BYTES = 4 * 1024 * 1024
LOCK_WAIT = 5
BROKEN = "읽음 기록(web/reading/read.json)을 읽을 수 없어 저장하지 않았습니다({}). 파일은 덮어쓰지 않았습니다. 고치거나 다른 곳으로 옮기면 다시 됩니다."
_lock = threading.Lock()


class ReadMarks:
    def __init__(self, settings):
        self.settings = settings
        self.dir = Path(settings.data_dir) / "reading"
        self.file = self.dir / "read.json"

    def load(self):
        """→ {citekey: {"read": bool, "at": 시각}}. 파일이 없으면 {}, 읽을 수 없거나 형식이 다르면 JobError 409."""
        try:
            if paper_os.is_link(self.dir) or paper_os.is_link(Path(self.settings.data_dir)):
                raise UnsafePath("폴더가 링크임")
            fd = paper_os.open_nofollow(self.file, os.O_RDONLY | paper_os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise UnsafePath("일반 파일이 아님")
                raw = f.read(MAX_BYTES + 1)
            d = json.loads(raw.decode("utf-8")) if len(raw) <= MAX_BYTES else None
        except FileNotFoundError:
            return {}
        except OSError as e:
            raise JobError(BROKEN.format(_why(e)), 409)
        except (ValueError, RecursionError):
            d = None
        papers = d.get("papers") if isinstance(d, dict) and d.get("format") == FORMAT else None
        if not isinstance(papers, dict) or not all(isinstance(v, dict) and isinstance(v.get("read"), bool) and isinstance(v.get("at"), str) for v in papers.values()):
            raise JobError(BROKEN.format("형식이 다름"), 409)
        return papers

    def set(self, citekey, read):
        """→ 바뀐 항목. 같은 값이면 쓰지 않는다(처음 켠 날짜를 지킨다)."""
        if not isinstance(read, bool):
            raise JobError("read는 true·false입니다.")
        with _lock:
            fd = self._flock()
            try:
                papers = self.load()
                old = papers.get(citekey)
                if old and old["read"] is read:
                    return old
                papers[citekey] = {"read": read, "at": now_iso()}
                self._write({"format": FORMAT, "papers": papers})
                return papers[citekey]
            except OSError as e:
                raise JobError(f"읽음 기록을 쓰지 못했습니다({_why(e)}).", 500)
            finally:
                os.close(fd)                                       # 잠금도 함께 풀린다

    def _flock(self):
        return flock_dir(self.dir, self.settings.data_dir, "읽음 기록")

    def _write(self, d):
        write_json(self.file, d)


def flock_dir(folder, data_dir, what):
    """웹 상태 폴더(data_dir 안의 진짜 폴더, 0700)의 write.lock을 잡는다 → 파일 기술자(닫으면 풀린다). 설정 화면(modelprefs)도 쓴다."""
    fd = None
    try:
        ensure_real_dir(folder, data_dir)
        os.chmod(folder, 0o700)
        fd = paper_os.open_nofollow(folder / "write.lock", os.O_RDWR | os.O_CREAT, 0o600)
        end = time.monotonic() + LOCK_WAIT
        while True:
            try:
                paper_os.lock(fd)
                return fd
            except BlockingIOError:
                if time.monotonic() > end:
                    raise JobError(f"다른 서버가 {what}을 쓰는 중입니다. 잠시 뒤 다시 하세요.", 503)
                time.sleep(0.05)
    except BaseException as e:
        if fd is not None:
            os.close(fd)
        if isinstance(e, OSError):
            raise JobError(f"{what} 폴더를 쓸 수 없습니다({_why(e)}).", 500)
        raise


def write_json(file, d):
    """새 임시 파일(0600)에 다 쓰고 fsync한 뒤 원자적으로 바꾼다. 실패하면 임시 파일을 지우고 올린다(원래 파일은 그대로)."""
    tmp = file.with_suffix(".json.tmp")
    if tmp.is_file() and not paper_os.is_link(tmp):                 # 남은 임시 파일은 이름만 지운다(하드 링크일 수 있어 비우지 않는다, jobs.py와 같음)
        tmp.unlink()
    with open_nofollow(tmp, "w", exclusive=True) as f:
        f.write(json.dumps(d, ensure_ascii=False, indent=1))
        f.flush()
        os.fsync(f.fileno())
    try:
        paper_os.replace(tmp, file)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
