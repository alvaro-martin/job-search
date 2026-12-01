"""Run tab: check the setup, edit the search settings, run the pipeline with live progress,
show the result.

The settings you edit here are saved to data/config.toml (see config_store.py), the same file
the command line reads. A run always uses the saved file.

The job boards (domains) are listed with a checkbox each. Adding or removing one is written to
config.toml at once. The checkboxes are only for the next run: they are not saved anywhere, and
the command line always searches every board in the file.

The search queries can be generated, looked at and edited before a run. They live only in this
session (st.session_state): they are not written to any file, they are used by the next run
and cleared when it finishes. Without them, the run asks the model for the queries as usual.

Texts come from i18n (keys like "run.settings.save"). Three rules keep the language out of
what the code works with:
  - Nothing translated is kept in st.session_state. A message to show after a button press is
    kept as its KEY and its values (set_flash) and translated when it is drawn, and the last
    run keeps the internal names of its counters.
  - The callbacks of widgets (format_func, on_step) use the language taken when the screen
    was drawn, never t(): Streamlit can call them outside the script run, where the session
    language is not readable.
  - Widget keys, steps and counters are internal names; a translation only changes what is shown.
"""

from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import streamlit as st

import config_store
from config_store import WEIGHT_NAMES, WEIGHTS_TOTAL
from generate_queries import parse_queries, request_queries
from graph import NODES, load_initial_state
from i18n import current_language, translate, translate_plural, translate_value
from logs import get_logger
from paths import CONFIG_PATH
from run_history import RunTrigger
from runner import SETUP_STEP, PipelineError, run_pipeline
from settings import ConfigError, Settings, load_settings
from setup_check import check_keys

log = get_logger(__name__)

# The graph is a straight line, so these are the steps in order. The key of the text of each.
STEP_KEYS = {
    "generate_queries": "run.step.generate_queries",
    "search_jobs": "run.step.search_jobs",
    "deduplicate": "run.step.deduplicate",
    "filter_by_title": "run.step.filter_by_title",
    "fetch_pages": "run.step.fetch_pages",
    "extract_jobs": "run.step.extract_jobs",
    "filter_jobs": "run.step.filter_jobs",
    "score_jobs": "run.step.score_jobs",
    "write_report": "run.step.write_report",
    "save_jobs": "run.step.save_jobs",
    SETUP_STEP: "run.step.setup",
}

# The five counters of a run (the names are those of run_history.Counters).
COUNTER_KEYS = {
    "search_results": "run.counter.search_results",
    "new_jobs": "run.counter.new_jobs",
    "rejected": "run.counter.rejected",
    "matches": "run.counter.matches",
    "to_retry": "run.counter.to_retry",
}

TIME_RANGES = ["day", "week", "month"]  # the settings also accept "year": see time_range_options
RANGE_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}


# ----------------------------- helpers (no Streamlit) ------------------
# The helpers that produce text take the language as an argument, so they can be tested without
# a Streamlit session. The screens below pass the language they were drawn with.
def time_range_options(current: str) -> list[str]:
    """day, week, month. A value already in the file (such as year) is kept, not replaced."""
    return TIME_RANGES if current in TIME_RANGES else [*TIME_RANGES, current]


def weights_status(total: int, language: str) -> tuple[bool, str]:
    """(is it valid, the line to show) for the weights' total."""
    numbers = {"total": total, "limit": WEIGHTS_TOTAL}
    if total == WEIGHTS_TOTAL:
        return True, translate(language, "run.settings.weights_ok", **numbers)
    key = "run.settings.weights_missing" if total < WEIGHTS_TOTAL else "run.settings.weights_excess"
    return False, translate(language, key, gap=abs(WEIGHTS_TOTAL - total), **numbers)


def queries_problem(count: int, limit: int) -> str | None:
    """Why `count` queries can't be saved (they cost search credits, so there is a cap).

    "empty", "too_many" or None. It is a code, not a text: queries_problem_text shows it.
    """
    if count == 0:
        return "empty"
    if count > limit:
        return "too_many"
    return None


def queries_problem_key(problem: str) -> str:
    return {
        "empty": "run.queries.problem_empty",
        "too_many": "run.queries.problem_too_many",
    }[problem]


