# Job Agent

A self-hosted agent that finds, filters and scores job postings for you. It has a Streamlit
interface and a command-line pipeline.

- **Profile**: upload a CV (PDF) and notes, an AI drafts your profile, you edit it as a form or as JSON.
- **Prompts**: edit the four AI prompts (parse, query, extract, score).
- **Run**: check the setup, tune the search settings and the job boards, run the pipeline.
- **Jobs**: your jobs with an editable Application column, the reports and the history of the runs.

The pipeline: generate queries, search (Tavily), deduplicate, filter by title, fetch pages,
extract jobs, filter jobs, score jobs, write the report, save the jobs (SQLite).

## Install and run

Python 3.11 or newer and [uv](https://docs.astral.sh/uv/).

```
uv sync
cp .env.example .env        # then add your API keys
uv run streamlit run src/jobagent/ui/app.py
```

From the terminal: `uv run python src/jobagent/graph.py`. With Docker: `docker compose up`.
Tests: `uv run pytest -q`.

## Languages

The whole interface works in **English** (default), **Spanish** (Latin American), **Portuguese**
(Brazil), **German** and **Russian**. Pick the language in the selector at the top of the page.
The choice is saved in `data/config.toml` and is kept the next time you start the app:

```toml
[ui]
language = "es"   # en, es, pt, de or ru
```

What the language changes:

- **Every text you read**: tabs, buttons, tables, messages, error messages, the reasons why a
  job was rejected, and the reports a run writes.
- **The AI prompts**: each language has its own four prompts, so the AI reads your CV, searches,
  extracts and scores in your language. You can edit them in the Prompts tab; your copy is kept
  per language in `data/prompts/<code>/`.
- **The default job boards** (United States, Peru, Brazil, Germany, Russia). Boards you write
  in `config.toml` or add in the Run tab always win.
- **A run follows the language shown in the interface.** A run from the command line uses `[ui] language`.

What stays the same in every language:

- Logs and the output of the command line: English.
- Streamlit's own texts (for example the file uploader and the data table menus).
- Dates and numbers keep their format.
- The data: the keys of the JSON profile, the option values (`remote`, `junior`, `native`...)
  and what is stored in the database never change. A translation is only what is shown.
- Texts written by the AI (summaries, reasons) are in the language of the prompt, but are
  never translated afterwards. Details from the system (a network or disk error) stay in English
  inside a translated sentence.
- Old jobs, reasons and reports are shown as they were saved.

### How it is built

- `src/jobagent/i18n.py`: the functions (`translate`, `translate_plural`, `translate_value`...).
- `src/jobagent/locales/<code>.toml`: one file per language. English is the source of truth: a
  missing key falls back to English. Plurals are written `"key#one"` / `"key#other"` (Russian
  also `#few` and `#many`). Literal braces are doubled. A glossary at the top of each file fixes
  the words that must always be translated the same way.
- `src/jobagent/prompts/<code>/`: the 8 prompt files of a language (`parse_profile`,
  `generate_queries`, `extract_job`, `score_job`, each `_system.txt` and `_human.txt`).
- Texts the code writes into the data (reasons, flags) are stored as codes and shown through
  `reasons.py`; errors carry a key and values (`user_errors.py`).

### Add a sixth language

1. `src/jobagent/i18n.py`: add the code and the name of the language *in that language* to
   `LANGUAGES`, and its plural rule to `PLURAL_RULES` and `PLURAL_FORMS`.
2. Copy `locales/en.toml` to `locales/<code>.toml`, translate every text and write the glossary
   at the top (the glossary words are checked by a test).
3. Create `prompts/<code>/` with the 8 prompt files. Keep the field names and the option
   values (`remote`, `junior`...) in English inside the prompts.
4. `src/jobagent/settings.py`: add the language to `DOMAINS_BY_LANGUAGE` (the default job boards).
5. Add the hint for the salary currency of the language (`profile.form.currency_hint` in the locale file).
6. Run `uv run pytest -q`. The tests tell you what is missing: keys, placeholders, plural
   forms, prompt files, labels that texts must name exactly, and any visible text written
   directly in the code instead of in a locale file.

Adding a visible text to the interface: give it a key in `en.toml`, add it to the other four
files, and use `t("key")` (or `translate(language, "key")` in code that gets the language as an
argument). A test fails if a screen passes a literal string to a Streamlit call.
