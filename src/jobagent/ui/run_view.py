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
"""

from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import streamlit as st

import config_store
from config_store import WEIGHT_NAMES, WEIGHTS_TOTAL
from generate_queries import parse_queries, request_queries
from graph import NODES, load_initial_state
from logs import get_logger
from paths import CONFIG_PATH
from run_history import RunTrigger
from runner import SETUP_STEP, PipelineError, run_pipeline
from settings import ConfigError, Settings, load_settings
from setup_check import check_keys

log = get_logger(__name__)

# The graph is a straight line, so these are the steps in order.
NODE_LABELS = {
    "generate_queries": "Generating search queries",
    "search_jobs": "Searching the job boards",
    "deduplicate": "Removing duplicates and jobs already seen",
    "filter_by_title": "Filtering by title",
    "fetch_pages": "Downloading the pages",
    "extract_jobs": "Reading each job posting",
    "filter_jobs": "Applying your dealbreakers",
    "score_jobs": "Scoring the jobs",
    "write_report": "Writing the report",
    "save_jobs": "Saving to the database",
    SETUP_STEP: "Reading the settings and your profile",
}

COUNTER_LABELS = {
    "search_results": "Search results",
    "new_jobs": "New jobs",
    "rejected": "Rejected",
    "matches": "Matches",
    "to_retry": "To retry next run",
}


TIME_RANGES = ["day", "week", "month"]  # the settings also accept "year": see time_range_options
RANGE_DAYS = {"day": 1, "week": 7, "month": 30, "year": 365}
WEIGHT_LABELS = {
    "role": "Role",
    "stack": "Stack",
    "experience": "Experience",
    "logistics": "Logistics",
    "salary": "Salary",
}


# ----------------------------- helpers (no Streamlit) ------------------
def time_range_options(current: str) -> list[str]:
    """day, week, month. A value already in the file (such as year) is kept, not replaced."""
    return TIME_RANGES if current in TIME_RANGES else [*TIME_RANGES, current]


def weights_status(total: int) -> tuple[bool, str]:
    """(is it valid, the line to show) for the weights' total."""
    if total == WEIGHTS_TOTAL:
        return True, f":green[Total: {total} / {WEIGHTS_TOTAL}]"
    gap = abs(WEIGHTS_TOTAL - total)
    word = "missing" if total < WEIGHTS_TOTAL else "too many"
    return False, f":red[Total: {total} / {WEIGHTS_TOTAL}: {gap} {word}. They must add up to {WEIGHTS_TOTAL} to save.]"


def queries_problem(count: int, limit: int) -> str | None:
    """Why `count` queries can't be saved (they cost search credits, so there is a cap), or None."""
    if count == 0:
        return "Write at least one query."
    if count > limit:
        return (
            f"{count} queries, but Max queries is {limit}. "
            f"Remove {count - limit}, or raise Max queries."
        )
    return None


def profile_basis(state: dict) -> tuple[str, str]:
    """What the queries are made from. If it changes, the queries on screen are out of date."""
    return (
        state["preferences"].model_dump_json(exclude_none=True),
        state["dealbreakers"].model_dump_json(exclude_none=True),
    )


def describe(node: str, before: dict, after: dict) -> str:
    """One short line on what a step just did, from the state before and after it."""
    newly_rejected = len(after["rejected"]) - len(before["rejected"])
    min_score = after["settings"].score.min_score
    if node == "generate_queries":
        kept = " (the ones you saved, the model was not asked)" if before["queries"] else ""
        return f"{len(after['queries'])} queries{kept}"
    if node == "search_jobs":
        return f"{len(after['hits'])} results"
    if node == "deduplicate":
        return f"{len(after['unique_hits'])} new jobs out of {len(after['hits'])} results"
    if node == "filter_by_title":
        return f"{len(after['candidates'])} kept, {newly_rejected} rejected"
    if node == "fetch_pages":
        return f"{len(after['pages'])} of {len(before['candidates'])} pages downloaded"
    if node == "extract_jobs":
        return f"{len(after['jobs'])} job postings, {newly_rejected} were not postings"
    if node == "filter_jobs":
        return f"{len(after['jobs'])} kept, {newly_rejected} rejected"
    if node == "score_jobs":
        return f"{len(after['scored_jobs'])} matches (score >= {min_score}), {newly_rejected} rejected"
    if node == "write_report":
        return "done"
    return ""


