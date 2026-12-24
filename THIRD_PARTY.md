# 다른 사람의 소프트웨어

이 프로그램 자체는 AGPL-3.0-only(`LICENSE`)이고 저작권 표시와 소스 안내는 `COPYRIGHT`에 있다. 아래 부품은 각자의 라이선스를 따른다. 판과 라이선스는 2026.12.01. 설치된 패키지의 메타데이터·LICENSE 파일(설치 폴더 `.venv`의 `*.dist-info`)과 동봉 파일을 읽어 적었다. 법률 자문이 아니다.

## 설치할 때 PyPI에서 받는 것 (이 묶음에는 들어 있지 않다)

| 이름 | 판 | 라이선스 | 쓰는 곳 |
|---|---|---|---|
| PyMuPDF | 2.1 | **AGPL-3.0 또는 Artifex 상용**(이중 라이선스) | PDF 읽기 |
| Flask | 3.1.3 | BSD-3-Clause | 웹 화면 |
| Werkzeug | 3.1.9 | BSD-3-Clause | 웹 화면 |
| Jinja2 | 3.1.6 | BSD | 간접(Flask) |
| MarkupSafe | 3.0.4 | BSD-3-Clause | 간접(Jinja2) |
| itsdangerous | 2.2.0 | BSD | 간접(Flask) |
| click | 8.5.1 | BSD-3-Clause | 간접(Flask) |
| blinker | 1.9.0 | MIT | 간접(Flask) |
| colorama | 0.4.6 | BSD | 간접(click, Windows만) |
| markdown-it-py | 4.3.0 | MIT | 노트 표시 |
| mdit-py-plugins | 0.7.0 | MIT | 노트 표시 |
| mdurl | 0.1.2 | MIT | 간접(markdown-it-py) |
| PyYAML | 6.0.3 | MIT | 설정·노트 머리말 |
| requests | 2.34.2 | Apache-2.0 | 공개 PDF 받기 |
| urllib3 | 2.8.0 | MIT | 간접(requests) |
| certifi | 2026.10.23 | MPL-2.0 | 간접(requests) |
| charset-normalizer | 3.5.2 | MIT | 간접(requests) |
| idna | 3.20 | BSD-3-Clause | 간접(requests) |

- PyMuPDF 2.x는 메타데이터에 `pymupdf4llm`·`pymupdf_layout`(내용이 없는 빈 패키지)·`onnxruntime`·`numpy`·`networkx`·`psutil`·`tabulate`도 적지만, 이 프로그램은 그 기능을 쓰지 않아 받지 않는다(`pip install --no-deps`). 그래서 `pip check`를 하면 빠졌다고 나온다.
- colorama의 라이선스는 설치하지 않고 PyPI 메타데이터로만 확인했다(Windows에서만 설치됨).
- 비상업·사용 목적 제한이 있는 라이선스는 찾지 못했다.

## 이 묶음에 들어 있는 것 (`paper-workspace/app/static/vendor/`, 고치지 않은 사본)

| 이름 | 판 | 라이선스 | 파일 |
|---|---|---|---|
| PDF.js (pdfjs-dist) | 6.5.438 | Apache-2.0 | `pdfjs/LICENSE` |
| └ CMap (Adobe) | | BSD-3-Clause 꼴 | `pdfjs/cmaps/LICENSE` |
| └ 표준 글꼴 Foxit | | BSD-3-Clause 꼴(PDFium) | `pdfjs/standard_fonts/LICENSE_FOXIT` |
| └ 표준 글꼴 Liberation Sans | | **GPL-2.0 + 글꼴 예외**(Red Hat) | `pdfjs/standard_fonts/LICENSE_LIBERATION` |
| └ ICC 프로파일 | | CC0-1.0 | `pdfjs/iccs/LICENSE` |
| └ OpenJPEG(wasm) | | BSD-2-Clause | `pdfjs/wasm/LICENSE_OPENJPEG`, `LICENSE_PDFJS_OPENJPEG` |
| └ JBIG2(wasm, PDFium) | | BSD-3-Clause 꼴, Apache-2.0 | `pdfjs/wasm/LICENSE_JBIG2`, `LICENSE_PDFJS_JBIG2` |
| └ qcms(wasm) | | MIT | `pdfjs/wasm/LICENSE_QCMS`, `LICENSE_PDFJS_QCMS` |
| └ QuickJS(wasm) | | MIT | `pdfjs/wasm/LICENSE_QUICKJS`, `LICENSE_PDFJS_QUICKJS` |
| KaTeX | 0.19.1 | MIT | `katex/LICENSE` |
| └ KaTeX 글꼴 | | SIL OFL 1.1(글꼴 파일 안에 적힘) | `katex/fonts/` |

출처와 무결성 값은 `vendor/VERSIONS.json`, 받는 방법은 `paper-workspace/tools/fetch_vendor.sh`(npm의 공식 패키지, SHA-512 확인).

## 설명 문서의 화면 자료 (`docs/media/`, `docs/example/`)

`docs/media/`의 `demo.gif`·`reader.png`·`translation.png`·`mindmap.png`·`mobile.png`(2026.12.25. 다시 갈무리)와 예시 노트 `docs/example/explain-claimmirage.md`에는 아래 논문의 내용이 보인다. 그 논문 부분은 AGPL-3.0이 아니라 **CC BY 4.0**을 따른다.

- 저작자: Daiki Chiba, Hiroki Nakano, Takashi Koide
- 저작물: "ClaimMirage: When Self-Claims in Domain Names Change LLM Threat Judgments", arXiv:2609.29130v1. https://arxiv.org/abs/2609.29130
- 라이선스: CC BY 4.0. https://creativecommons.org/licenses/by/4.0/ (초록 페이지의 표시를 2026.12.21. 확인)
- 바꾼 것: 프로그램 화면에 일부만 보이게 화면을 갈무리했고, AI(Claude)가 만든 한국어 번역·해설·핵심 표시를 함께 보이며, GIF에는 누르는 곳 표시(화살표·원)를 덧그렸다. 예시 노트는 AI(Claude)가 이 논문을 한국어로 풀어 쓴 해설 노트이고, 머리말에서 PDF 위치 한 줄을 빼고 맨 위에 안내를 붙인 것 말고는 프로그램이 만든 그대로다. 저자가 확인하거나 보증한 것이 아니다.

## 함께 줄 때 알아 둘 것

- **PyMuPDF(AGPL-3.0)**: 이 프로그램도 AGPL-3.0이라 조건이 같다. 고친 판을 네트워크로 다른 사람이 쓰게 하면(예: `--lan`으로 다른 사람에게 열기) 그 사람에게 고친 소스를 받을 길을 알려야 한다(AGPL 13조).
- **Apache-2.0·MIT·BSD·MPL-2.0·CC0·OFL** 부품은 저작권 표시와 라이선스 글을 남기는 조건이다. 동봉 부품의 LICENSE 파일을 지우지 않는다.
- **Liberation Sans 글꼴(GPL-2.0 + 글꼴 예외)**: 프로그램과 합쳐진 코드가 아니라 따로 놓인 글꼴 파일이고, 이 글꼴로 만든 문서는 GPL이 되지 않는다(예외 a). 글꼴 파일 자체를 다시 나눠 줄 때는 GPL-2.0 조건이 붙는다. 원본은 PDF.js 배포본에 든 그대로다.
- Claude Code와 Codex는 들어 있지 않다. 각자 설치하고 각 회사의 약관을 따른다.
