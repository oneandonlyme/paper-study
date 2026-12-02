#!/bin/sh
# 화면 자원(PDF.js·KaTeX)을 npm 레지스트리에서 한 번 받아 app/static/vendor에 둔다.
# 네트워크는 이 설치 때만 쓴다. 서버 실행 중에는 바깥 주소를 부르지 않는다(CSP 'self').
# 무결성: 받은 tarball의 sha512를 아래 고정값과 비교하고 다르면 멈춘다.
# 이미 vendor/pdfjs·vendor/katex가 있으면 덮어쓰지 않고 멈춘다(판을 바꿀 때는 기존 폴더를 먼저 옮긴다).
set -eu

PDFJS_VERSION=6.5.438
PDFJS_SHA512=sha512-vg8Pw1x+AFKy4AMDvhuWl5cOYV8d698UoEANoFFhc79hqXDnZQqnOXoxw3HG907WHOg1JYOvLhP756boddFxpA==
KATEX_VERSION=0.19.1
KATEX_SHA512=sha512-jG8uKntjSEcm2EpQOh0XturpPuuC9r3Sq5HLHdsFdWZT27E672SF19QEi+of0/YeOy15lDgRhKvr5614uRrEfA==

HERE=$(cd "$(dirname "$0")/.." && pwd)
VENDOR="$HERE/app/static/vendor"
for d in pdfjs katex; do
  if [ -e "$VENDOR/$d" ]; then
    echo "이미 있음: $VENDOR/$d (덮어쓰지 않음)" >&2
    exit 1
  fi
done

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
cd "$TMP"
npm pack "pdfjs-dist@$PDFJS_VERSION" "katex@$KATEX_VERSION" --silent >/dev/null

check() {  # $1 파일, $2 기대 sha512(SRI 형식)
  got="sha512-$(python3 -c 'import base64,hashlib,sys; print(base64.b64encode(hashlib.sha512(open(sys.argv[1],"rb").read()).digest()).decode())' "$1")"
  if [ "$got" != "$2" ]; then
    echo "무결성 불일치: $1 ($got)" >&2
    exit 1
  fi
}
check "pdfjs-dist-$PDFJS_VERSION.tgz" "$PDFJS_SHA512"
check "katex-$KATEX_VERSION.tgz" "$KATEX_SHA512"

mkdir pdfjs katex
tar -xzf "pdfjs-dist-$PDFJS_VERSION.tgz" -C pdfjs
tar -xzf "katex-$KATEX_VERSION.tgz" -C katex

mkdir -p "$VENDOR/pdfjs/build" "$VENDOR/pdfjs/web" "$VENDOR/katex"
P=pdfjs/package
cp "$P/build/pdf.min.mjs" "$P/build/pdf.worker.min.mjs" "$VENDOR/pdfjs/build/"
cp "$P/web/pdf_viewer.mjs" "$P/web/pdf_viewer.css" "$VENDOR/pdfjs/web/"
cp -R "$P/web/images" "$VENDOR/pdfjs/web/images"
cp -R "$P/cmaps" "$P/standard_fonts" "$P/wasm" "$P/iccs" "$VENDOR/pdfjs/"
cp "$P/LICENSE" "$VENDOR/pdfjs/LICENSE"
K=katex/package
cp "$K/dist/katex.min.js" "$K/dist/katex.min.css" "$VENDOR/katex/"
cp -R "$K/dist/fonts" "$VENDOR/katex/fonts"
cp "$K/LICENSE" "$VENDOR/katex/LICENSE"

cat > "$VENDOR/VERSIONS.json" <<EOF
{
  "pdfjs-dist": {"version": "$PDFJS_VERSION", "license": "Apache-2.0", "integrity": "$PDFJS_SHA512",
                 "source": "https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-$PDFJS_VERSION.tgz"},
  "katex": {"version": "$KATEX_VERSION", "license": "MIT", "integrity": "$KATEX_SHA512",
            "source": "https://registry.npmjs.org/katex/-/katex-$KATEX_VERSION.tgz"}
}
EOF
echo "완료: $VENDOR"
