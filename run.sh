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
# .venv 안 어디에든 링크가 있으면 켜는 순간 다른 곳의 코드를 읽으므로 실행하지 않는다. 훑지 못해도 실행하지 않는다.
# venv가 만드는 정상 링크만 뺀다: bin 바로 아래에서 bin/python과 같은 파일을 가리키는 것(python3·python3.14·𝜋thon), Linux의 lib64 -> lib
BAD=
if [ -L "$HERE/.venv" ]; then BAD=1; elif [ -d "$HERE/.venv" ]; then
  L=$(cd "$HERE/.venv" && find . -type l ! \( -path './bin/*' ! -path './bin/*/*' \) && for f in ./bin/* ./bin/.[!.]*; do
    if [ -L "$f" ] && ! [ "$f" -ef ./bin/python ]; then echo "$f"; fi; done) || L=fail
  if [ "$L" = "./lib64" ] && [ "$(readlink "$HERE/.venv/lib64")" = lib ]; then L=; fi
  [ -z "$L" ] || BAD=1
fi
if [ -n "$BAD" ]; then
  echo ".venv 안에 링크가 있거나 확인할 수 없어 실행하지 않습니다. 새 폴더에 다시 설치하세요." >&2
  exit 2
fi
if [ ! -x "$PY" ]; then
  echo "아직 설치되지 않았습니다. 먼저 ./install.sh 를 실행하세요." >&2
  exit 2
fi
cd "$HERE/paper-workspace"
exec "$PY" -m app.server "$@"
