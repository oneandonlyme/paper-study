"""설치(install.sh·install.bat이 부른다). 가상환경(.venv)을 만들고 고정 판을 받고 자료 폴더를 만든다.

여러 번 실행해도 된다: 있는 자료·설정은 지우거나 덮어쓰지 않는다. 이 설치 폴더와 자료 폴더 밖의 파일·시스템·셸 설정은 고치지 않는다
(--with-skills를 주었을 때만 Claude Code 스킬 폴더에 새 폴더를 만든다). 관리자 권한을 쓰지 않는다."""
import argparse
import datetime
import errno
import json
import os
import platform
import shlex
import shutil
import struct
import subprocess
import sys
import traceback
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import support_log as slog  # noqa: E402
from support_log import paper_os  # noqa: E402

ROOT = slog.ROOT
WINDOWS = os.name == "nt"
PYTHON = (3, 14)
FOLDERS = {"papers": "papers_dir", "records/runs": "records_dir", "results/runs": "results_dir", "notes": "notes_dir", "web": "web_dir"}   # 자료 폴더 안 기본 자리 → 그 자리를 바꾸는 설정 칸
SETTINGS_FILES = ("settings.yaml", "research.md", "codebook.md", "venues.yaml", "assistants.yaml")
ISOLATED = ("-I", "-X", "utf8")                           # 지금 폴더의 모듈을 부르지 않고(-I), 글은 UTF-8로(-I면 PYTHONUTF8이 무시된다)
SKILLS = ("paper-read", "paper-verify", "paper-explain")
MAX_PATH_CHARS = 80                                        # Windows 경로 전체 260자 안에 실행 기록이 들어가게
CLAUDE_HELP = "https://code.claude.com/docs/en/setup"
CODEX_HELP = "https://learn.chatgpt.com/docs/codex/cli"           # 옛 developers.openai.com/codex/cli가 영구 이동(308)한 곳
LINUX_WHEELS = ("x86_64", "aarch64")                               # PDF 부품(PyMuPDF) Linux wheel: manylinux_2_28(glibc 2.28 이상)의 이 둘만
VC_HELP = "https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist"


Stop = slog.Stop


def say(text):
    """화면에만 보인다(기록은 log)."""
    print(text, flush=True)


def log(code, **facts):
    slog.write("install", code, **facts)


def check_system():
    v = sys.version_info
    say(f"Python {platform.python_version()} {platform.machine()} · {platform.platform()}")
    log("BEGIN", **slog.system())
    if (v.major, v.minor) != PYTHON:
        raise Stop("PYTHON_VERSION", f"Python {PYTHON[0]}.{PYTHON[1]}이(가) 필요합니다(지금 {v.major}.{v.minor}). python.org에서 {PYTHON[0]}.{PYTHON[1]}을 설치하고 다시 실행하세요.")
    if struct.calcsize("P") != 8:
        raise Stop("PYTHON_BITS", "64비트 Python이 필요합니다. python.org에서 64-bit 설치 파일로 다시 설치하세요.")
    if WINDOWS:
        build = sys.getwindowsversion().build
        if build < 17763:
            raise Stop("WINDOWS_OLD", f"Windows 10 1809(빌드 17763) 이상이 필요합니다(지금 빌드 {build}).")
        check_windows_place(ROOT)
    if paper_os.IS_LINUX:
        check_linux()


def check_linux(libc=platform.libc_ver, machine=platform.machine):
    """Linux: 잠금 목록의 PDF 부품을 받을 수 있는 C 라이브러리(glibc 2.28 이상)·CPU인지. 아니면 받기 전에 멈춘다(받다가 알 수 없는 오류가 나지 않게)."""
    lib, ver = libc()
    nums = tuple(int(x) for x in ver.split(".")[:2] if x.isdigit())
    if lib != "glibc" or nums < (2, 28) or machine() not in LINUX_WHEELS:
        raise Stop("LINUX_PARTS", f"이 Linux에 맞는 PDF 부품(PyMuPDF)이 없습니다({lib or 'musl 등'} {ver or '?'}, {machine()}). glibc 2.28 이상의 x86_64·aarch64 배포판"
                   "(Ubuntu 20.04·Debian 10 이상 등)에서 설치하세요. Alpine(musl)은 지원하지 않습니다.")


def under(path, folder):
    try:
        return Path(path).resolve().is_relative_to(Path(folder).resolve())
    except OSError:
        return False