# ----------------------------- settings editor -------------------------
def cfg_key(name: str) -> str:
    return f"cfg_{name}_{st.session_state.get('cfg_version', 0)}"


# The buttons run BEFORE the page is redrawn, which is the only moment a widget's value can be
# replaced from code. The result is shown by settings_editor through a "flash" message.
def save_settings_clicked() -> None:
    typed = {name: st.session_state.get(cfg_key(name)) for name in config_store.FIELDS}
    try:
        if any(value is None for value in typed.values()):
            raise ConfigError("Fill in every field before saving.")
        config_store.save_settings(config_store.with_values(load_settings(), typed))
    except ConfigError as e:
        st.session_state.cfg_flash = ("error", f"Not saved. {e}")
        return
    st.session_state.cfg_flash = ("success", f"Saved to {CONFIG_PATH}. The next run will use it.")


def discard_settings_clicked() -> None:
    for name in config_store.FIELDS:
        st.session_state.pop(cfg_key(name), None)
    st.session_state.cfg_version += 1  # new widgets, filled again from the saved file
    st.session_state.cfg_flash = ("success", "Your edits were discarded.")


def settings_editor(saved: Settings) -> None:
    st.session_state.setdefault("cfg_version", 0)
    values = config_store.editable_values(saved)

    flash = st.session_state.pop("cfg_flash", None)
    if flash:
        kind, message = flash
        (st.success if kind == "success" else st.error)(message)

    with st.expander("Search settings", expanded=True):
        st.caption(
            f"Saved to {CONFIG_PATH.name} when you press Save. A run uses the saved values."
        )
        c1, c2, c3 = st.columns(3)
        options = time_range_options(values["time_range"])
        time_range = c1.selectbox(
            "Time range", options, index=options.index(values["time_range"]), key=cfg_key("time_range"),
            help="How far back the search looks.",
        )
        results = c2.number_input(
            "Results per query", min_value=1, max_value=20, step=1, value=values["results_per_query"],
            key=cfg_key("results_per_query"), help="Results the search returns for each query (1 to 20).",
        )
        queries = c3.number_input(
            "Max queries", min_value=1, max_value=20, step=1, value=values["max_queries"],
            key=cfg_key("max_queries"), help="Search queries per run (1 to 20). Each one costs search credits.",
        )
        c4, c5, c6 = st.columns(3)
        max_age = c4.number_input(
            "Max age of a job (days)", min_value=1, step=1, value=values["max_age_days"],
            key=cfg_key("max_age_days"),
            help="Jobs posted longer ago than this are rejected after their page is read.",
        )
        pages = c5.number_input(
            "Max pages to read (recommended 20 to 30)", min_value=1, step=1, value=values["max_pages"],
            key=cfg_key("max_pages"),
            help="Pages downloaded and read per run. It bounds the search and AI cost.",
        )
        min_score = c6.number_input(
            "Minimum score", min_value=0, max_value=100, step=1, value=values["min_score"],
            key=cfg_key("min_score"), help="Jobs scoring below this (0 to 100) are rejected.",
        )

        if results is not None and queries is not None:
            ceiling = int(results) * int(queries)
            st.caption(
                f"Up to {ceiling} search results per run ({queries} queries × {results} results). "
                "At most that many pages can be read, and fewer after duplicates and jobs already seen."
            )
        if time_range in RANGE_DAYS and max_age is not None and max_age < RANGE_DAYS[time_range]:
            st.caption(
                f":orange[Max age is shorter than the time range ({time_range}): the search can return "
                "jobs that are then rejected for being too old, after their page was already read.]"
            )

        st.markdown("**Score weights**")
        st.caption(
            "How much each aspect counts in a job's total score. They must add up to "
            f"{WEIGHTS_TOTAL}."
        )
        columns = st.columns(len(WEIGHT_NAMES))
        weights = {}
        for column, name in zip(columns, WEIGHT_NAMES, strict=True):
            weights[name] = column.number_input(
                WEIGHT_LABELS[name], min_value=0, max_value=WEIGHTS_TOTAL, step=1,
                value=values[name], key=cfg_key(name),
            )
        total = sum(w or 0 for w in weights.values())
        valid, status = weights_status(total)
        st.markdown(status)

        typed = {
            "time_range": time_range, "results_per_query": results, "max_queries": queries,
            "max_age_days": max_age, "max_pages": pages, "min_score": min_score, **weights,
        }
        if typed != values:
            st.caption(":orange[You have changes that are not saved yet. A run uses the saved values.]")
        save_column, discard_column, _ = st.columns([1, 2, 6])
        save_column.button(
            "Save settings", type="primary", key="cfg_save", on_click=save_settings_clicked,
            disabled=not valid,
        )
        discard_column.button(
            "Discard edits", key="cfg_discard", on_click=discard_settings_clicked,
            help="Throws away what you typed and goes back to the saved values.",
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
        st.session_state.domain_flash = ("error", f"Not added. {e}")
        return
    st.session_state.pop(use_key(domain), None)  # a new board starts ticked
    st.session_state.domain_flash = ("success", f"Added {domain} to {CONFIG_PATH.name}.")


def remove_domain_clicked(domain: str) -> None:
    try:
        config_store.remove_domain(domain)
    except ConfigError as e:
        st.session_state.domain_flash = ("error", f"Not removed. {e}")
        return
    st.session_state.pop(use_key(domain), None)
    st.session_state.domain_flash = ("success", f"Removed {domain} from {CONFIG_PATH.name}.")


def select_domains_clicked(domains: list[str], checked: bool) -> None:
    for domain in domains:
        st.session_state[use_key(domain)] = checked


def domains_picker(saved: Settings) -> list[str]:
    """Show the job boards of config.toml, each with a checkbox. Returns the ticked ones."""
    domains = saved.search.domains

    flash = st.session_state.pop("domain_flash", None)
    if flash:
        kind, message = flash
        (st.success if kind == "success" else st.error)(message)

    with st.expander("Job boards", expanded=True):
        st.caption(
            f"Tick the boards this run will search. Add and Remove (✕) are saved to "
            f"{CONFIG_PATH.name} at once. The ticks are only for the next run and are not saved."
        )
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
                    help=f"Remove {domain} from {CONFIG_PATH.name}.",
                )

        all_column, none_column, count_column = st.columns([1, 1, 6], vertical_alignment="center")
        all_column.button(
            "Select all", key="run_select_all", on_click=select_domains_clicked, args=(domains, True)
        )
        none_column.button(
            "Select none", key="run_select_none", on_click=select_domains_clicked, args=(domains, False)
        )
        count_column.write(f"**{len(selected)} of {len(domains)}** job boards will be searched.")

        with st.form("domain_add", clear_on_submit=True, border=False):
            text_column, button_column, _ = st.columns([3, 1, 5], vertical_alignment="bottom")
            text_column.text_input(
                "Add a job board", key="domain_new", placeholder="example.com",
                help="A bare domain, like gupy.io. A full address is shortened to its domain.",
            )
            button_column.form_submit_button("Add", on_click=add_domain_clicked)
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
        st.session_state.queries_flash = ("error", f"Not saved. {problem}")
        return
    st.session_state.run_queries = queries
    st.session_state.queries_editing = False
    st.session_state.queries_flash = ("success", "Queries saved. The next run will use them.")


