<div align="center">

# paper-study

**Read English papers in Korean, and check the claims that matter on the exact page of the original.**

[한국어](README.md) | **English**

[![License: AGPL-3.0](https://img.shields.io/github/license/oneandonlyme/paper-study)](LICENSE)
[![Release](https://img.shields.io/github/v/release/oneandonlyme/paper-study)](https://github.com/oneandonlyme/paper-study/releases/latest)
[![test](https://github.com/oneandonlyme/paper-study/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/oneandonlyme/paper-study/actions/workflows/test.yml)
![macOS: Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-black?logo=apple)

[What it does](#what-it-does) · [Screens](#screens) · [Getting started](#getting-started) · [Time and cost](#time-and-cost) · [Troubleshooting](#troubleshooting) · [Manual (Korean)](docs/manual.md)

<img src="docs/media/demo.gif" width="1000" alt="A paper PDF on the left and a Korean explanation on the right. After the key-points box at the top, the reader clicks “key points only” and only the highlighted sentences remain. Clicking p.4 at the end of a sentence moves the PDF to page 4, and the translation tab shows the original and Korean side by side.">

<sub>Sample paper: D. Chiba, H. Nakano, T. Koide, <a href="https://arxiv.org/abs/2609.29130">“ClaimMirage: When Self-Claims in Domain Names Change LLM Threat Judgments”</a> (arXiv:2609.29130v1), <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.<br>The Korean explanation, translation and key points were generated with this app by AI (Claude); the pointer and circle in the GIF were added to show clicks.</sub>

</div>

**Built for Korean-speaking researchers**: the interface and all AI output are in Korean. The table under [Screens](#screens) gives the English meaning of each button.

## What it does

Upload one English paper PDF and you get, in order:

1. **A Korean explanation** in 8 sections (basic info, background, theory and terms, method, results, key findings, limitations, link to my research). The 6-page sample took about a minute.
2. **Key points**: a box at the top (the problem · what they did · results · caveats · what to use in my research), with key sentences highlighted in yellow.
3. **A translation, on request**: the body text, section headings and figure and table captions, paragraph by paragraph, side by side with the original.
4. **More study tools**: a Q&A assistant, a tutor, a mind map, related papers.

Content from the paper carries a page tag such as `p.4`; click it and the PDF on the left moves to that page. AI interpretation (「AI 해석」) and outside background (「배경」) are marked separately. Before saving, the program checks that every page number is within the paper's range and that the numbers in each fact sentence appear verbatim in that page's text; only results that pass are saved. Whether the meaning is right is for you to check against the original.

To see a result before installing, open the [sample explanation note](docs/example/explain-claimmirage.md) (Korean), made from the same paper as the GIF.

## Who it is for

- Researchers who want to skim English papers in Korean and check the important parts in the original
- Readers who like to verify AI explanations against the source page
- Anyone who wants papers and reading notes kept together on their own computer

## Screens

<img src="docs/media/reader.png" width="1000" alt="Paper screen. PDF page 2 on the left; on the right the explanation tab with the key-points box at the top, the “key points only” button pressed, and highlighted key sentences.">

<img src="docs/media/translation.png" width="1000" alt="Translation tab. PDF page 4 on the left; on the right the English paragraphs of that page and their Korean translation side by side.">

<details>
<summary><b>Mind map and phone screens</b></summary>

<img src="docs/media/mindmap.png" width="1000" alt="Mind map tab. The paper title in the center with 8 section branches; the expanded key-findings branch shows items tagged with fact p.N and interpretation.">

<img src="docs/media/mobile.png" width="300" alt="Explanation tab at phone width, with the five-part key-points box and the AI interpretation tag at the end of a sentence.">

</details>

| Korean label | Meaning |
|---|---|
| 해설 · 번역 · 조교 · 마인드맵 · 연관 논문 · 튜터 | Explanation · Translation · Assistant · Mind map · Related papers · Tutor (tabs) |
| 핵심 요약 · 핵심만 보기 · 전체 보기 | Key points box · Key points only · Show all |
| `p.N` · AI 해석 · 배경 | From page N of the paper · AI interpretation · Outside background |
| 원문·번역 나란히 · 번역만 · PDF 함께 넘기기 · 폭 맞춤 | Side by side · Translation only · Scroll the PDF along · Fit width |
| PDF 파일 고르기 · 올리고 생성 · 보기 · 결과 열기 | Choose PDF file · Upload and generate · View · Open result |
| 번역 생성 · 묻기 · 지도 만들기 · 확인받기 | Generate translation · Ask · Make map · Get feedback |
| 읽은 논문 비교 · 연구 아이디어 · AI 모델 설정 | Compare read papers · Research ideas · AI model settings |

## Getting started

If you already have Python 3.14 and a signed-in Claude Code:

```sh
git clone https://github.com/oneandonlyme/paper-study.git
cd paper-study
./install.sh
./run.sh --open
```

### Requirements

You check these in Terminal (a window where you type commands): press Command+Space, type “Terminal”, press Enter. Paste each grey line and press Enter.

| What | Where | How to check |
|---|---|---|
| Apple silicon Mac | Apple menu → About This Mac | “Chip” starts with `Apple M…` |
| 1 GB free disk space | System Settings → General → Storage | The free space shown there |
| Python 3.14 | [Python 3.14 latest release page](https://www.python.org/downloads/latest/python3.14/) → Files → “Download macOS installer” (the big button on the python.org front page is a different version) | `python3.14 --version` → `Python 3.14.…` |
| Claude Code | `curl -fsSL https://claude.ai/install.sh \| bash` ([setup guide](https://code.claude.com/docs/en/setup)) | In a **new** terminal, `claude --version` → `2.1.… (Claude Code)`; then run `claude` and sign in through the browser (separate from signing in to claude.ai on the web). When sign-in is done, press Control+C twice to quit Claude; once the line ends with `%`, go on |
| A paid Claude plan or an API key | Pro, Max, Ultra, Team or Enterprise plan, or a Claude Console API key | The `claude` sign-in above succeeds |

The program itself is free. AI usage comes from your Claude plan's usage limit, or is billed to your API key. For Linux, see the [manual](docs/manual.md#준비물).

### Before you start

- PDFs and results stay in the `library/` folder on your computer.
- When you make explanations or translations, or use the assistant or tutor, the paper's text and what you write go to the AI service on your own account (Claude by default). Upload only documents you may send to that service; you are responsible for each paper's copyright and terms of use.
- The related-papers tab sends titles and DOIs to OpenAlex.
- The screen opens without a login, so use it on a computer only you use; on a shared computer, other accounts on the same machine could open it.

Accounts, terms and usage limits are described in the manual under [계정과 약관](docs/manual.md#계정과-약관) (Korean).

### Step by step

1. **Terminal**: keep using the Terminal window you opened for the requirements (if you closed it, open it again as above). The line should end with `%`; if you see the Claude prompt, press Control+C twice to quit it ([terminal guide](https://code.claude.com/docs/en/terminal-guide)).
2. **Download**: get `paper-study-v….zip` from [Releases](https://github.com/oneandonlyme/paper-study/releases/latest), double-click it in Finder, and move the new folder whose name starts with `paper-study` where you want it. In Terminal, type `cd ` (with a space), drag the folder onto the window, and press Enter. `ls` should list `install.sh`, `run.sh` and `paper-run` among other files; on a Mac you use these three (the `.bat` files and the HTML install guides are Windows reference material). With git, use the first two lines above instead; macOS may show a dialog to install developer tools first.
3. **Install**: `./install.sh`. It creates `.venv` and `library/` inside this folder; it took about 30 seconds on the test Mac. It should end with `점검 결과: Claude를 쓸 수 있다` (“Claude is usable”) and `설치가 끝났습니다. 켜기: ./run.sh` (“Installation finished”).
4. **Start**: `./run.sh --open`. The list screen opens at http://127.0.0.1:8765/. Keep this terminal window open while you use it.
5. **First paper**: in the 「해설 생성」 (Generate explanation) panel, click 「PDF 파일 고르기」 and pick a PDF. A citekey (a short name for the paper) is filled in; when 「✓ 쓸 수 있는 citekey」 (citekey is usable) appears, click 「올리고 생성」. The 「작업」 (Jobs) panel shows the stages and elapsed time; when it finishes, click 「결과 열기」 or 「보기」. Make a translation from the 「번역」 tab with 「번역 생성」.
6. **Stop and restart**: press Control+C in that terminal window to stop. Next time, `cd` into the folder again and run `./run.sh --open`. Your papers and notes are in `library/`; copy it before deleting or moving the folder. Updating is described under [갱신·삭제](docs/manual.md#갱신삭제).

## Time and cost

Real runs on the 6-page sample paper with the default model (`opus`), one run each:

| Task | Time | AI calls | Reported cost | Measured · model |
|---|---|---|---|---|
| Explanation | 59 s | 1 | $0.3284 | 2026.12.21. · `claude-opus-5-5` |
| Key points | 5 s | 2 | $0.1404 | 2026.12.25. · `claude-opus-5-6` |
| Translation | 3 min 18 s | 9 | $1.2477 | 2026.12.21. · `claude-opus-5-5` |

Key points needed a second call because the first answer failed the format check; the translation was glossary 1 + page chunks 7 + retry 1. Longer papers take more time and cost more. The explanation and translation were measured before key points were added; today, key points follow automatically when an explanation passes its check. On a subscription this uses your plan's usage limit; with an API key it is billed.

| Feature | Calls AI | What leaves your computer |
|---|---|---|
| Explanation | 1 (+1 if the check fails) | Paper text → your AI account |
| Key points | 1 (+1 if the answer format is wrong) | Explanation sentences → your AI account |
| Translation | Glossary 1 + 1 per page chunk (+1 for a step that fails its check) | Paper text → your AI account |
| Assistant | 1 per question | Paper text and your question → your AI account |
| Tutor | Map 1, questions 1, and 1 per “Get feedback” or answer | Paper text and your explanations → your AI account |
| Research ideas · Compare read papers | 1 per run | Selected papers' content and your notes → your AI account |
| Verification note (terminal, optional Codex) | Several Claude and Codex calls | Paper text → your Claude and Codex accounts |
| Mind map · page jumps · view switches | No | Nothing |
| Related papers | No | Titles, DOIs and search terms → OpenAlex |

Translation, assistant, tutor and ideas have cost limits set in code. Each limit is checked against the confirmed cost before the next call, so the total can pass it by the last call or by a call whose cost is unknown. The explanation is bounded by its call count (at most 2) and time per call. Details: manual, [꼭 알 것](docs/manual.md#꼭-알-것).

## Troubleshooting

Run `./paper-run doctor` first. It does not call an AI model; it checks installation and sign-in, and its last line should be `점검 결과: Claude를 쓸 수 있다`.

| Message | What to do |
|---|---|
| `no such file or directory: ./install.sh` | Terminal is not in the program folder. Type `cd `, drag the folder in, press Enter, and check with `ls` |
| `permission denied: ./install.sh` | Run `chmod +x install.sh run.sh paper-run` in that folder |
| `[멈춤] Python 3.14를 찾지 못했습니다` (Python 3.14 not found) | Install from the [Python 3.14 page](https://www.python.org/downloads/latest/python3.14/), then check `python3.14 --version` in a new terminal |
| `command not found: claude` | Install Claude Code and check `claude --version` in a new terminal |
| `로그인 안 됨` (not signed in) or `not_logged_in` | Run `claude` in Terminal and sign in. When sign-in is done, press Control+C twice to quit Claude; once the line ends with `%`, go on |
| `포트 8765을(를) 열 수 없습니다` (cannot open port 8765) | Use the window that is already running, or `./run.sh --open --port 8766` |

The full table is in the manual under [자주 나는 문제](docs/manual.md#자주-나는-문제).

## How it works

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/architecture.en-dark.svg">
  <img src="docs/images/architecture.en.svg" width="640" alt="The browser connects to the web server, which calls the runner. Only the runner calls the AI engines (Claude Code, optionally Codex and agy), and results are saved in the data folder on your computer. The related-papers tab queries OpenAlex.">
</picture>
</div>

1. 「올리고 생성」 (Upload and generate) saves the PDF in `library/` on this computer.
2. The paper's text goes to the AI service on your account, and the result is saved back in `library/`.
3. You read it side by side with the original in the web screen.

Parts, the processing flow and where data goes: [architecture](docs/architecture.en.md).

## Docs · License

- [Manual (Korean)](docs/manual.md) · [Architecture](docs/architecture.en.md) · [Sample note](docs/example/explain-claimmirage.md) · [Security](SECURITY.md) · [Third-party parts](THIRD_PARTY.md)

Copyright (C) 2026 paper-study authors. [AGPL-3.0-only](LICENSE), notice in [COPYRIGHT](COPYRIGHT). No warranty. The zip you download contains the complete source of that version; conditions for redistributing or running a modified version are in the [manual](docs/manual.md#라이선스).

<div align="center">

If this helps you, a ⭐ is appreciated.

</div>
