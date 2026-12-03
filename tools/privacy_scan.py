"""개인 정보가 git·배포물에 들어가지 않았는지 찾는다(표준 라이브러리만, 쓰기 없음, 바깥 요청 없음).

    python tools/privacy_scan.py [tree] [--rev REV] [--no-personal]   추적 파일 전체(기본: 작업 트리의 추적 파일, --rev면 그 커밋의 트리)
    python tools/privacy_scan.py commits <범위>                         커밋의 작성자·커미터·메시지(예: dist, main..dist)
    python tools/privacy_scan.py zip <파일.zip>                          zip 안의 이름·주석·내용(맨 위에 폴더 하나만 있는 꼴만)
  종료 코드 0 = 0건, 1 = 찾음, 2 = 실행 오류(개인 낱말 출처를 읽지 못함·낱말 0개·검사한 파일·커밋 0개·맨 위가 폴더 하나가 아닌 zip·예기치 않은 오류 포함: 거짓 "0건"을 내지 않는다).
  찾은 글은 가려서 찍는다(앞 2자 + 글자 수). 원문을 화면·기록에 남기지 않는다.

찾는 것
  일반 꼴(코드에 있음, 개인 값 없음): 홈 폴더 경로(/Users/<이름>·/home/<이름>·C:\\Users\\<이름>, 자리 표시 이름은 뺀다), 이메일(예시 도메인은 뺀다),
    토큰 꼴(sk-·ghp_·github_pat_·secret_·ntn_·xox?-·AKIA·개인 키), UUID, 32자리 hex ID, 사설 IPv4(시험용 가짜 주소는 뺀다),
    추적되면 안 되는 자리(.claude/·.codex/·.env·*.local.*·library/·academic-research-skills/).
  개인 낱말(실행할 때 자료 폴더에서 만든다, --no-personal이면 끔): 등록부·커리큘럼의 citekey, 제목의 이어진 낱말 3개, 저자 성(5자 이상),
    수집 설정의 글, research.md의 줄, settings.yaml 위치 값, git 작성자 이메일, <자료 폴더>/config/privacy-terms.txt의 줄(한 줄에 하나, #은 주석).
    개인 낱말과 그 해시는 저장소에 두지 않는다(짧은 낱말은 해시를 되돌릴 수 있다).
  바이너리(PDF·PNG·글꼴 등)는 개인 낱말·홈 경로·이메일만 본다(PDF 메타데이터·XMP, PNG 글 조각이 원문 바이트에 그대로 있다).
  shortcut: 낱말은 대소문자·NFC만 맞춰 글자 그대로 비교한다. 줄을 나눠 쓴 낱말·바꿔 쓴 표현은 못 잡는다.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

REPO = Path(__file__).resolve().parent.parent
PLACEHOLDER_USERS = {"hong", "someone", "user", "username", "name", "me", "you", "x", "alice", "bob", "runner", "example", "honggildong",
                     "이름", "홍길동", "홍", "내이름"}                       # 문서·시험의 자리 표시 이름
SAFE_EMAIL = re.compile(r"@(?:(?:[\w-]+\.)*example\.(?:org|com|net)|(?:[\w-]+\.)*[\w-]+\.(?:invalid|example|test|localhost)|users\.noreply\.github\.com)$", re.I)   # RFC 2606
FAKE_IPS = {"10.0.0.1", "192.168.0.10", "100.64.0.10"}       # 문서 예·화면 점검 도구의 가짜 주소. tests/ 안과 망 경계 주소(끝이 0·255)는 따로 뺀다
PATTERNS = {
    "home": re.compile(r"(?:/Users/|/home/|[A-Za-z]:[\\/]+Users[\\/]+)([^\s/\\\"'`<>|:;,)\]}]+)"),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "token": re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|secret_[A-Za-z0-9]{30,}|ntn_[A-Za-z0-9]{30,}"
                        r"|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})\b|-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "uuid": re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I),
    "hex32": re.compile(r"(?<![0-9A-Fa-f])[0-9a-f]{32}(?![0-9A-Fa-f])"),
    "private_ip": re.compile(r"(?<![\d.])(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}(?![\d.])"),
}
BINARY_KINDS = ("home", "email")                         # 바이너리에서 보는 일반 꼴(그 밖은 글꼴·압축 바이트에서 우연히 맞는다)
SKIP_GENERIC = ("paper-workspace/app/static/vendor/",)   # 바깥 부품 사본(해시로 고정, tools/fetch_vendor.sh): 개인 낱말만 본다
TRACKED_BAD = re.compile(r"(?:^|/)\.claude/|(?:^|/)\.codex/|(?:^|/)\.env(?:\.|$)|\.local\.[^/]+$|^library(?:/|$)|^academic-research-skills(?:/|$)")
WORD = re.compile(r"[0-9a-z가-힣]+")
TRIGRAM = re.compile(r"[0-9a-z가-힣]+ [0-9a-z가-힣]+ [0-9a-z가-힣]+")
HANGUL = re.compile(r"[가-힣]")
GENERIC = set("large language model models learning deep neural network networks agent agents llm llms based using approach analysis system systems "
              "security data study survey attack attacks defense method methods new toward towards".split())
STOP = set("a an the of for in on to and or with without from by at as is are be via using into over under how what why when can do does not no its their our your this that".split())


def mask(text):
    return f"{text[:2]}…({len(text)}자)"


def norm(s):
    return unicodedata.normalize("NFC", s).casefold()


# ── 개인 낱말(자료 폴더에서 실행할 때만 만든다) ──

def _words(title):
    return [w for w in re.findall(r"[0-9A-Za-z가-힣]+", norm(title))]


def title_shingles(title):
    """제목의 이어진 낱말 3개. 내용어(불용어가 아닌 3자 이상)가 둘 이상이고, 그 내용어가 모두 흔한 분야 낱말(GENERIC)은 아닌 것만(흔한 구는 사람을 가리키지 않는다)."""
    w = _words(title)
    out = set()
    for i in range(len(w) - 2):
        content = [x for x in w[i:i + 3] if x not in STOP and len(x) >= 3]
        if len(content) >= 2 and not set(content) <= GENERIC:
            out.add(" ".join(w[i:i + 3]))
    return out


def surname(author):
    a = str(author).strip()
    last = a.split(",")[0] if "," in a else (a.split() or [""])[-1]
    return norm(re.sub(r"[^0-9A-Za-z가-힣]", "", last))


def personal_terms(library, repo=REPO):
    """자료 폴더 → {낱말: 출처}. 파일이 없으면 그 출처는 건너뛴다(없음을 알린다)."""
    import yaml                                          # 가상환경에 있다(설정 읽기)
    terms, notes = {}, []

    def add(t, why):
        t = norm(str(t)).strip()
        if (len(t) >= 4 or (len(t) >= 3 and re.search(r"[가-힣]", t))) and t not in STOP and not re.fullmatch(r"[\d\-./: ]+", t):
            terms.setdefault(t, why)                     # 날짜·숫자만인 값은 개인 낱말이 아니다

    def values(v):
        """YAML 값(이름은 빼고 글만)."""
        if isinstance(v, dict):
            for x in v.values():
                yield from values(x)
        elif isinstance(v, list):
            for x in v:
                yield from values(x)
        elif isinstance(v, str):
            yield v

    cfg = Path(library) / "config"
    settings = {}
    try:
        settings = yaml.safe_load((cfg / "settings.yaml").read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:
        notes.append(f"settings.yaml을 읽지 못함({type(e).__name__})")
    for k in ("papers_dir", "records_dir", "results_dir", "web_dir", "notes_dir"):
        v = str(settings.get(k) or "").strip()
        if v:
            add(v, f"settings {k}")
            add(str(Path(v).expanduser()), f"settings {k}")
    records = Path(str(settings.get("records_dir") or "").strip() or Path(library) / "records").expanduser()
    papers = []
    for f, key in ((records / "registry.json", "papers"),):
        try:
            papers += json.loads(f.read_text(encoding="utf-8")).get(key) or []
        except (OSError, ValueError, AttributeError) as e:
            notes.append(f"등록부를 읽지 못함({type(e).__name__})")
    try:
        cur = yaml.safe_load((cfg / "curriculum.yaml").read_text(encoding="utf-8")) or {}
        papers += cur.get("weeks") or []
        for k in ("guide_dir", "curriculum_label"):
            if cur.get(k):
                add(cur[k], f"curriculum {k}")
        for k, v in (cur.get("notion") or {}).items():
            add(v, f"curriculum notion.{k}")
    except FileNotFoundError:
        pass
    except (OSError, yaml.YAMLError, AttributeError) as e:
        notes.append(f"curriculum.yaml을 읽지 못함({type(e).__name__})")
    for p in papers:
        if not isinstance(p, dict):
            continue
        if p.get("citekey"):
            add(p["citekey"], "citekey")
        for s in title_shingles(str(p.get("title") or "")):
            add(s, "제목")
        for a in p.get("authors") or []:
            s = surname(a)
            if len(s) >= 5 or re.search(r"[가-힣]", s) and len(s) >= 3:
                add(s, "저자 성")
    for f in sorted((cfg / "sources").glob("*.yaml")) if (cfg / "sources").is_dir() else ():
        try:
            for v in values(yaml.safe_load(f.read_text(encoding="utf-8"))):
                add(urlsplit(v).netloc if re.match(r"https?://", v) else v, f"수집 설정 {f.name}")
        except (OSError, yaml.YAMLError) as e:
            notes.append(f"수집 설정 {f.name}을 읽지 못함({type(e).__name__})")
    try:
        for line in (cfg / "research.md").read_text(encoding="utf-8").splitlines():
            line = line.strip(" -#>*\t")
            if len(line) >= 12:
                add(line, "research.md")
    except OSError:
        notes.append("research.md 없음")
    try:
        for line in (cfg / "privacy-terms.txt").read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                add(line.strip(), "privacy-terms.txt")
    except FileNotFoundError:
        pass
    try:
        r = subprocess.run(["git", "-C", str(repo), "config", "user.email"], capture_output=True, text=True)
        email = r.stdout.strip()
    except OSError:
        email = ""
    if email:
        add(email, "git 작성자 이메일")
    else:
        print("참고: git 작성자 이메일이 없어 낱말에 넣지 않았다", file=sys.stderr)
    return terms, notes


# ── 찾기 ──

def generic(text, binary=False, name=""):
    """글 → [(종류, 찾은 글, 위치)]. 자리 표시 이름·예시 도메인·가짜 주소는 뺀다(사설 주소는 tests/ 안이면 시험용 가짜로 본다)."""
    out = []
    for kind, rx in PATTERNS.items():
        if binary and kind not in BINARY_KINDS:
            continue
        for m in rx.finditer(text):
            hit = m.group(0)
            if kind == "home" and (len(m.group(1)) <= 1 or m.group(1).strip("${}").casefold() in PLACEHOLDER_USERS | {"…", "...", "*"}):
                continue
            if kind == "home" and (m.group(1).startswith(("$", "%", "{", "<")) or m.group(1) in ("Shared",)):
                continue
            if kind == "email" and SAFE_EMAIL.search(hit):
                continue
            if kind == "private_ip" and (hit in FAKE_IPS or "/tests/" in f"/{name}" or hit.rsplit(".", 1)[1] in ("0", "255")):
                continue
            out.append((kind, hit, m.start()))
    return out


def scan_text(name, text, terms, binary=False, skip_generic=False):
    """→ [(이름, 줄, 종류, 가린 글)]."""
    found = []
    low = norm(text)
    for kind, hit, pos in ([] if skip_generic else generic(text, binary, name)):
        found.append((name, text.count("\n", 0, pos) + 1 if not binary else 0, kind, mask(hit)))
    if terms:
        words = WORD.findall(low)
        tokens, trigrams = set(words), {" ".join(words[i:i + 3]) for i in range(len(words) - 2)}
        for t, why in terms.items():
            if WORD.fullmatch(t):                    # 낱말 하나: 낱말 단위로(한글은 조사가 붙으므로 앞부분도)
                hit = t in tokens or (HANGUL.search(t) and t in low)
            elif TRIGRAM.fullmatch(t) and not HANGUL.search(t):   # 제목의 이어진 낱말 3개: 글의 낱말 3개 묶음과(바깥 부품 사본은 흔한 구가 많아 보지 않는다)
                hit = not skip_generic and t in trigrams
            else:                                    # 경로·주소·문장: 글자 그대로
                hit = t in low
            if hit:
                m = re.search(r"(?<![0-9a-z가-힣])" + r"\W+".join(map(re.escape, t.split())), low)
                pos = m.start() if m else max(low.find(t), 0)
                found.append((name, low.count("\n", 0, pos) + 1 if not binary else 0, f"개인 낱말({why})", mask(t)))
    return found


def read_blob(data):
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return data.decode("latin-1"), True


def git(*args):
    r = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True)
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 실패: {r.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return r.stdout


def tracked(rev=None):
    """→ [(경로, 바이트)]. rev가 없으면 작업 트리의 추적 파일."""
    names = git("ls-tree", "-r", "-z", "--name-only", "--end-of-options", rev).decode("utf-8").split("\0") if rev else git("ls-files", "-z").decode("utf-8").split("\0")
    out = []
    for n in filter(None, names):
        if rev:
            out.append((n, git("show", "--end-of-options", f"{rev}:{n}")))
            continue
        p = REPO / n
        if p.is_symlink():
            out.append((n, os.fsencode(os.readlink(p))))      # 링크는 가리키는 경로 글을 본다(--rev와 같게)
        elif p.is_file():
            out.append((n, p.read_bytes()))
        else:
            raise SystemExit(f"추적 파일을 읽지 못함(지워졌거나 파일이 아님): {n}")
    return out


def scan_files(files, terms, prefix=""):
    """files = [(이름, 바이트)]. prefix는 zip의 공통 최상위 폴더("paper-study/" 등): 금지 자리·바깥 부품 예외는 그것을 뗀 저장소 상대 경로로 본다
    (금지 자리는 뗀 경로와 원래 이름 둘 다로 본다: 최상위 폴더 자체가 library/ 같은 금지 이름이어도 잡는다). 찍는 이름은 원래 이름."""
    found = []
    for n, data in files:
        rel = n[len(prefix):] if prefix and n.startswith(prefix) else n
        if not rel:
            continue
        if TRACKED_BAD.search(rel) or TRACKED_BAD.search(n):
            found.append((n, 0, "추적되면 안 되는 자리", mask(n)))
        text, binary = read_blob(data)
        found += scan_text(n, text, terms, binary, skip_generic=rel.startswith(SKIP_GENERIC))
        if binary and terms:                                  # 바이너리 속 UTF-8 글(PDF XMP의 한글 등)은 latin-1로는 안 맞는다
            found += [f for f in scan_text(n, data.decode("utf-8", "replace"), terms, True, skip_generic=True) if f not in found]
        found += [(n, 0, "파일 이름 " + k, v) for _, _, k, v in scan_text(n, n, terms)]
    return found


def scan_commits(rng, terms):
    fmt = "%H%x00%an <%ae>%x00%cn <%ce>%x00%B%x01"
    found = []
    recs = list(filter(str.strip, git("log", f"--format={fmt}", "--end-of-options", rng).decode("utf-8", "replace").split("\x01")))
    if not recs:
        raise SystemExit(f"검사할 커밋이 없다: {rng}(범위를 확인한다)")
    print(f"커밋 {len(recs)}개를 본다", file=sys.stderr)
    for rec in recs:
        sha, author, committer, msg = (rec.strip("\n").split("\x00") + ["", "", ""])[:4]
        for part, text in (("작성자", author), ("커미터", committer), ("메시지", msg)):
            found += [(f"commit {sha[:12]} {part}", ln, k, v) for _, ln, k, v in scan_text("", text, terms)]
    return found


def scan_zip(path, terms):
    found = []
    with zipfile.ZipFile(path) as z:
        if z.comment:
            found += [("zip 주석", 0, k, v) for _, _, k, v in scan_text("", z.comment.decode("utf-8", "replace"), terms)]
        names = [i.filename for i in z.infolist()]
        tops = {n.split("/", 1)[0] for n in names}
        if len(tops) != 1 or not all("/" in n for n in names):   # 체크섬·__MACOSX가 같이 있으면 저장소 자리를 못 정해 금지 자리를 놓친다
            shown = ", ".join(mask(t) for t in sorted(tops)[:5]) or "없음"
            raise SystemExit(f"검사 불완전: zip 맨 위에 폴더 하나만 있어야 한다(git archive --format=zip --prefix=<이름>/ 꼴). "
                             f"맨 위 항목 {len(tops)}개: {shown}")
        prefix = f"{tops.pop()}/"
        for info in z.infolist():
            found += scan_files([(info.filename, z.read(info) if not info.is_dir() else b"")], terms, prefix)
            if info.comment:
                found += [(f"{info.filename} 주석", 0, k, v) for _, _, k, v in scan_text("", info.comment.decode("utf-8", "replace"), terms)]
    return found


def library_path():
    import os
    given = os.environ.get("PAPER_STUDY_LIBRARY", "").strip()
    return Path(given).expanduser() if given else REPO / "library"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", nargs="?", default="tree", choices=("tree", "commits", "zip"))
    ap.add_argument("target", nargs="?", help="commits: 범위 · zip: 파일")
    ap.add_argument("--rev", help="tree: 이 커밋의 트리(기본: 작업 트리의 추적 파일)")
    ap.add_argument("--no-personal", action="store_true", help="개인 낱말 없이 일반 꼴만(CI)")
    args = ap.parse_args(argv)
    if args.what == "zip" and not args.target:
        ap.error("zip에는 파일을 준다")
    for v in (args.target, args.rev):
        if v and v.startswith("-"):
            ap.error(f"범위·커밋·파일이 -로 시작한다: {v}")
    try:                                                     # 개인 낱말 만들기(형식이 틀린 설정 등)부터 같은 실행 오류 경계 안
        terms, notes = ({}, []) if args.no_personal else personal_terms(library_path())
        if not args.no_personal and not terms:
            notes.append("개인 낱말이 0개다(자료 폴더를 확인한다. 일반 꼴만 보려면 --no-personal)")
        if args.what == "tree":
            files = tracked(args.rev)
            if not files:
                raise SystemExit("검사 불완전: 추적 파일이 0개다(git 저장소인지, 체크아웃이 되었는지 본다)")
            found = scan_files(files, terms)
        elif args.what == "commits":
            found = scan_commits(args.target or "HEAD", terms)
        else:
            found = scan_zip(args.target, terms)
    except SystemExit as e:
        if isinstance(e.code, int):
            raise
        print(f"실행 오류: {e.code}", file=sys.stderr)
        return 2
    except Exception as e:                                   # 예기치 않은 오류도 '찾음'(1)과 섞이지 않게. 글은 찍지 않는다(파일 내용이 들 수 있다)
        print(f"실행 오류: {type(e).__name__}", file=sys.stderr)
        return 2
    for n in notes:
        print(f"주의: {n}", file=sys.stderr)
    for name, line, kind, shown in found:
        print(f"{name}:{line}: {kind}: {shown}")
    print(f"개인 정보 검사: {len(found)}건 (개인 낱말 {len(terms)}개 사용{', 일반 꼴만' if args.no_personal else ''})")
    if notes:
        print("개인 낱말 출처를 다 읽지 못해 결과를 믿을 수 없다(위 '주의')", file=sys.stderr)
        return 2
    return 1 if found else 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):                     # Windows 파이프는 cp1252 등이라 한국어 결과 줄에서 멈췄다(종료 1이 '찾음'과 섞임)
        s.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.exit(main())
