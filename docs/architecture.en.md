# paper-study architecture

[← README](../README.en.md) · [Manual (Korean)](manual.md) · [한국어](architecture.md) | **English**

How the program is put together, how one paper is processed, and where your data stays or goes. Folder names only; for installation and settings see the [manual](manual.md) (Korean). The app's interface and all AI output are in Korean.

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/architecture.en-dark.svg">
  <img src="images/architecture.en.svg" width="640" alt="The browser connects to the web server (paper-workspace, 127.0.0.1:8765), which runs the runner (paper-pipeline) as a subprocess. Both read and write the library folder (library/); only the runner calls an AI engine CLI (Claude Code, Codex, agy). The web server queries OpenAlex for the related-papers tab.">
</picture>
</div>

## 1. Overall structure

<details>
<summary>Diagram as text (mermaid)</summary>

```mermaid
flowchart LR
    B["Browser<br>this computer · optional: phone on the same Wi-Fi"]

    subgraph PC["Your computer"]
        W["Web server<br>paper-workspace<br>127.0.0.1:8765"]
        P["Runner and check scripts<br>paper-pipeline"]
        L[("Library folder library/<br>PDFs · results · records · settings")]
    end

    subgraph AI["AI engine CLIs · each with your own login"]
        C["Claude Code<br>writes (default)"]
        X["Codex<br>independent check (optional)"]
        G["agy · Gemini<br>alternative engine (optional, off by default)"]
    end

    O["OpenAlex<br>related-papers tab"]

    B <--> W
    W -- "runs as a subprocess" --> P
    W <--> L
    P <--> L
    P -- "prompt · paper text" --> C
    P -- "prompt · paper text" --> X
    P -- "prompt · paper text" --> G
    W -- "title · DOI · search terms" --> O
```

</details>

- The web server calls the runner **only as a subprocess**. Only the runner calls an AI engine.
- The runner does not handle AI-service logins or tokens. It calls the CLIs already installed and signed in on your computer.
- Optional features that have an on-switch (agy, opening on the same Wi-Fi, KCI, weekly study, Notion copy) are off until you meet its condition (a settings file or the `--lan` option); while off, nothing is read or written for them. The Codex check needs Codex installed and signed in.

## 2. How one paper is processed

The default flow for explanations and translations. If you make a verification note (`./paper-run read` in a terminal), step 4 (optional) is added. For an explanation, the key-points step (“after 5” in the table) follows the save in step 5.

<div align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="images/architecture-flow.en-dark.svg">
  <img src="images/architecture-flow.en.svg" width="640" alt="The six steps for one paper: upload the PDF, preprocess, write and mechanically check, independent check (optional, reading notes only), save, read in the browser. Explanations and translations skip step 4 and go straight to saving.">
</picture>
</div>

<details>
<summary>Diagram as text (mermaid)</summary>

```mermaid
flowchart TD
    A["1. Upload the PDF<br>saved in the library folder library/"] --> B["2. Preprocess<br>extract text per page · re-split paragraphs for translation"]
    B --> C["3. Write<br>explanation or translation (Claude by default)"]
    C --> D{"Mechanical check<br>format · page numbers · numbers"}
    D -- "errors: retry once with the error list" --> C
    D -- "pass: reading note" --> V["4. Independent check (optional)<br>a different engine compares against the paper text alone"]
    D -- "pass: explanation or translation" --> S
    V --> S["5. Save<br>results and records in library/"]
    S --> R["6. Read in the browser<br>click p.N and the PDF jumps to that page"]
```

</details>

