# Job Agent

**A self-hosted AI agent that searches job boards for you, reads every posting, throws out the
ones that break your rules and scores the rest against your profile.**

You describe yourself once (a CV and a few preferences). Each run, the agent writes search
queries, finds postings on the job boards you chose, reads the full pages, applies your
dealbreakers, scores what is left and gives you a ranked report. It runs on your machine, keeps
your data in a local SQLite file, and works in English, Spanish, Portuguese, German and Russian.

![The pipeline: 10 LangGraph nodes](docs/pipeline.svg)

## Features

- **Your profile from your CV.** Upload a PDF, an AI drafts the profile, you edit it as a form or as JSON.
- **A 10-step LangGraph pipeline.** AI where judgment is needed, plain tested code everywhere else.
- **Cheap by design.** Duplicates and jobs already seen are dropped first, titles are filtered for free before any page is paid for, and every run is capped (queries, results, pages).
- **Explainable scores.** The AI judges five aspects (role, stack, experience, logistics, salary); the total is computed in code with weights you set.
- **Streamlit interface** with four tabs, a run history and an editable "Application" column to track where you are with each job.
- **Any LLM provider LangChain supports**: one `provider:model` string per step.
- **Five languages**: the interface, the reports, the error messages, the job boards and the four AI prompts.
- **Runs anywhere**: with `uv`, with Docker, or from cron with the command line.

## Quick start

