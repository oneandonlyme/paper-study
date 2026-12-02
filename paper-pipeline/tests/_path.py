"""테스트에서 scripts/를 import 경로에 넣고 자료 폴더를 임시 폴더로 바꾼다."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
for p in (SCRIPTS, SCRIPTS / "sources", SCRIPTS.parent.parent / "config"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import test_library  # noqa: E402,F401


def check_windows_lengths(case, runs, out, ck):
    """runs·out에 생긴 것을 Windows의 설치 폴더에 두었을 때의 경로 길이(citekey는 최대 길이로 바꿔 센다)."""
    import paper_os
    seen = 0
    for install in (67, 80):                                 # 80: setup/install.py MAX_PATH_CHARS
        for root, place in ((runs, "\\library\\records\\runs\\"), (out, "\\library\\results\\runs\\")):
            for p in Path(root).rglob("*"):
                rel = str(p.relative_to(root))
                n = install + len(place) + len(rel) + rel.count(ck) * (paper_os.NAME_MAX - len(ck)) + len(".tmp")
                case.assertLess(n, 248 if p.is_dir() else 260, f"{install}자 설치: {rel}")
                seen += 1
    case.assertGreater(seen, 20)