def queries_problem_text(language: str, problem: str, count: int, limit: int) -> str:
    key = queries_problem_key(problem)
    if problem == "too_many":
        return translate_plural(language, key, count, limit=limit, excess=count - limit)
    return translate(language, key)


def profile_basis(state: dict) -> tuple[str, str]:
    """What the queries are made from. If it changes, the queries on screen are out of date."""
    return (
        state["preferences"].model_dump_json(exclude_none=True),
        state["dealbreakers"].model_dump_json(exclude_none=True),
    )


def step_label(language: str, node: str) -> str:
    """The name of a step of the pipeline. A step without a text is shown by its own name."""
    return translate(language, STEP_KEYS[node]) if node in STEP_KEYS else node


def describe(node: str, before: dict, after: dict, language: str) -> str:
    """One short line on what a step just did, from the state before and after it."""
    newly_rejected = len(after["rejected"]) - len(before["rejected"])
    min_score = after["settings"].score.min_score
    if node == "generate_queries":
        # The number of queries picks the form; the "kept" text says the model was not asked.
        key = "run.describe.queries_kept" if before["queries"] else "run.describe.queries"
        return translate_plural(language, key, len(after["queries"]))
    if node == "search_jobs":
        return translate_plural(language, "run.describe.results", len(after["hits"]))
    if node == "deduplicate":
        return translate_plural(
            language, "run.describe.deduplicate", len(after["hits"]), new=len(after["unique_hits"])
        )
    if node == "filter_by_title":
        return translate(
            language, "run.describe.kept_rejected",
            kept=len(after["candidates"]), rejected=newly_rejected,
        )
    if node == "fetch_pages":
        return translate_plural(
            language, "run.describe.pages", len(before["candidates"]), done=len(after["pages"])
        )
    if node == "extract_jobs":
        return translate_plural(
            language, "run.describe.extract", len(after["jobs"]), rejected=newly_rejected
        )
    if node == "filter_jobs":
        return translate(
            language, "run.describe.kept_rejected",
            kept=len(after["jobs"]), rejected=newly_rejected,
        )
    if node == "score_jobs":
        return translate_plural(
            language, "run.describe.scored", len(after["scored_jobs"]),
            min_score=min_score, rejected=newly_rejected,
        )
    if node == "write_report":
        return translate(language, "run.describe.done")
    return ""


# ----------------------------- messages after a button -----------------
# The buttons run BEFORE the page is redrawn, which is the only moment a widget's value can be
# replaced from code. Their result is kept under `name` as a "flash" and shown, once, by
# show_flash. What is kept is the KEY of the text and its values, never the translated text,
# so the message is always drawn in the language of the moment.
def set_flash(name: str, kind: str, key: str, count: int | None = None, **params) -> None:
    """kind is "success" or "error". With a count the text is a plural. Values: text or numbers."""
    st.session_state[name] = (kind, key, count, params)


def show_flash(name: str, language: str) -> None:
    flash = st.session_state.pop(name, None)
    if not flash:
        return
    kind, key, count, params = flash
    if count is None:
        text = translate(language, key, **params)
    else:
        text = translate_plural(language, key, count, **params)
    (st.success if kind == "success" else st.error)(text)


# ----------------------------- settings editor -------------------------
def cfg_key(name: str) -> str:
    return f"cfg_{name}_{st.session_state.get('cfg_version', 0)}"


def save_settings_clicked() -> None:
    typed = {name: st.session_state.get(cfg_key(name)) for name in config_store.FIELDS}
    if any(value is None for value in typed.values()):
        set_flash("cfg_flash", "error", "run.settings.fill_all")
        return
    try:
        config_store.save_settings(config_store.with_values(load_settings(), typed))
    except ConfigError as e:
        # The reason is the error of config_store, written in English: it is shown as it is.
        set_flash("cfg_flash", "error", "run.settings.not_saved", reason=str(e))
        return
    set_flash("cfg_flash", "success", "run.settings.saved", path=str(CONFIG_PATH))


def discard_settings_clicked() -> None:
    for name in config_store.FIELDS:
        st.session_state.pop(cfg_key(name), None)
    st.session_state.cfg_version += 1  # new widgets, filled again from the saved file
    set_flash("cfg_flash", "success", "run.settings.discarded")


