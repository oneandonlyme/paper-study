<div align="center">

# paper-study

**Read English papers in Korean, and check the claims that matter on the exact page of the original.**

[한국어](README.md) | **English**

<img src="docs/media/demo.gif" width="1000" alt="A paper PDF on the left and a Korean explanation on the right. Clicking a page tag jumps the PDF to page 4, then the translation tab shows the original and Korean side by side.">

<sub>Sample paper: D. Chiba, H. Nakano, T. Koide, <a href="https://arxiv.org/abs/2609.29130">“ClaimMirage: When Self-Claims in Domain Names Change LLM Threat Judgments”</a> (arXiv:2609.29130v1), <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>.<br>The Korean explanation and translation were generated with this app by Claude; the pointer and circle in the GIF were added to show clicks.</sub>

</div>

**Built for Korean-speaking researchers**: the interface and all AI output are in Korean.

- Statements from the paper carry a page tag; click it and the PDF jumps there.
- Paper content, AI interpretation and outside background are marked separately.
- Side-by-side translation, Q&A assistant, tutor, mind map, related papers.

## Quick start

You need an Apple silicon Mac, [Python 3.14](https://www.python.org/downloads/), and [Claude Code](https://code.claude.com/docs/en/setup) signed in with a paid Claude account or an API key. Generating content uses your account's quota (or is billed to your API key).

```sh
git clone https://github.com/oneandonlyme/paper-study.git
cd paper-study
./install.sh
./run.sh --open
```

The app runs on your Mac at http://127.0.0.1:8765/ and keeps PDFs and results there. The paper's text and your questions are sent to the AI service you sign in to; the related-papers tab sends titles, DOIs and search terms to OpenAlex. It has no login by default, so use it only on a computer you do not share.

[Architecture](docs/architecture.en.md) · [Manual (Korean)](docs/manual.md) · [Accounts, terms and data (Korean)](docs/manual.md#계정과-약관) · [Security](SECURITY.md) · License: [AGPL-3.0-only](LICENSE)

If this helps you, a ⭐ is appreciated.