def check_windows_place(path):
    """Windows: 이 계정만 보는 사용자 폴더 안, OneDrive 밖, 짧은 경로, 명령 창이 뜻을 바꾸는 글자 없음."""
    home = os.environ.get("USERPROFILE") or str(Path.home())
    if not under(path, home):
        raise Stop("PLACE_OUTSIDE_HOME", f"설치 폴더를 사용자 폴더 안으로 옮긴 뒤 다시 실행하세요. 예: {home}\\paper-study (다른 계정도 볼 수 있는 곳에는 설치하지 않습니다)")
    for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(key) and under(path, os.environ[key]):
            raise Stop("PLACE_ONEDRIVE", f"설치 폴더가 OneDrive 안에 있습니다. 동기화가 파일을 잡고 있으면 고장 납니다. OneDrive 밖으로 옮기세요. 예: {home}\\paper-study")
    if len(str(path)) > MAX_PATH_CHARS:
        raise Stop("PLACE_LONG", f"설치 폴더 경로가 너무 깁니다({len(str(path))}자, 최대 {MAX_PATH_CHARS}자). 짧은 곳으로 옮기세요. 예: {home}\\paper-study")
    bad = sorted(set('&%^!"') & set(str(path)))
    if bad:
        raise Stop("PLACE_CHARS", f"설치 폴더 이름에 쓸 수 없는 글자가 있습니다: {' '.join(bad)} . 폴더 이름을 바꾸세요.")


def library():
    given = os.environ.get("PAPER_STUDY_LIBRARY", "").strip()
    lib = Path(given).expanduser() if given else ROOT / "library"
    if not lib.is_absolute():
        raise Stop("LIBRARY_RELATIVE", "PAPER_STUDY_LIBRARY는 절대 경로여야 합니다.")
    if WINDOWS:
        check_windows_place(lib if given else ROOT)
    return lib


