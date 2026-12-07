"""Every setting you may want to tune, in one validated object.

Where each value comes from (later wins):
  1. the defaults in this file
  2. the config file, data/config.toml (optional: copy config.example.toml to start)

Unknown fields are rejected, so a typo in the file fails loudly instead of being ignored.
No API keys here: those stay in .env.

The settings travel inside the graph state, so every node reads state["settings"]
instead of module-level constants.
"""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import ConfigDict, Field, ValidationError, field_validator, model_validator

from i18n import DEFAULT_LANGUAGE, LANGUAGES
from paths import CONFIG_PATH
from schemas.schemas import StrictModel

# The job boards searched when the config file has no `domains` list. There is one list per
# language of the interface, for the country where that language is the usual one: English for
# the United States, Spanish for Peru, Portuguese for Brazil, German for Germany and Russian for
# Russia. They are a best-effort starting point, not a promise: boards close, change their
# address or refuse automatic readers. Check them once, and add or remove boards in the Run tab
# (that writes your own `domains` list to config.toml, and the defaults stop applying).
DOMAINS_BY_LANGUAGE = {
    "en": [
        "indeed.com", "linkedin.com", "glassdoor.com", "ziprecruiter.com", "wellfound.com",
        "dice.com", "builtin.com",
    ],
    "es": [
        "pe.computrabajo.com", "bumeran.com.pe", "pe.indeed.com", "pe.linkedin.com",
        "aptitus.com", "getonbrd.com",
    ],
    "pt": [
        "gupy.io", "programathor.com.br", "vagas.com.br", "remotar.com.br", "trampos.co",
        "revelo.com.br", "infojobs.com.br",
    ],
    "de": [
        "stepstone.de", "de.indeed.com", "xing.com", "jobware.de", "stellenanzeigen.de",
        "arbeitsagentur.de", "kimeta.de",
    ],
    "ru": [
        "hh.ru", "superjob.ru", "rabota.ru", "career.habr.com", "geekjob.ru", "trudvsem.ru",
        "zarplata.ru",
    ],
}


def default_domains(language: str) -> list[str]:
    """The job boards for `language`. A language without a list uses the English one."""
    return list(DOMAINS_BY_LANGUAGE.get(language, DOMAINS_BY_LANGUAGE[DEFAULT_LANGUAGE]))


class ConfigError(Exception):
    """The config file has a problem. The message is written to be shown to the user."""


class _Section(StrictModel):
    """Unknown fields are rejected (from StrictModel) and a loaded value can't be changed."""

    model_config = ConfigDict(frozen=True)


# ----------------------------- sections --------------------------------
class SearchSettings(_Section):
    # On its own this is the English list. In Settings the default follows ui.language (see
    # Settings.default_domains_of_the_language).
    domains: list[str] = Field(
        default_factory=lambda: default_domains(DEFAULT_LANGUAGE), min_length=1
    )
    time_range: Literal["day", "week", "month", "year"] = "week"
    results_per_query: int = Field(1, ge=1, le=20)  # Tavily allows up to 20
    max_queries: int = Field(1, ge=1, le=20)  # each query costs Tavily credits
    # Jobs posted longer ago than this are rejected after their page is read.
    # Keep it in line with time_range (a week is 7 days).
    max_age_days: int = Field(7, ge=1)

    @field_validator("domains")
    @classmethod
    def check_domains(cls, domains: list[str]) -> list[str]:
        cleaned = []
        for domain in domains:
            domain = domain.strip().lower()
            if not domain or "/" in domain or any(c.isspace() for c in domain):
                raise ValueError(f"{domain!r} should be a bare domain name, like 'example.com'")
            cleaned.append(domain)
        return list(dict.fromkeys(cleaned))  # drop repeats, keep the order


class FetchSettings(_Section):
    max_pages: int = Field(15, ge=1)  # pages downloaded and read per run: bounds the cost
    extract_depth: Literal["basic", "advanced"] = "basic"  # advanced: JS-heavy pages, costs more


class ScoreWeights(_Section):
    """How much each aspect counts in the total. Only the proportions matter.

    The names must match the aspects the scoring model judges.
    """

    role: int = Field(30, ge=0)
    stack: int = Field(30, ge=0)
    experience: int = Field(20, ge=0)
    logistics: int = Field(15, ge=0)
    salary: int = Field(5, ge=0)

    @model_validator(mode="after")
    def check_some_weight(self) -> "ScoreWeights":
        if not any(self.model_dump().values()):
            raise ValueError("at least one weight must be above 0")
        return self


