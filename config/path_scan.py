"""시험용: 실행 코드가 위치를 스스로 계산하는 곳을 센다(두 프로젝트의 tests/test_paths.py가 함께 쓴다. 표준 라이브러리만).

위치는 paper_paths.py 한 곳에서 정한다. 새 코드가 폴더 깊이나 폴더 이름으로 다시 계산하면 자료 폴더를 옮길 때 그곳만 조용히 남는다.
설명 글(주석·docstring)은 세지 않고, 화면 문구처럼 남은 글자는 시험의 예외 목록이 파일·종류별 개수로 허용한다.
shortcut: 글자를 나눠 붙이거나("lib" + "rary") 변수로 한 단계씩 올라가는 것까지는 못 잡는다. 실제로 생기면 규칙을 더한다."""
import ast
from collections import Counter

NAMES = ("PAPER_STUDY_LIBRARY", "library/")
JOINS = ("library", "papers", "records", "results", "notes", "web", "config", "examples")


def scan(root, files, joins=JOINS):
    """files(root 아래 .py) → Counter{(상대 경로, 종류): 개수}. joins: `… / "이름"`·joinpath 조립도 셀 폴더 이름."""
    found = Counter()
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8"), str(f))
        docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}          # 값을 쓰지 않는 글자(docstring)
        rel = f.relative_to(root).as_posix()
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
                found.update((rel, name) for name in NAMES if name in n.value)
                if "../.." in n.value:
                    found[rel, "../.."] += 1
            elif isinstance(n, ast.Attribute) and n.attr == "parent":
                depth, v = 1, n.value
                while isinstance(v, ast.Attribute) and v.attr == "parent":
                    depth, v = depth + 1, v.value
                if depth == 3 or (depth == 2 and "__file__" not in ast.unparse(v)):       # 자기 프로젝트 폴더(__file__에서 두 단계)까지만
                    found[rel, f".parent×{depth}"] += 1
                if depth == 1 and getattr(v, "id", getattr(v, "attr", "")).isupper():      # ROOT.parent, pr.CACHE.parent …
                    found[rel, "상수.parent"] += 1
            elif isinstance(n, ast.Attribute) and n.attr in ("parents", "dirname", "pardir"):
                found[rel, n.attr] += 1
            elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div) and isinstance(n.right, ast.Constant) and n.right.value in (*joins, ".."):
                found[rel, f"/ {n.right.value}"] += 1
            elif isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "joinpath":
                found.update((rel, f"/ {a.value}") for a in n.args if isinstance(a, ast.Constant) and a.value in (*joins, ".."))
    return found