def settings_editor(saved: Settings, language: str) -> None:
    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    st.session_state.setdefault("cfg_version", 0)
    values = config_store.editable_values(saved)

    show_flash("cfg_flash", language)

    with st.expander(tr("run.settings.title"), expanded=True):
        st.caption(tr("run.settings.caption", file=CONFIG_PATH.name))
        c1, c2, c3 = st.columns(3)
        options = time_range_options(values["time_range"])
        time_range = c1.selectbox(
            tr("run.settings.time_range"), options, index=options.index(values["time_range"]),
            key=cfg_key("time_range"), help=tr("run.settings.time_range_help"),
            format_func=lambda value: translate_value(language, "time_range", value),
        )
        results = c2.number_input(
            tr("run.settings.results_per_query"), min_value=1, max_value=20, step=1,
            value=values["results_per_query"], key=cfg_key("results_per_query"),
            help=tr("run.settings.results_per_query_help"),
        )
        queries = c3.number_input(
            tr("run.settings.max_queries"), min_value=1, max_value=20, step=1,
            value=values["max_queries"], key=cfg_key("max_queries"),
            help=tr("run.settings.max_queries_help"),
        )
        c4, c5, c6 = st.columns(3)
        max_age = c4.number_input(
            tr("run.settings.max_age"), min_value=1, step=1, value=values["max_age_days"],
            key=cfg_key("max_age_days"), help=tr("run.settings.max_age_help"),
        )
        pages = c5.number_input(
            tr("run.settings.max_pages"), min_value=1, step=1, value=values["max_pages"],
            key=cfg_key("max_pages"), help=tr("run.settings.max_pages_help"),
        )
        min_score = c6.number_input(
            tr("run.settings.min_score"), min_value=0, max_value=100, step=1,
            value=values["min_score"], key=cfg_key("min_score"),
            help=tr("run.settings.min_score_help"),
        )

        if results is not None and queries is not None:
            ceiling = int(results) * int(queries)
            st.caption(
                translate_plural(
                    language, "run.settings.ceiling", ceiling, queries=queries, results=results
                )
            )
        if time_range in RANGE_DAYS and max_age is not None and max_age < RANGE_DAYS[time_range]:
            shown_range = translate_value(language, "time_range", time_range)
            st.caption(tr("run.settings.age_warning", time_range=shown_range))

        st.markdown(tr("run.settings.weights_title"))
        st.caption(tr("run.settings.weights_caption", total=WEIGHTS_TOTAL))
        columns = st.columns(len(WEIGHT_NAMES))
        weights = {}
        for column, name in zip(columns, WEIGHT_NAMES, strict=True):
            weights[name] = column.number_input(
                translate_value(language, "aspect", name), min_value=0, max_value=WEIGHTS_TOTAL,
                step=1, value=values[name], key=cfg_key(name),
            )
        total = sum(w or 0 for w in weights.values())
        valid, status = weights_status(total, language)
        st.markdown(status)

        typed = {
            "time_range": time_range, "results_per_query": results, "max_queries": queries,
            "max_age_days": max_age, "max_pages": pages, "min_score": min_score, **weights,
        }
        if typed != values:
            st.caption(tr("run.settings.unsaved"))
        save_column, discard_column, _ = st.columns([1, 2, 6])
        save_column.button(
            tr("run.settings.save"), type="primary", key="cfg_save",
            on_click=save_settings_clicked, disabled=not valid,
        )
        discard_column.button(
            tr("run.settings.discard"), key="cfg_discard", on_click=discard_settings_clicked,
            help=tr("run.settings.discard_help"),
        )


# ----------------------------- job boards ------------------------------
BOARDS_PER_ROW = 3


def use_key(domain: str) -> str:
    """Session key of the checkbox of a job board. Not saved: it only lives in this session."""
    return f"run_use_{domain}"


# Like the settings buttons, these run BEFORE the page is redrawn, and show their result
# through a "flash" message (domain_flash).
def add_domain_clicked() -> None:
    try:
        domain = config_store.add_domain(st.session_state.get("domain_new", ""))
    except ConfigError as e:
        set_flash("domain_flash", "error", "run.boards.not_added", reason=str(e))
        return
    st.session_state.pop(use_key(domain), None)  # a new board starts ticked
    set_flash("domain_flash", "success", "run.boards.added", domain=domain, file=CONFIG_PATH.name)