| Step | What happens | Where in the code |
|---|---|---|
| 1 | You upload a PDF, confirm a citekey (file nickname), and it is saved in the library folder. | `paper-workspace`, `paper-pipeline/scripts` |
| 2 | Text is extracted per page (physical page order of the PDF file). For translation, paragraphs are rebuilt. No model is called. | `paper-pipeline/scripts` |
| 3 | The instruction prompt plus the paper text goes to an AI engine, which returns an explanation (8 sections plus 「나의 메모」 (my notes); in the note file every sentence is tagged `[사실-p.N]` fact, `[해석]` interpretation or `[배경]` background) or a translation. | `paper-pipeline/config/prompts` |
| 3 (check) | Code checks format, tags, page numbers and numbers; no model is involved. On failure the engine gets the error list and one more try; if it still fails, nothing is saved and the run stops. It cannot catch errors of meaning. | `paper-pipeline/scripts` (`*_check.py`) |
| 4 | For a reading note, a different engine first extracts from the paper text alone, then compares that with the note. Only mismatches are re-read (at most 2 rounds) and re-checked. Explanations and translations do not have this step. The writer and the checker cannot be set to the same engine. | `paper-pipeline/scripts`, `config/paper_models.py` |
| 5 | Results that pass are saved. Under `runs/` in the results folder, files are hash-pinned and not edited by hand. | `library/results`, `library/records` |
| After 5 (explanations only) | From an explanation that passed the check, the AI picks **only the numbers** of sentences for the five-part 「핵심 요약」 (key points) box and the key sentences in the text. One call, plus one more if the answer format is wrong. Code checks the numbers and saves them separately; the screen shows the explanation's own sentences. If this step fails, the explanation stays as it is. | `paper-pipeline/scripts` (`keypoints`), `config/paper_keypoints.py`, `paper-pipeline/config/prompts/keypoints.md` |
| 6 | The browser shows the PDF (PDF.js) next to the explanation or translation. The explanation tab puts a page tag `p.N` after fact sentences, 「AI 해석」 (AI interpretation) or 「배경」 (background) on the others, and the 「핵심 요약」 box at the top. Clicking `p.N` moves the PDF to that page; the translation view can also make the PDF follow along. | `paper-workspace/app/static` |

## 3. Parts and roles

| Part | Role | Folder |
|---|---|---|
| Web UI and server | List, PDF with explanation, translation, assistant, tutor, mind map and related-papers views, job queue (one at a time), model settings page. Binds to 127.0.0.1 only by default; `--lan` additionally opens the same Wi-Fi, with a login | `paper-workspace/` |
| Runner | The subcommands of `./paper-run` (explain, translate, read, verify, ask, …). Fills in the prompt, calls the AI engine, checks, saves | `paper-pipeline/scripts/` |
| Prompts and templates | Per-task prompts, checker response schemas, the reading-note template | `paper-pipeline/config/` |
| Claude Code skills (optional) | `/paper-explain`, `/paper-read`, `/paper-verify`; copied to your home with `./install.sh --with-skills` | `paper-pipeline/skills/` |
| Shared settings code | One place for folder locations, settings version, OS differences and the model allow-list | `config/` |
| Install and start | What `install.sh` and `run.sh` actually do | `setup/` |
| Dev tools | Privacy scan, tests | `tools/`, `.github/workflows/` |
| Library folder | Your PDFs, results, records and settings (not in git) | `library/` |

The AI engines are not part of this program; you install and sign in to them yourself. The default is Claude Code; the default for the reading check and the tutor's sample check is Codex. The "AI model settings" page lets you pick engine, model and effort per task; agy (Gemini) can be picked only after you turn it on in `settings.yaml`.

## 4. Where data stays and what leaves

| Kind | What |
|---|---|
| **Stays on your computer** | Original PDFs, run records and registry, result notes, UI state (jobs, chats, tutor, ideas, read marks), human-readable copies. All under the library folder (`library/`; the location can be changed in `settings.yaml`), none of it in git |
| **Sent to an AI service** | To make an explanation, translation, assistant answer or tutor step, the paper text and your own questions and explanations go to your Claude account; to make key points, the explanation's sentences do. With the Codex check, the paper text and the note go to your Codex account; with agy turned on, the content of the tasks you assign to it goes to your Google account |
| **Sent elsewhere** | The related-papers tab sends titles, DOIs and search terms to OpenAlex (KCI is optional). Other optional features send only to the service you turned on |
| **Open doors** | The 127.0.0.1 page has no login, so use it only on a computer you do not share. `--lan` opens it on the same Wi-Fi (and Tailscale) behind a login, on macOS only |

Do not upload documents that must not leave your computer. Accounts, terms and limits are in the [manual](manual.md#계정과-약관) (Korean).
