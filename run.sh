#!/bin/sh
# 논문 작업공간 로컬 서버를 켠다(기본 127.0.0.1 전용, 필요할 때만 켜고 Ctrl-C로 끈다. 상시 서비스로 등록하지 않는다).
#   ./run.sh                 → http://127.0.0.1:8765/
#   ./run.sh --port 8766     → 다른 포트
#   ./run.sh --open          → 켠 뒤 브라우저로 연다
#   ./run.sh --demo          → 시험용 고정 노트(수식)도 목록에 표시
#   ./run.sh --set-password  → LAN 모드 비밀번호 정하기(해시만 저장, 서버는 켜지 않음)
#   ./run.sh --lan [--lan-ip 192.168.x.y] → 같은 Wi-Fi의 기기에서도 열기(macOS만. README "LAN 모드")
# 서버를 끄면 실행 중인 해설도 중단되고 실행기가 interrupted로 기록한다.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
PY="$HERE/.venv/bin/python"
if [ -L "$HERE/.venv" ] || [ -L "$HERE/.venv/bin" ]; then
  echo ".venv가 링크라 실행하지 않습니다. 진짜 폴더로 바꾸거나 새 폴더에 다시 설치하세요." >&2
  exit 2
fi
if [ ! -x "$PY" ]; then
  echo "아직 설치되지 않았습니다. 먼저 ./install.sh 를 실행하세요." >&2
  exit 2
fi
cd "$HERE/paper-workspace"
exec "$PY" -m app.server "$@"