def cancel_queries_clicked() -> None:
    st.session_state.queries_editing = False


def discard_queries_clicked() -> None:
    st.session_state.run_queries = None
    st.session_state.queries_editing = False
    st.session_state.queries_flash = ("success", "Queries discarded. The run will generate new ones.")


def generate_queries_now(settings: Settings, state: dict) -> None:
    """Ask the model for queries (one AI call) and keep them for the next run."""
    with st.spinner("Generating the queries..."):
        try:
            queries = request_queries(settings, state["preferences"], state["dealbreakers"])
        except Exception as e:  # a missing key, no network, a model error...
            log.exception("could not generate the queries")
            st.session_state.queries_flash = ("error", f"Could not generate the queries: {e}")
        else:
            if queries:
                st.session_state.run_queries = queries
                st.session_state.run_queries_basis = profile_basis(state)
                st.session_state.queries_flash = (
                    "success", f"{len(queries)} queries generated. Edit them if you want, then run."
                )
            else:
                st.session_state.queries_flash = ("error", "The model returned no usable queries.")
    st.rerun()  # draw the page again with the new queries


def queries_panel(settings: Settings, state: dict | None) -> tuple[list[str], bool]:
    """Show, generate and edit the queries of the next run.

    Returns (the saved queries, or [] if there are none; whether they are being edited now).
    """
    limit = settings.search.max_queries
    queries = list(st.session_state.get("run_queries") or [])
    editing = bool(st.session_state.get("queries_editing"))

    flash = st.session_state.pop("queries_flash", None)
    if flash:
        kind, message = flash
        (st.success if kind == "success" else st.error)(message)

    with st.expander("Search queries", expanded=True):
        st.caption(
            "Optional. Generate the queries to look at them, edit them if you want, and the next "
            "run uses them as they are (no AI call for the queries). They are kept only while "
            "this page is open and are cleared when the run finishes. Without them, the run "
            "generates its own."
        )

        if editing:
            text = st.text_area(
                "One query per line", key="queries_text", height=300,
                help="Empty lines and repeated queries are dropped when you save.",
            )
            typed = parse_queries(text)
            problem = queries_problem(len(typed), limit)
            st.markdown(f":red[{problem}]" if problem else f":green[{len(typed)} / {limit} queries]")
            save_column, cancel_column, _ = st.columns([1, 1, 6])
            save_column.button(
                "Save queries", type="primary", key="queries_save",
                on_click=save_queries_clicked, args=(limit,), disabled=problem is not None,
            )
            cancel_column.button("Cancel", key="queries_cancel", on_click=cancel_queries_clicked)
            return queries, True

        if not queries:
            st.write("No queries yet.")
            if st.button("Generate queries", key="queries_generate", disabled=state is None):
                generate_queries_now(settings, state)
            return [], False

        st.code("\n".join(queries), language=None, line_numbers=True, wrap_lines=True)
        st.markdown(f":green[{len(queries)} / {limit} queries]" if len(queries) <= limit else
                    f":orange[{len(queries)} queries, but Max queries is now {limit}: only the "
                    f"first {limit} will be used.]")
        if state is not None and st.session_state.get("run_queries_basis") != profile_basis(state):
            st.caption(
                ":orange[Your profile changed after these queries were made. They are used as "
                "they are. Press Generate again to make new ones.]"
            )
        edit_column, again_column, discard_column, _ = st.columns([1, 2, 1, 5])
        edit_column.button("Edit", key="queries_edit", on_click=edit_queries_clicked)
        if again_column.button(
            "Generate again", key="queries_again", disabled=state is None,
            help="Asks the model again (one AI call) and replaces these queries.",
        ):
            generate_queries_now(settings, state)
        discard_column.button(
            "Discard", key="queries_discard", on_click=discard_queries_clicked,
            help="Throws these queries away. The run will generate its own.",
        )
    return queries, False