You need **Python 3.11 or newer** with [uv](https://docs.astral.sh/uv/), or just **Docker**, plus two API keys:

| Key | What it is for | Where to get it |
| --- | --- | --- |
| `TAVILY_API_KEY` | searching the job boards and downloading the pages | [tavily.com](https://tavily.com) |
| `OPENAI_API_KEY` | the AI steps (the default models are OpenAI's) | [platform.openai.com](https://platform.openai.com) |

> [!NOTE]
> Using another provider? Change the `[models]` section of your config (see [Settings](#settings)) and set that provider's key instead, for example `ANTHROPIC_API_KEY`. The setup check in the Run tab tells you which keys your models need.

### With uv

```bash
git clone <this repository> job-search
cd job-search
uv sync
cp .env.example .env        # then open .env and paste your API keys
uv run streamlit run src/jobagent/ui/app.py
```

The app opens at <http://localhost:8501>.

### With Docker

```bash
cp .env.example .env        # then open .env and paste your API keys
docker compose up -d --build
```

Open <http://localhost:8501>. The port is published on `127.0.0.1` only, because the interface has no login; change it to `"8501:8501"` in `docker-compose.yml` if you want it on your network.

Your data lives in `src/jobagent/data/` and is mounted into the container, so it survives restarts and rebuilds. On Linux, set `HOST_UID` and `HOST_GID` in `.env` (`id -u`, `id -g`) so that folder is writable.

### Your first run

1. **Profile tab.** Upload your CV (PDF) and/or write what you want and don't want, let the AI draft your profile, and review it in the Form or JSON tab. Save it. Phone numbers, emails and links are removed before anything is sent to the AI. (Prefer to start from a file? Copy `src/jobagent/data/example.profile.json` to `src/jobagent/data/profile.json` and edit it.)
2. **Run tab.** Press the setup check to see whether your keys and files are ready (it calls no API, so it is free). Pick your job boards, generate the search queries, edit them if you want, and run.
3. **Jobs tab.** Read your ranked jobs, open the report, and mark your Application status for each job.

> [!TIP]
> The defaults are deliberately small: one query, one result per query, at most 15 pages read per run. Raise `max_queries`, `results_per_query` and `max_pages` once you have seen what a run costs you.

## The interface

| Tab | What you do there |
| --- | --- |
| **Profile** | Upload a CV and notes, let an AI draft your profile, edit it as a form or as JSON. It holds who you are, what you want and your dealbreakers. |
| **Prompts** | Read and edit the four AI prompts (parse your CV, write queries, extract a job, score a job). Your copy is kept per language, and the shipped files are never modified. |
| **Run** | Check the setup, tune the search settings, choose the job boards, generate and edit the queries, and run the pipeline. |
| **Jobs** | Your jobs with an editable Application column, the reports of every run (downloadable) and the history of the runs. |

## Command line

The same pipeline runs without the interface, so it can be scheduled with cron. Every run, from the UI or the terminal, is recorded in the same history.

```bash
uv run python src/jobagent/cli.py check     # is everything ready? calls no API
uv run python src/jobagent/cli.py run       # run the agent once (add -v for detail)
uv run python src/jobagent/cli.py ui        # start the web interface
```

With Docker, use the `cli` service: `docker compose run --rm cli check` (or `run`).

Exit codes: `0` all went well, `1` the run failed or `check` found a problem, `2` the command line is wrong, `130` stopped from outside (Ctrl+C or `docker stop`, recorded as "interrupted" in the history).

## Settings

Everything you may want to tune is in one validated file, `src/jobagent/data/config.toml`. It is optional: copy [`config.example.toml`](src/jobagent/data/config.example.toml) to start. A typo in a name is an error on purpose. API keys never go there; they stay in `.env`.

| Section | Setting | Default |
| --- | --- | --- |
| `[search]` | `domains` (job boards), `time_range`, `results_per_query`, `max_queries`, `max_age_days` | boards of your language, `week`, 1, 1, 7 |
| `[fetch]` | `max_pages`, `extract_depth` | 15, `basic` |
| `[score]` | `min_score`, and `[score.weights]` for role, stack, experience, logistics, salary | 60, 30/30/20/15/5 |
| `[models]` | `query`, `extract`, `score`, `parse` as `"provider:model"` | OpenAI models |
| `[ui]` | `language`: `en`, `es`, `pt`, `de` or `ru` | `en` |

## Languages

The whole interface works in **English** (default), **Spanish** (Latin American), **Portuguese** (Brazil), **German** and **Russian**. Pick the language in the selector at the top of the page. The choice is saved in `config.toml` and kept the next time you start the app:

```toml
[ui]
language = "es"   # en, es, pt, de or ru
```

What the language changes:

- **Every text you read**: tabs, buttons, tables, messages, error messages, the reasons why a job was rejected, and the reports a run writes.
- **The AI prompts**: each language has its own four prompts, so the AI reads your CV, searches, extracts and scores in your language. Your edits are kept per language in `data/prompts/<code>/`.
- **The default job boards** (United States, Peru, Brazil, Germany, Russia). Boards you write in `config.toml` or add in the Run tab always win.
- **A run follows the language shown in the interface.** A run from the command line uses `[ui] language`.

What stays the same in every language:

- Logs and the output of the command line: English.
- Streamlit's own texts (for example the file uploader and the data table menus).
- The data: the keys of the JSON profile, the option values (`remote`, `junior`, `native`...) and what is stored in the database never change. A translation is only what is shown.
- Texts written by the AI (summaries, reasons) are in the language of the prompt and are never translated afterwards. Old jobs, reasons and reports are shown as they were saved.

> [!IMPORTANT]
> The default job board lists are a best-effort starting point: boards close, change address or refuse automatic readers. Check them once and adjust them in the Run tab.

<details>
<summary>Add a sixth language</summary>

1. `src/jobagent/i18n.py`: add the code and the name of the language *in that language* to `LANGUAGES`, and its plural rule to `PLURAL_RULES` and `PLURAL_FORMS`.
2. Copy `locales/en.toml` to `locales/<code>.toml`, translate every text and write the glossary at the top (a test checks the glossary words).
3. Create `prompts/<code>/` with the 8 prompt files (`parse_profile`, `generate_queries`, `extract_job`, `score_job`, each with `_system.txt` and `_human.txt`). Keep the field names and the option values (`remote`, `junior`...) in English inside the prompts.
4. `src/jobagent/settings.py`: add the language to `DOMAINS_BY_LANGUAGE` (the default job boards).
5. Add the hint for the salary currency of the language (`profile.form.currency_hint` in the locale file).
6. Run `uv run pytest -q`. The tests tell you what is missing: keys, placeholders, plural forms, prompt files, and any visible text written directly in the code instead of in a locale file.

To add a visible text to the interface: give it a key in `en.toml`, add it to the other four files, and use `t("key")` (or `translate(language, "key")` where the language is an argument).

</details>

## How it was built

This project is also a worked example of building an LLM application that is predictable, testable and cheap to run, instead of one big prompt. This section explains the design.

### Architecture

![Architecture](docs/architecture.svg)

```mermaid
flowchart TB
    subgraph Entry["Entry points"]
        UI["Streamlit UI<br/>Profile, Prompts, Run, Jobs"]
        CLI["cli.py<br/>run, ui, check"]
    end
    UI --> RUN["runner.py<br/>runs the graph, records the run"]
    CLI --> RUN
    RUN --> LG["graph.py<br/>LangGraph StateGraph, 10 nodes"]
    SET["settings.py<br/>pydantic, strict"] -.-> LG
    PR["prompt_store.py<br/>4 prompts x 5 languages"] -.-> LG
    LG --> TAV["Tavily<br/>search, extract"]
    LG --> LLM["LLM provider<br/>init_chat_model"]
    LG --> DB[("SQLite<br/>jobs + run history")]
    LG --> REP["reports/*.md"]
    I18N["i18n.py + locales"] -.-> UI
    I18N -.-> LG
```

The layers are kept apart on purpose. `runner.py` and the graph know nothing about Streamlit, so the UI and the command line run exactly the same code and write the same history. The settings, the prompts and the translations are plain data read at the start of each step, which is why a saved change is used by the next run with nothing to restart.

### The LangGraph pipeline

The graph is a straight line built from one ordered dictionary of nodes (`NODES` in [`graph.py`](src/jobagent/graph.py)). The runner uses the same dictionary to say which step failed. Every node reads and returns pieces of one typed `State`.

```mermaid
flowchart LR
    A[generate_queries] --> B[search_jobs] --> C[deduplicate] --> D[filter_by_title] --> E[fetch_pages]
    E --> F[extract_jobs] --> G[filter_jobs] --> H[score_jobs] --> I[write_report] --> J[save_jobs]
```

| # | Node | Kind | What it does | Writes to the state |
| --- | --- | --- | --- | --- |
| 1 | `generate_queries` | LLM | Turns your preferences into search queries. Keeps queries already given in the Run tab. | `queries` |
| 2 | `search_jobs` | Tavily | Runs each query on your job boards. A failed search is logged and skipped. | `hits` |
| 3 | `deduplicate` | code + SQLite | Drops repeats within the run and jobs already in the database. Only reads the database. | `unique_hits` |
| 4 | `filter_by_title` | code | Free, instant: drops titles with a blocked keyword or a blocked stack, before any page is paid for. | `candidates`, `rejected` |
| 5 | `fetch_pages` | Tavily | Downloads the best-ranked pages in batches of 20, up to `max_pages`, as Markdown. | `pages`, `candidates` |
| 6 | `extract_jobs` | LLM | Reads each page into a structured `JobPosting`. It only reports facts and says whether the page is one real, open posting. | `jobs`, `rejected` |
| 7 | `filter_jobs` | code | Applies your dealbreakers: stack, company, work model, contract types, age. What the page does not say is flagged, not rejected. | `jobs`, `rejected` |
| 8 | `score_jobs` | LLM + code | The LLM judges five aspects and checks your free-text notes; code computes the weighted total and applies `min_score`. | `scored_jobs`, `rejected` |
| 9 | `write_report` | code | Writes a Markdown report in the language of the interface. | `report_path` |
| 10 | `save_jobs` | SQLite | Saves kept and rejected jobs so the next run skips them. | database |

### Technologies

| Area | What I used |
| --- | --- |
| Language and packaging | Python 3.11+, [uv](https://docs.astral.sh/uv/) with a lockfile |
| Orchestration | LangGraph `StateGraph` with a typed `State` |
| LLM access | LangChain: `init_chat_model("provider:model")`, `ChatPromptTemplate`, `with_structured_output` |
| Validation | Pydantic v2, with strict models that reject unknown fields |
| Search and page text | Tavily search and extract |
| Interface | Streamlit |
| Storage | SQLite (jobs and run history), TOML for settings, JSON for the profile |
| CV reading | pypdf |
| Tests | pytest, including Streamlit `AppTest` tests for the screens (1,115 tests pass) |
| Delivery | Docker (multi-stage build, non-root user, all capabilities dropped, health check) |

### Design decisions

- **AI where judgment is needed, code everywhere else.** Only three steps call an LLM (queries, extraction, scoring). Deduplication, the title filter and the dealbreaker filter are plain functions: they are free, predictable and unit-tested. A fixed sequence of steps is a normal node, not an agent loop that has to decide what to do.
- **Structured outputs, not text parsing.** Each LLM step returns a validated Pydantic object (`SearchQueries`, `JobExtraction`, `JobScore`). A field the page does not state stays empty instead of being guessed.
- **The model judges, the code decides.** The LLM scores role, stack, experience, logistics and salary from 0 to 100, or `null` when the posting gives no information. The total is a weighted average over the judged aspects, computed in [`score_jobs.py`](src/jobagent/score_jobs.py), so every score can be explained and the weights are yours to change.
- **Strict about your rules, honest about gaps.** Dealbreaker matching is whole-word and accent-insensitive (`java` does not match `JavaScript`, `estagio` matches `Estágio`). If a posting does not state its work model, contract type or date, the job is kept and flagged as unverified instead of being rejected on a guess.
- **Pay for as little as possible, in the right order.** Cheap filters come before page downloads, and downloads before LLM reads. Pages are capped in size, batched, and limited per run; LLM calls run with bounded concurrency.
- **Failures are isolated and retried.** One bad page or one failed LLM call does not stop the run (`return_exceptions=True`). Jobs that failed are not saved, so a later run tries them again. Jobs are saved only at the end, so a crash never loses work.
- **Rejected jobs are saved too**, with the reason and the score. That stops the agent from paying to read them again, and lets you review them or lower the threshold later.
- **Every run is recorded**, whether it finishes, fails or is interrupted, with counters and the report path. A run that was killed leaves a row, and the next run marks it as interrupted.
- **Settings are one validated object.** Unknown fields and bad values fail loudly with a message, and the settings travel inside the graph state, so no node reads module-level constants.

### Internationalization

Adding languages to an AI app is more than translating buttons, so the design has rules:

- **One locale file per language, English as the source of truth.** Every visible text has a stable key (`jobs.filter.application`). A missing key falls back to English, and a missing English key shows the key itself so the mistake is visible. Plurals are stored per form (`#one`, `#other`, and `#few`/`#many` for Russian).
- **Per-language prompts.** Each language has its own four prompts and "human" message templates, so the model gets one language, not two. A customized copy you save in the Prompts tab wins over the shipped file, and the shipped files are never modified.
- **Language-free data.** The database never stores a sentence that would stay in one language forever. A rejection reason is stored as a **marker** (`reason:{"code":"too_old","count":19,"max":7}`) built by [`reasons.py`](src/jobagent/reasons.py) and turned into a sentence only when it is shown, in the language of the viewer. Unverified flags are stored as codes. Errors carry a key and values ([`user_errors.py`](src/jobagent/user_errors.py)). Rows saved before this existed are shown as they are.
- **The tests keep it honest.** `tests/test_locales.py` checks that every language has every key, the same placeholders, the right plural forms and a glossary, and `tests/test_prompt_files.py` checks that every language has all eight prompt files with the same structure and placeholders as the English ones. `tests/test_no_hardcoded_text.py` fails if a screen passes a literal string to a Streamlit call.

### Testing

`uv run pytest -q` runs 1,115 tests. They cover each node and the full pipeline, the schemas, the settings and the config store, the SQLite stores, the runner and the CLI, the translations, and the four Streamlit screens (with Streamlit's `AppTest`, so no browser is needed).

### Project layout

```text
src/jobagent/
  graph.py, state.py            the LangGraph pipeline and its State
  generate_queries.py ...       one file per node (search_jobs, deduplicate, filter_by_title,
  save_jobs.py                  fetch_pages, extract_jobs, filter_jobs, score_jobs, write_report)
  runner.py, cli.py             run the graph and record it; command-line entry point
  settings.py, config_store.py  validated settings and the config.toml reader/writer
  job_store.py, run_history.py  SQLite: jobs and the history of the runs
  prompt_store.py, prompts/     the 4 prompts in 5 languages, and their editable copies
  i18n.py, locales/             translation functions and one TOML file per language
  reasons.py, user_errors.py    language-free rejection reasons and errors
  schemas/                      Pydantic models: profile, job, score, search hit
  ui/                           the Streamlit app and its four tabs
  data/                         your profile, config, database, reports and logs (not in git)
tests/                          pytest suite
docs/                           the diagrams used in this README
```

### Skills this project shows

- Designing a multi-step LLM workflow with LangGraph and a typed shared state, and deciding which steps deserve an LLM.
- Getting reliable, validated data out of LLMs with structured outputs and strict schemas.
- Controlling cost and failure: ordering cheap filters first, capping work per run, isolating errors, retrying later.
- Keeping model judgment explainable: separating what the LLM judges from what code computes.
- Building a usable product around the agent: a Streamlit interface, a CLI for cron, a run history and reports.
- Internationalizing an AI application end to end: interface, prompts, reports and stored data.
- Testing an LLM application: unit tests for the deterministic parts, UI tests with `AppTest`, and guard tests that keep conventions from breaking.
- Packaging and operations: `uv` with a lockfile, a multi-stage non-root Docker image with a health check, and configuration kept apart from secrets.