def venv_python():
    return ROOT / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def run(argv, **kw):
    return subprocess.run([str(a) for a in argv], capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def link_stop(p):
    return Stop("LINK", f"링크(바로 가기 폴더·정션)이거나 확인할 수 없어 쓰지 않습니다: {p} . 진짜 폴더·파일로 바꾸거나 다른 곳으로 옮기고 다시 실행하세요.")


def refuse_links(*places):
    """쓰거나 실행할 자리가 링크·정션이면 다른 곳에 쓰거나 다른 것을 실행하게 되므로 멈춘다."""
    for p in places:
        if paper_os.is_link(p):
            raise link_stop(p)


def venv_link(venv):
    """venv 안의 링크(정션 포함) 하나. 없으면 None. macOS·Linux venv가 만드는 정상 링크(bin 바로 아래에서 bin/python과 같은 파일을 가리키는
    python3·python3.14·𝜋thon 등, Linux의 lib64 -> lib)는 뺀다. 훑지 못하면 Stop."""
    def fail(e):
        raise Stop("LINK", f".venv 안을 확인할 수 없어 쓰지 않습니다({type(e).__name__}). .venv 폴더를 지우고 다시 실행하세요(자료는 library에 따로 있어 그대로입니다).")
    for top, dirs, files in os.walk(venv, onerror=fail):
        for name in dirs + files:
            p = os.path.join(top, name)
            normal = not WINDOWS and ((top == os.path.join(venv, "bin") and os.path.realpath(p) == os.path.realpath(os.path.join(venv, "bin", "python")))
                                      or (top == str(venv) and name == "lib64" and os.path.islink(p) and os.readlink(p) == "lib"))
            if paper_os.is_link(p) and not normal:
                return p
    return None


def make_venv():
    py = venv_python()
    refuse_links(ROOT / ".venv")
    link = venv_link(ROOT / ".venv") if (ROOT / ".venv").exists() else None    # 기존 venv를 실행하거나 pip에 넘기기 전에 안 전부(site-packages·패키지 폴더·Scripts …)
    if link:
        raise link_stop(link)
    if py.exists():
        r = run([py, *ISOLATED, "-c", "import sys; print('%d.%d' % sys.version_info[:2])"])
        if r.returncode == 0 and r.stdout.strip() == f"{PYTHON[0]}.{PYTHON[1]}":
            log("VENV_KEPT")
            return say("가상환경: 있음(.venv)")
        if r.returncode == 0:
            raise Stop("VENV_OTHER", f".venv가 다른 Python({r.stdout.strip()})으로 만들어져 있습니다. .venv 폴더를 지우고 다시 실행하세요(자료는 library에 따로 있어 그대로입니다).")
    say("가상환경을 만듭니다(.venv)")
    r = run([sys.executable, *ISOLATED, "-m", "venv", ROOT / ".venv"])
    if r.returncode != 0:
        print("\n".join((r.stderr or r.stdout).strip().splitlines()[-5:]), file=sys.stderr)
        if paper_os.IS_LINUX and "ensurepip" in (r.stderr or r.stdout):
            raise Stop("VENV_FAILED", "가상환경 도구가 없습니다. Debian·Ubuntu는 python3.14-venv 패키지를 설치한 뒤(예: sudo apt install python3.14-venv) 다시 실행하세요.",
                       exit=r.returncode)
        raise Stop("VENV_FAILED", "가상환경(.venv)을 만들지 못했습니다. 디스크 공간과 백신 차단 여부를 확인하고 다시 실행하세요.", exit=r.returncode)
    log("VENV_MADE")


def install_packages():
    say("부품을 받습니다(인터넷 필요, 몇 분 걸릴 수 있음). 판과 해시가 고정된 것만 받습니다")
    env = {k: v for k, v in os.environ.items() if k not in ("PIP_USER", "PIP_TARGET", "PIP_PREFIX", "PYTHONPATH", "PYTHONHOME")}
    r = run([venv_python(), *ISOLATED, "-m", "pip", "install", "--no-deps", "--only-binary=:all:", "--require-hashes", "--no-cache-dir",
             "--disable-pip-version-check", "--no-input", "-r", ROOT / "requirements.lock.txt"], env=env)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).strip().splitlines()[-8:]
        print("\n".join(tail), file=sys.stderr)
        text = " ".join(tail)
        facts = {"exit": r.returncode, "part": next((f"{n}=={v}" for n, v in slog.parts().items() if f"{n}=={v}" in text), None)}
        if "THESE PACKAGES DO NOT MATCH THE HASHES" in text:
            raise Stop("PIP_HASH", "받은 부품이 정해 둔 것과 다릅니다(해시 불일치). 설치하지 않았습니다. README의 '자주 나는 문제' 절을 보세요(기록은 support-log.txt).", **facts)
        if "No matching distribution" in text and "connection" not in text.lower():
            raise Stop("PIP_NO_MATCH", "이 컴퓨터에 맞는 부품이 없거나 받을 수 없습니다(64비트 Windows, Apple 칩 macOS, glibc 2.28 이상의 x86_64·aarch64 Linux를 지원합니다). README의 '자주 나는 문제' 절을 보세요(기록은 support-log.txt).", **facts)
        raise Stop("PIP_FAILED", "부품을 받지 못했습니다. 인터넷 연결(회사·학교 망이면 pypi.org 차단 여부)을 확인하고 다시 실행하세요.", **facts)
    r = run([venv_python(), *ISOLATED, "-c", "import flask, markdown_it, mdit_py_plugins, yaml, requests, pymupdf; print(pymupdf.VersionBind if hasattr(pymupdf, 'VersionBind') else 'ok')"])
    if r.returncode != 0:
        last = (r.stderr.strip().splitlines() or [""])[-1]
        if WINDOWS and "pymupdf" in r.stderr and "DLL" in r.stderr:
            raise Stop("PARTS_DLL", "PDF 부품을 열지 못했습니다. Microsoft Visual C++ 재배포 패키지(x64)가 없을 때 나는 오류입니다. Microsoft 공식 안내에서 x64를 설치하고 "
                       f"다시 실행하세요(설치할 때 관리자 확인이 나올 수 있습니다): {VC_HELP}")
        raise Stop("PARTS_BROKEN", f"받은 부품을 열지 못했습니다: {last[:200]}")
    log("PARTS_OK")
    say("부품: 설치됨")


def make_file(path, text):
    """없을 때만 만든다 → 만들었는지. 쓰다 실패하면 반쪽 파일을 남기지 않는다(남으면 다음 설치가 '있는 파일'로 본다)."""
    try:
        f = paper_os.open_text(path, "x")
    except FileExistsError:
        return False
    try:
        with f:
            f.write(text)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return True