def remove_domain_clicked(domain: str) -> None:
    try:
        config_store.remove_domain(domain)
    except ConfigError as e:
        set_flash("domain_flash", "error", "run.boards.not_removed", reason=str(e))
        return
    st.session_state.pop(use_key(domain), None)
    set_flash("domain_flash", "success", "run.boards.removed", domain=domain, file=CONFIG_PATH.name)


def select_domains_clicked(domains: list[str], checked: bool) -> None:
    for domain in domains:
        st.session_state[use_key(domain)] = checked


def domains_picker(saved: Settings, language: str) -> list[str]:
    """Show the job boards of config.toml, each with a checkbox. Returns the ticked ones."""

    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    domains = saved.search.domains
    show_flash("domain_flash", language)

    with st.expander(tr("run.boards.title"), expanded=True):
        st.caption(tr("run.boards.caption", file=CONFIG_PATH.name))
        selected = []
        for first in range(0, len(domains), BOARDS_PER_ROW):
            columns = st.columns([5, 1] * BOARDS_PER_ROW)
            for n, domain in enumerate(domains[first : first + BOARDS_PER_ROW]):
                st.session_state.setdefault(use_key(domain), True)
                if columns[2 * n].checkbox(domain, key=use_key(domain)):
                    selected.append(domain)
                columns[2 * n + 1].button(
                    "✕", key=f"run_remove_{domain}", type="tertiary",
                    on_click=remove_domain_clicked, args=(domain,),
                    help=tr("run.boards.remove_help", domain=domain, file=CONFIG_PATH.name),
                )

        all_column, none_column, count_column = st.columns([1, 1, 6], vertical_alignment="center")
        all_column.button(
            tr("run.boards.select_all"), key="run_select_all",
            on_click=select_domains_clicked, args=(domains, True),
        )
        none_column.button(
            tr("run.boards.select_none"), key="run_select_none",
            on_click=select_domains_clicked, args=(domains, False),
        )
        count_column.write(
            translate_plural(
                language, "run.boards.count", len(domains),
                selected=len(selected), total=len(domains),
            )
        )

        with st.form("domain_add", clear_on_submit=True, border=False):
            text_column, button_column, _ = st.columns([3, 1, 5], vertical_alignment="bottom")
            text_column.text_input(
                tr("run.boards.add_label"), key="domain_new",
                placeholder=tr("run.boards.add_placeholder"), help=tr("run.boards.add_help"),
            )
            button_column.form_submit_button(
                tr("run.boards.add_button"), on_click=add_domain_clicked
            )
    return selected


# ----------------------------- search queries --------------------------
# The queries are kept in st.session_state only. "run_queries" is the list the next run will
# use (None: there is none, and the run asks the model). Like the job boards, the buttons that
# only change the session run BEFORE the page is redrawn and show their result through a
# "flash" message (queries_flash).
def edit_queries_clicked() -> None:
    st.session_state.queries_text = "\n".join(st.session_state.get("run_queries") or [])
    st.session_state.queries_editing = True


def save_queries_clicked(limit: int) -> None:
    queries = parse_queries(st.session_state.get("queries_text", ""))
    problem = queries_problem(len(queries), limit)
    if problem:
        count = len(queries) if problem == "too_many" else None
        set_flash(
            "queries_flash", "error", queries_problem_key(problem), count=count,
            limit=limit, excess=len(queries) - limit,
        )
        return
    st.session_state.run_queries = queries
    st.session_state.queries_editing = False
    set_flash("queries_flash", "success", "run.queries.saved")


def cancel_queries_clicked() -> None:
    st.session_state.queries_editing = False


def discard_queries_clicked() -> None:
    st.session_state.run_queries = None
    st.session_state.queries_editing = False
    set_flash("queries_flash", "success", "run.queries.discarded")


def generate_queries_now(settings: Settings, state: dict, language: str) -> None:
    """Ask the model for queries (one AI call) and keep them for the next run."""
    with st.spinner(translate(language, "run.queries.spinner")):
        try:
            queries = request_queries(settings, state["preferences"], state["dealbreakers"])
        except Exception as e:  # a missing key, no network, a model error...
            log.exception("could not generate the queries")
            # The reason is the error as raised (English): it is shown as it is.
            set_flash("queries_flash", "error", "run.queries.generate_failed", reason=str(e))
        else:
            if queries:
                st.session_state.run_queries = queries
                st.session_state.run_queries_basis = profile_basis(state)
                set_flash(
                    "queries_flash", "success", "run.queries.generated", count=len(queries)
                )
            else:
                set_flash("queries_flash", "error", "run.queries.none_usable")
    st.rerun()  # draw the page again with the new queries