# ----------------------------- screen ----------------------------------
def show_setup(checks: list[dict]) -> None:
    missing = [c for c in checks if c["status"] == "missing"]
    with st.expander("Setup check", expanded=bool(missing)):
        for c in checks:
            mark = {"found": "✓", "missing": "✗", "unknown": "?"}[c["status"]]
            note = {"found": "found", "missing": "MISSING, add it to your .env file",
                    "unknown": "can't be checked here"}[c["status"]]
            st.write(f"{mark} `{c['name']}` ({c['needed_by']}): {note}")
        st.caption("Keys are read from your .env file. They are never shown here.")


def execute(state: dict) -> bool:
    """Run the pipeline with live progress. True if it finished, False if it failed."""
    steps = list(NODES)  # the steps, in running order
    progress = st.progress(0.0)
    done, seen = 0, set()
    with st.status(f"Running: {NODE_LABELS[steps[0]]}", expanded=True) as status:

        def on_step(node: str, before: dict, after: dict) -> None:
            nonlocal done
            done += 1
            seen.add(node)
            detail = describe(node, before, after)
            status.write(f"✓ {NODE_LABELS.get(node, node)}" + (f": {detail}" if detail else ""))
            progress.progress(min(done / len(steps), 1.0))
            if done < len(steps):
                status.update(label=f"Running: {NODE_LABELS.get(steps[done], '...')}")

        try:
            result = run_pipeline(RunTrigger.UI, state=state, on_step=on_step)
        except PipelineError as e:
            status.update(label="The run failed", state="error")
            st.error(f"The run stopped during \"{NODE_LABELS.get(e.step, e.step)}\": "
                     f"{e.cause}\n\nNothing was saved, so you can fix the problem and run again. "
                     "The run is recorded in Jobs > History.")
            return False
        if "save_jobs" not in seen:  # this step changes nothing, so it may not report
            status.write(f"✓ {NODE_LABELS['save_jobs']}")
        status.update(label="Run complete", state="complete", expanded=False)
    progress.progress(1.0)
    st.session_state.last_run = {
        "summary": {COUNTER_LABELS[name]: value for name, value in asdict(result.counters).items()},
        "report_path": result.report_path,
        "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    return True


def show_last_run() -> None:
    last = st.session_state.get("last_run")
    if not last:
        return
    st.divider()
    st.subheader(f"Last run ({last['finished_at']})")
    for column, (label, value) in zip(st.columns(len(last["summary"])), last["summary"].items()):
        column.metric(label, value)
    path = Path(last["report_path"])
    if path.exists():
        text = path.read_text(encoding="utf-8")
        st.download_button("Download the report", data=text, file_name=path.name, mime="text/markdown")
        with st.container(border=True):
            st.markdown(text)


def render() -> None:
    st.subheader("Run the agent")
    try:
        settings = load_settings()  # read on every rerun, so edits to the config file apply at once
    except ConfigError as e:
        st.error(f"The settings file has a problem, fix it and reload this page.\n\n{e}")
        return
    checks = check_keys(settings)
    show_setup(checks)
    settings_editor(settings)
    selected = domains_picker(settings)

    state, problem = None, None
    try:
        state = load_initial_state(settings)
    except FileNotFoundError:
        problem = "No profile saved yet. Create one in the Profile tab first."
    except ValueError as e:
        problem = f"The saved profile is not valid: {e}"
    if problem:
        st.warning(problem)
    else:
        roles = ", ".join(state["preferences"].target_roles)
        st.write(f"The run will use your saved profile. Target roles: **{roles}**")

    queries_slot = st.empty()  # emptied when a run finishes, because its queries are used up
    with queries_slot.container():
        queries, editing = queries_panel(settings, state)

    max_pages = settings.fetch.max_pages
    searches = settings.search.max_queries
    if queries:
        searches = min(len(queries), searches)
    ai_for_queries = "" if queries else "1 for the queries, then "
    st.info(
        f"A run makes up to {searches} searches over {len(selected)} job "
        f"boards, downloads up to {max_pages} "
        f"pages and makes up to {2 * max_pages + (0 if queries else 1)} AI calls "
        f"({ai_for_queries}up to {max_pages} to read pages and {max_pages} to score them). "
        "It takes a few minutes."
    )
    st.caption(
        "Don't change anything else on the page while it runs: that stops the run. "
        "If a run stops early nothing is saved, so you can just run it again. "
        "It is listed as interrupted in Jobs > History."
    )

    if not selected:
        st.warning("Tick at least one job board above to run.")
    if editing:
        st.warning("Save or cancel the edit of the queries before running.")
    ready = (
        problem is None and bool(selected) and not editing
        and not any(c["status"] == "missing" for c in checks)
    )
    if st.button("Run now", type="primary", disabled=not ready):
        # The ticked boards and the saved queries are used for this run only: nothing is written.
        run_state = {
            **state,
            "settings": config_store.with_domains(settings, selected),
            "queries": queries,  # [] when there are none: the run then generates its own
        }
        if execute(run_state):
            st.session_state.run_queries = None  # used up: the next run starts fresh
            st.session_state.run_queries_basis = None
            if queries:
                queries_slot.caption("The queries of that run were used and cleared.")
    show_last_run()
