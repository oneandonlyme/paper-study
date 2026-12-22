<div align="center">

# 논문 작업공간 (paper-study)

**영어 논문을 한국어로 읽고, 중요한 대목은 원문 그 쪽에서 바로 확인하세요.**

**한국어** | [English](README.en.md)

[![License: AGPL-3.0](https://img.shields.io/github/license/oneandonlyme/paper-study)](LICENSE)
[![Release](https://img.shields.io/github/v/release/oneandonlyme/paper-study)](https://github.com/oneandonlyme/paper-study/releases/latest)
[![test](https://github.com/oneandonlyme/paper-study/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/oneandonlyme/paper-study/actions/workflows/test.yml)
![macOS: Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-black?logo=apple)

<img src="docs/media/demo.gif" width="1000" alt="왼쪽에 논문 PDF, 오른쪽에 한국어 해설이 있다. 해설의 [사실 p.4] 표시를 누르자 PDF가 4쪽 도표로 이동하고, 번역 탭을 누르자 원문과 번역이 나란히 보인다.">

<sub>예시 논문: D. Chiba, H. Nakano, T. Koide, <a href="https://arxiv.org/abs/2609.29130">“ClaimMirage: When Self-Claims in Domain Names Change LLM Threat Judgments”</a> (arXiv:2609.29130v1), <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.<br>화면의 한국어 해설·번역은 이 프로그램으로 AI(Claude)가 만든 것이고, GIF의 화살표와 원은 누르는 곳을 보이려고 덧그렸습니다.</sub>

</div>

## 이런 분께

- 영어 논문을 한국어로 읽고 싶은 분
- AI 해설을 원문과 맞춰 보며 읽고 싶은 분
- 논문 PDF와 읽은 기록을 자기 컴퓨터에 모아 두고 싶은 분

## 주요 기능

- **바로 확인**: 원문에 있는 내용에는 `[사실-p.N]`이 붙고, 누르면 PDF가 그 쪽으로 갑니다.
- **섞이지 않게**: `[사실]` 원문 내용, `[해석]` AI의 풀이, `[배경]` 논문 밖 일반 지식을 구분해 보여 줍니다.
- **뜻이 걸릴 때**: 번역 탭에서 원문과 번역을 문단마다 나란히 봅니다. 번역만 볼 수도 있습니다. 번역이 다음 쪽으로 넘어가면 PDF도 같은 쪽으로 따라가며, 「PDF 함께 넘기기」 단추로 끌 수 있습니다.
- **궁금할 때**: 조교에게 이 논문을 묻습니다. 튜터는 내가 먼저 설명하면 한 단계씩 짚어 줍니다.
- **넓혀 읽기**: 마인드맵으로 구조를 보고, 연관 논문 탭에서 참고문헌·피인용을 찾습니다.
- **한 번 더 검증(Codex 선택)**: 다른 AI가 원문만 보고 독해 노트를 따로 검증합니다.

## 빠른 시작

준비물: Apple 칩 Mac, [Python 3.14](https://www.python.org/downloads/), 로그인한 [Claude Code](https://code.claude.com/docs/en/setup)(Claude 유료 계정 또는 API 키).

```sh
git clone https://github.com/oneandonlyme/paper-study.git
cd paper-study
./install.sh
./run.sh --open
```

브라우저에 http://127.0.0.1:8765/ 가 열리면 「PDF 올리기」로 첫 논문을 올립니다. 해설과 번역을 만들 때마다 내 Claude 계정의 사용량(API 키면 요금)이 듭니다.

git 없이 받으려면 [Releases](https://github.com/oneandonlyme/paper-study/releases/latest)의 zip을 씁니다. 자세한 순서는 [사용 설명서](docs/manual.md#받기)에 있습니다.

## 화면

<img src="docs/media/reader.png" width="1000" alt="논문 화면. 왼쪽은 PDF 4쪽의 색상 도표, 오른쪽은 쪽 번호 표시가 붙은 한국어 해설.">

<div align="center">
<img src="docs/media/mobile.png" width="300" alt="휴대폰 폭 화면의 한국어 해설. 문장 끝에 사실 p.1 표시가 있고, AI의 풀이 문장은 해석으로 따로 표시돼 있다.">
<br><sub>좁은 화면. 같은 Wi-Fi의 휴대폰에서 여는 방법은 <a href="docs/manual.md#lan-모드-macos-집-네트워크에서">LAN 모드</a>.</sub>
</div>

## 어떻게 동작하나

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture-dark.svg">
  <img src="docs/images/architecture.svg" width="640" alt="브라우저가 웹 서버에 접속하고, 웹 서버가 실행기를 부른다. 실행기만 AI 엔진(Claude Code, 선택 시 Codex·agy)을 부르고, 결과는 내 컴퓨터의 자료 폴더에 저장한다. 연관 논문 탭은 OpenAlex를 조회한다.">
</picture>
</div>

1. 「올리고 생성」을 누르면 PDF를 이 컴퓨터의 `library/` 폴더에 저장합니다.
2. 논문 원문이 내 계정의 AI 서비스로 가고, 결과는 다시 `library/`에 저장합니다.
3. 웹 화면에서 원문과 나란히 읽습니다.

- 설정해서 켜는 선택 기능(Notion 사본 등)은 그 서비스로도 보냅니다.
- 밖으로 보내면 안 되는 문서는 올리지 않습니다. 논문의 저작권과 이용 조건은 쓰는 사람이 지킵니다.
- 이 컴퓨터에서 여는 화면(127.0.0.1)은 로그인이 없으므로 **혼자 쓰는 컴퓨터에서만** 씁니다. 공용 컴퓨터에서는 같은 컴퓨터의 다른 계정도 화면을 열 수 있습니다.
- AI 결과는 중요한 문장일수록 `[사실-p.N]`을 눌러 원문에서 확인합니다. 자동 점검은 형식·쪽·숫자를 봅니다.

부분별 역할과 한 편이 처리되는 흐름은 [구성도](docs/architecture.md)에 있습니다.

## 문서

- [구성도](docs/architecture.md): 부분별 역할, 처리 흐름, 데이터가 가는 곳
- [사용 설명서](docs/manual.md): 설치, 설정, 선택 기능, 갱신·삭제, 구조
- [자주 나는 문제](docs/manual.md#자주-나는-문제)
- [계정·약관·데이터 안내](docs/manual.md#계정과-약관)
- [보안](SECURITY.md) · [다른 사람의 부품](THIRD_PARTY.md)

## 라이선스

Copyright (C) 2026 paper-study 작성자 (paper-study authors). [AGPL-3.0-only](LICENSE), 표시는 [COPYRIGHT](COPYRIGHT). 보증이 없습니다. 받은 zip에 이 판의 소스가 모두 들어 있습니다. 다시 나눠 주거나 고쳐서 열 때의 조건은 [사용 설명서](docs/manual.md#라이선스)에 있습니다.

<div align="center">

도움이 되셨다면 ⭐ 하나 부탁드립니다.

</div>