def given_places(lib):
    """settings.yaml에 값을 적은 위치 칸 이름들(그 칸의 기본 폴더는 만들지 않는다). 설치 Python에는 yaml이 없어 가상환경으로 읽는다.
    읽지 못하면 빈 집합이라 기본 폴더를 만든다(빈 폴더라 해가 없고, 틀린 설정은 바로 뒤 check_settings가 멈추고 알린다)."""
    code = ("import sys, yaml; d = yaml.safe_load(open(sys.argv[1], encoding='utf-8')) or {}\n"
            "print(*[k for k, v in d.items() if isinstance(v, str) and v.strip()] if isinstance(d, dict) else [])")
    try:
        r = run([venv_python(), *ISOLATED, "-c", code, lib / "config" / "settings.yaml"])
    except OSError:                                        # 가상환경이 없을 때(설치 순서상 시험에서만)
        return set()
    return set(r.stdout.split()) if r.returncode == 0 else set()


def make_library(lib):
    new = not lib.exists()
    refuse_links(lib)

    def folder(d):
        refuse_links(*[lib.joinpath(*Path(d).parts[:n]) for n in range(1, len(Path(d).parts) + 1)])
        try:
            (lib / d).mkdir(parents=True, exist_ok=True)
        except (FileExistsError, NotADirectoryError):
            raise Stop("LIBRARY_FILE", f"자료 폴더 자리에 같은 이름의 파일이 있습니다: {lib / d} . 그 파일을 다른 곳으로 옮기고 다시 실행하세요.")

    folder("config")
    link = paper_os.find_link(lib, lib / "config")                   # 설정을 쓰기 전에
    if link:
        refuse_links(link)
    if new and not WINDOWS:
        lib.chmod(0o700)
    paper_os.trust(lib)
    made = []
    for n in SETTINGS_FILES:
        if make_file(lib / "config" / n, (ROOT / "config" / "examples" / n).read_text(encoding="utf-8")):
            made.append(n)
    given = given_places(lib)
    for d, key in FOLDERS.items():
        if key not in given:
            folder(d)
    link = paper_os.find_link(lib, lib / "records", lib / "web", lib / "config")
    if link:
        refuse_links(link)
    registry = lib / "records" / "registry.json"
    if "records_dir" not in given and make_file(registry, json.dumps({"generated_at": datetime.date.today().isoformat(), "count": 0, "papers": []})):
        made.append(registry.name)
    log("LIBRARY_OK")
    say(f"자료 폴더: {lib} ({'새로 만듦: ' + ', '.join(made) if made else '있던 것 그대로'})")


def check_settings(lib):
    env = dict(os.environ, PAPER_STUDY_LIBRARY=str(lib))
    code = "import sys; sys.path.append(sys.argv[1]); from paper_paths import SETTINGS as s; print(s['claude_command']); print(s['codex_command'])"
    r = run([venv_python(), *ISOLATED, "-c", code, ROOT / "config"], env=env)
    if r.returncode != 0:
        raise Stop("SETTINGS", "설정 파일을 읽지 못했습니다: " + (r.stderr.strip().splitlines() or ["이유 없음"])[-1])
    return r.stdout.splitlines()


def records_registry(lib):
    """설정이 정한 기록 폴더(check_settings가 이미 검사함)에 등록부가 없으면 빈 등록부를 새 파일로 만든다(관심 논문 추가가 쓴다)."""
    env = dict(os.environ, PAPER_STUDY_LIBRARY=str(lib))
    r = run([venv_python(), *ISOLATED, "-c", "import sys; sys.path.append(sys.argv[1]); from paper_paths import RECORDS; print(RECORDS)", ROOT / "config"], env=env)
    if r.returncode != 0:
        raise Stop("SETTINGS", "설정 파일을 읽지 못했습니다: " + (r.stderr.strip().splitlines() or ["이유 없음"])[-1])
    records = Path(r.stdout.strip().splitlines()[-1])
    paper_os.trust(records)
    if make_file(records / "registry.json", json.dumps({"generated_at": datetime.date.today().isoformat(), "count": 0, "papers": []})):
        say(f"등록부: 새로 만듦({records / 'registry.json'})")


def cli_version(command):
    """→ (화면에 보일 판 글 또는 None(없음), 기록에 남길 판 번호). 모델을 부르지 않는다."""
    if not shutil.which(command):
        return None, "none"
    try:
        line = (paper_os.cli_version(command).splitlines() or ["판을 알 수 없음"])[0][:80]
        return line, slog.cli_number(line)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return f"찾았으나 실행하지 못했습니다({type(e).__name__}). 터미널에서 {Path(command).name} --version을 직접 실행해 보세요", "failed"