def queries_panel(settings: Settings, state: dict | None, language: str) -> tuple[list[str], bool]:
    """Show, generate and edit the queries of the next run.

    Returns (the saved queries, or [] if there are none; whether they are being edited now).
    """

    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    limit = settings.search.max_queries
    queries = list(st.session_state.get("run_queries") or [])
    editing = bool(st.session_state.get("queries_editing"))

    show_flash("queries_flash", language)

    with st.expander(tr("run.queries.title"), expanded=True):
        st.caption(tr("run.queries.caption"))

        if editing:
            text = st.text_area(
                tr("run.queries.editor_label"), key="queries_text", height=300,
                help=tr("run.queries.editor_help"),
            )
            typed = parse_queries(text)
            problem = queries_problem(len(typed), limit)
            if problem:
                st.markdown(f":red[{queries_problem_text(language, problem, len(typed), limit)}]")
            else:
                st.markdown(tr("run.queries.count_ok", count=len(typed), limit=limit))
            save_column, cancel_column, _ = st.columns([1, 1, 6])
            save_column.button(
                tr("run.queries.save"), type="primary", key="queries_save",
                on_click=save_queries_clicked, args=(limit,), disabled=problem is not None,
            )
            cancel_column.button(
                tr("run.queries.cancel"), key="queries_cancel", on_click=cancel_queries_clicked
            )
            return queries, True

        if not queries:
            st.write(tr("run.queries.none"))
            generate = st.button(
                tr("run.queries.generate"), key="queries_generate", disabled=state is None
            )
            if generate:
                generate_queries_now(settings, state, language)
            return [], False

        st.code("\n".join(queries), language=None, line_numbers=True, wrap_lines=True)
        if len(queries) <= limit:
            st.markdown(tr("run.queries.count_ok", count=len(queries), limit=limit))
        else:
            st.markdown(
                translate_plural(language, "run.queries.count_over", len(queries), limit=limit)
            )
        if state is not None and st.session_state.get("run_queries_basis") != profile_basis(state):
            st.caption(tr("run.queries.basis_changed"))
        edit_column, again_column, discard_column, _ = st.columns([1, 2, 1, 5])
        edit_column.button(
            tr("run.queries.edit"), key="queries_edit", on_click=edit_queries_clicked
        )
        if again_column.button(
            tr("run.queries.again"), key="queries_again", disabled=state is None,
            help=tr("run.queries.again_help"),
        ):
            generate_queries_now(settings, state, language)
        discard_column.button(
            tr("run.queries.discard"), key="queries_discard", on_click=discard_queries_clicked,
            help=tr("run.queries.discard_help"),
        )
    return queries, False


# ----------------------------- screen ----------------------------------
def show_setup(checks: list[dict], language: str) -> None:
    missing = [c for c in checks if c["status"] == "missing"]
    with st.expander(translate(language, "run.setup.title"), expanded=bool(missing)):
        for c in checks:
            mark = {"found": "✓", "missing": "✗", "unknown": "?"}[c["status"]]
            # `purpose` and `model` come from setup_check; needed_by is its English text.
            if c["purpose"] == "search":
                needed = translate(language, "run.setup.needed_search")
            else:
                needed = translate(language, "run.setup.needed_model", model=c["model"])
            st.write(
                translate(
                    language, "run.setup.line", mark=mark, name=c["name"], needed=needed,
                    status=translate_value(language, "key_status", c["status"]),
                )
            )
        st.caption(translate(language, "run.setup.keys_caption"))


