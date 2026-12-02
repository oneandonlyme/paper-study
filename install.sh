#!/bin/sh
# 설치(macOS). 이 폴더의 .venv와 자료 폴더(library)만 만든다. 여러 번 실행해도 된다. 자세한 것은 README.md
#   ./install.sh                 설치
#   ./install.sh --with-skills   Claude Code 스킬도 연결(홈의 Claude Code 스킬 폴더에 새로 만든다)
#   PYTHON=/경로/python3.14 ./install.sh     쓸 Python 지정
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
go() {
  P=$1; shift
  command -v "$P" >/dev/null 2>&1 || return 0
  "$P" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 14))' 2>/dev/null || return 0
  exec "$P" -B "$HERE/setup/install.py" "$@"
}
if [ -n "${PYTHON:-}" ]; then
  go "$PYTHON" "$@"
else
  go python3.14 "$@"
  go python3 "$@"
fi
echo "[멈춤] Python 3.14를 찾지 못했습니다. https://www.python.org/downloads/ 에서 설치하거나 PYTHON=/경로/python3.14 ./install.sh 로 지정하세요." >&2
exit 1