def check_clis(claude, codex):
    os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"   # Windows에서 지금 폴더의 실행 파일을 집지 않게
    v, claude_no = cli_version(claude)
    if v:
        say(f"Claude Code: {v} (로그인은 터미널에서 claude를 한 번 실행해 확인하세요)")
    else:
        say(f"주의: Claude Code를 찾지 못했습니다. 해설·번역·조교 등 AI 기능에 꼭 필요합니다. 공식 안내대로 설치하고 로그인하세요: {CLAUDE_HELP}")
    v, codex_no = cli_version(codex)
    log("CLI", claude=claude_no, codex=codex_no)
    say(f"Codex: {v}" if v else f"Codex: 없음(선택 사항. 검증 노트와 Codex 조교만 쓰지 못합니다. 쓰려면: {CODEX_HELP})")


def doctor(lib):
    """설치 끝에 환경 점검(./paper-run doctor, 모델 호출 없음)을 한 번 보인다. 결과가 나빠도 설치는 끝난 것이다(고칠 것을 알린다)."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")} | {"PAPER_STUDY_LIBRARY": str(lib)}
    try:   # -I는 스크립트 폴더도 import 경로에서 빼므로(실행기가 옆 모듈을 못 찾는다) -E·-s로 환경변수·사용자 site만 막는다
        r = run([venv_python(), "-E", "-s", "-X", "utf8", ROOT / "paper-pipeline" / "scripts" / "paper_run.py", "doctor"], env=env, timeout=120)
    except (OSError, subprocess.SubprocessError) as e:
        log("DOCTOR", exit="failed")
        return say(f"환경 점검을 하지 못했습니다({type(e).__name__}). 나중에 ./paper-run doctor로 확인하세요.")
    log("DOCTOR", exit=r.returncode)
    say("환경 점검(./paper-run doctor):\n" + "\n".join("  " + line for line in (r.stdout or r.stderr).strip().splitlines()))


def install_skills():
    """Claude Code 스킬 폴더에 이 설치 폴더의 경로를 채운 사본을 둔다(있으면 고치지 않는다)."""
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "skills"
    command = f'"{ROOT / "paper-run.bat"}"' if WINDOWS else shlex.quote(str(ROOT / "paper-run"))
    for name in SKILLS:
        text = (ROOT / "paper-pipeline" / "skills" / name / "SKILL.md").read_text(encoding="utf-8").replace("{{PAPER_RUN}}", command)
        dest = base / name / "SKILL.md"
        if dest.exists() or paper_os.is_link(dest) or paper_os.is_link(base / name):
            same = dest.is_file() and dest.read_text(encoding="utf-8") == text
            say(f"스킬 {name}: " + ("이미 연결됨" if same else f"같은 이름이 있어 그대로 두었습니다({dest})"))
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        paper_os.trust(base)
        make_file(dest, text)
        log("SKILLS")
        say(f"스킬 {name}: 연결함({dest.parent})")


def main(argv=None):
    if WINDOWS:
        for s in (sys.stdout, sys.stderr):
            s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="논문 작업공간 설치")
    ap.add_argument("--with-skills", action="store_true", help="Claude Code 스킬(/paper-read·/paper-verify·/paper-explain)을 연결한다(홈의 Claude Code 스킬 폴더에 새로 만든다)")
    args = ap.parse_args(argv)
    try:
        check_system()
        lib = library()
        make_venv()
        install_packages()
        make_library(lib)
        check_clis(*check_settings(lib))
        records_registry(lib)
        doctor(lib)
        if args.with_skills:
            install_skills()
    except Stop as e:
        print(f"\n[멈춤] {e}", file=sys.stderr)
        log(e.code, **e.facts)
        return 1
    except Exception as e:
        if isinstance(e, OSError) and e.errno == errno.ELOOP:  # paper_os가 링크·허용 밖이라 거절한 것
            print(f"\n[멈춤] 링크(바로 가기 폴더·정션)가 있거나 쓰는 자리를 확인할 수 없어 쓰지 않았습니다: {e}", file=sys.stderr)
            log("LINK")
            return 1
        traceback.print_exc()                              # 원문은 화면에만
        slog.error(e, "install")
        print(f"\n[멈춤] 설치 중 예상하지 못한 오류가 났습니다({type(e).__name__}). 다시 실행해도 되고(자료는 그대로입니다), 계속되면 README의 '자주 나는 문제' 절을 보세요(기록은 {slog.LOG.name}).", file=sys.stderr)
        return 1
    log("DONE")
    say("설치가 끝났습니다. 켜기: " + ("start.bat을 두 번 누릅니다" if WINDOWS else "./run.sh"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