def execute(state: dict, language: str) -> bool:
    """Run the pipeline with live progress. True if it finished, False if it failed."""

    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    steps = list(NODES)  # the steps, in running order
    progress = st.progress(0.0)
    done, seen = 0, set()
    running = tr("run.execute.running", step=step_label(language, steps[0]))
    with st.status(running, expanded=True) as status:

        def on_step(node: str, before: dict, after: dict) -> None:
            nonlocal done
            done += 1
            seen.add(node)
            detail = describe(node, before, after, language)
            key = "run.execute.step_done_detail" if detail else "run.execute.step_done"
            status.write(tr(key, step=step_label(language, node), detail=detail))
            progress.progress(min(done / len(steps), 1.0))
            if done < len(steps):
                status.update(
                    label=tr("run.execute.running", step=step_label(language, steps[done]))
                )

        try:
            result = run_pipeline(RunTrigger.UI, state=state, on_step=on_step)
        except PipelineError as e:
            status.update(label=tr("run.execute.failed_label"), state="error")
            # e.cause is the error as raised (English): it is shown as it is.
            st.error(tr("run.execute.failed", step=step_label(language, e.step), cause=e.cause))
            return False
        if "save_jobs" not in seen:  # this step changes nothing, so it may not report
            status.write(tr("run.execute.step_done", step=step_label(language, "save_jobs")))
        status.update(label=tr("run.execute.complete"), state="complete", expanded=False)
    progress.progress(1.0)
    # Only internal names and numbers are kept: the labels are translated when they are shown.
    st.session_state.last_run = {
        "counters": asdict(result.counters),
        "report_path": result.report_path,
        "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    return True


def show_last_run(language: str) -> None:
    last = st.session_state.get("last_run")
    if not last or "counters" not in last:
        return
    st.divider()
    st.subheader(translate(language, "run.last.title", finished_at=last["finished_at"]))
    counters = last["counters"]
    for column, name in zip(st.columns(len(COUNTER_KEYS)), COUNTER_KEYS, strict=True):
        column.metric(translate(language, COUNTER_KEYS[name]), counters[name])
    path = Path(last["report_path"])
    if path.exists():
        text = path.read_text(encoding="utf-8")  # the report is written in English by the agent
        st.download_button(
            translate(language, "run.last.download"), data=text, file_name=path.name,
            mime="text/markdown",
        )
        with st.container(border=True):
            st.markdown(text)


def render() -> None:
    language = current_language()

    def tr(key: str, **params) -> str:
        return translate(language, key, **params)

    st.subheader(tr("run.title"))
    try:
        settings = load_settings()  # read on every rerun, so edits to the config file apply at once
    except ConfigError as e:
        st.error(tr("run.settings_error", reason=str(e)))  # the problem is shown as written
        return
    checks = check_keys(settings)
    show_setup(checks, language)
    settings_editor(settings, language)
    selected = domains_picker(settings, language)

    state, problem = None, None
    try:
        state = load_initial_state(settings)
    except FileNotFoundError:
        problem = tr("run.profile_missing")
    except ValueError as e:
        problem = tr("run.profile_invalid", reason=str(e))
    if problem:
        st.warning(problem)
    else:
        roles = ", ".join(state["preferences"].target_roles)  # your own text: kept as written
        st.write(tr("run.profile_used", roles=roles))

    queries_slot = st.empty()  # emptied when a run finishes, because its queries are used up
    with queries_slot.container():
        queries, editing = queries_panel(settings, state, language)

    max_pages = settings.fetch.max_pages
    searches = settings.search.max_queries
    if queries:
        searches = min(len(queries), searches)
    # Two whole texts, not one with a piece added: each language orders its own sentence.
    estimate = "run.estimate.saved" if queries else "run.estimate.generate"
    st.info(
        tr(
            estimate, searches=searches, boards=len(selected), pages=max_pages,
            ai_calls=2 * max_pages + (0 if queries else 1),
        )
    )
    st.caption(tr("run.estimate_caption"))

    if not selected:
        st.warning(tr("run.need_board"))
    if editing:
        st.warning(tr("run.need_save_queries"))
    ready = (
        problem is None and bool(selected) and not editing
        and not any(c["status"] == "missing" for c in checks)
    )
    if st.button(tr("run.button"), type="primary", disabled=not ready):
        # The ticked boards and the saved queries are used for this run only: nothing is written.
        run_state = {
            **state,
            "settings": config_store.with_domains(settings, selected),
            "queries": queries,  # [] when there are none: the run then generates its own
        }
        if execute(run_state, language):
            st.session_state.run_queries = None  # used up: the next run starts fresh
            st.session_state.run_queries_basis = None
            if queries:
                queries_slot.caption(tr("run.queries.used_up"))
    show_last_run(language)