class ScoreSettings(_Section):
    min_score: int = Field(60, ge=0, le=100)  # jobs below this are rejected
    weights: ScoreWeights = Field(default_factory=ScoreWeights)


class ModelSettings(_Section):
    """Models as "provider:model", for any provider LangChain supports."""

    query: str = Field("openai:gpt-5-nano", min_length=1)
    extract: str = Field("openai:gpt-4o-mini", min_length=1)
    score: str = Field("openai:gpt-4o-mini", min_length=1)
    parse: str = Field("openai:gpt-4o-mini", min_length=1)  # reads your CV in the Profile tab


class UiSettings(_Section):
    """The language of the interface. The Streamlit language selector writes `language` (see
    config_store.save_language). It is also the language of the prompts the AI steps use and of
    the default job boards, so a run from the command line follows it too."""

    language: str = DEFAULT_LANGUAGE  # one of i18n.LANGUAGES: en, es, pt, de, ru

    @field_validator("language")
    @classmethod
    def check_language(cls, language: str) -> str:
        if language not in LANGUAGES:
            codes = ", ".join(LANGUAGES)
            raise ValueError(f"{language!r} is not a language of the interface; use one of {codes}")
        return language


class Settings(_Section):
    search: SearchSettings = Field(default_factory=SearchSettings)
    fetch: FetchSettings = Field(default_factory=FetchSettings)
    score: ScoreSettings = Field(default_factory=ScoreSettings)
    models: ModelSettings = Field(default_factory=ModelSettings)
    ui: UiSettings = Field(default_factory=UiSettings)

    @model_validator(mode="before")
    @classmethod
    def default_domains_of_the_language(cls, data):
        """Job boards you did not choose follow the language of the interface.

        If the settings do not say which `domains` to search, the list of the language in
        `ui.language` is used. A `domains` list that is written down always wins.
        """
        if not isinstance(data, dict):
            return data
        search = data.get("search", {})
        if not isinstance(search, dict) or "domains" in search:
            return data
        ui = data.get("ui", {})
        language = ui.get("language") if isinstance(ui, dict) else getattr(ui, "language", None)
        return {**data, "search": {**search, "domains": default_domains(language)}}


# ----------------------------- loading ---------------------------------
def read_config_file(path: Path) -> dict:
    """The parsed TOML file, or {} if there is no file."""
    if not path.exists():
        return {}
    try:
        # utf-8-sig also accepts a file saved with a BOM, as some Windows editors do
        return tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ConfigError(f"{path} is not valid TOML: {e}") from e
    except OSError as e:
        raise ConfigError(f"Could not read {path}: {e}") from e


def format_errors(error: ValidationError) -> list[str]:
    lines = []
    for e in error.errors():
        where = " → ".join(str(part) for part in e["loc"]) or "(top level)"
        if e["type"] == "extra_forbidden":
            lines.append(f"{where}: unknown setting (check the spelling)")
            continue
        line = f"{where}: {e['msg']}"
        if isinstance(e.get("input"), str | int | float | bool):
            line += f" (got {e['input']!r})"
        lines.append(line)
    return lines


def with_language(settings: Settings, language: str) -> Settings:
    """The same settings with the interface language replaced by `language`.

    The Run tab uses it so that a run follows the language the user is looking at (it picks the
    prompts and the default job boards), even if that choice could not be written to config.toml.
    Job boards you chose yourself are kept; the default ones follow the new language.
    """
    if settings.ui.language == language:
        return settings
    changes: dict = {"ui": UiSettings(language=language)}
    if list(settings.search.domains) == default_domains(settings.ui.language):
        boards = default_domains(language)
        changes["search"] = settings.search.model_copy(update={"domains": boards})
    return settings.model_copy(update=changes)


def load_settings(path: Path | str | None = None) -> Settings:
    """The defaults, with the config file's values on top.

    A missing file is fine (the defaults are used). A file with a problem raises ConfigError.
    `path` exists for tests; normally call load_settings() with no arguments.
    """
    path = Path(path) if path is not None else CONFIG_PATH
    try:
        return Settings.model_validate(read_config_file(path))
    except ValidationError as e:
        problems = "\n".join(f"  - {line}" for line in format_errors(e))
        raise ConfigError(f"Invalid settings in {path}:\n{problems}") from e
