"""
backend.domain.job_prescore
===========================

Deterministic pre-score between a posting and a CV text.

It exists so a whole result list can be ordered by match without an LLM
call per posting: providers are throttled per IP, and a deep match costs
tokens. The score is a ranking hint, not a judgement — the deep match is
what explains a fit.

The composite
-------------
The score follows the deterministic ATS matchers (``srbhr/Resume-Matcher``):
a weighted composite of components, each of which measures one thing.

    keyword_match   0.40   the keywords of the posting the CV names
    skills_coverage 0.20   the technologies the posting asks for
    title_match     0.15   the role (and the seniority) the CV shows
    criteria_match  0.25   the criteria of the posting the CV satisfies

A component that *cannot be scored* contributes ``None`` and its weight is
**redistributed** over the components that could be scored. It is never
counted as a zero: a posting without criteria, a CV that names no role or
a board that publishes no technologies would otherwise be punished for
the silence of the source, not for a real mismatch.

Function words and role words are excluded from the keyword set: every
posting names a role, so "developer" or "ingeniero" says nothing about
how well this CV fits. The role itself is compared in its own component,
where "engineer" and "ingeniero" do count — as the same role.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Mapping

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.\-]*")

_FUNCTION_WORDS = frozenset({
    # Spanish
    "de", "del", "la", "las", "el", "los", "un", "una", "uno", "y", "o", "u",
    "en", "con", "por", "para", "sin", "sobre", "entre", "como", "que",
    # English
    "the", "of", "and", "or", "in", "on", "at", "to", "for", "with", "a", "an",
    "from", "by", "as", "is", "are",
})

_ROLE_WORDS = frozenset({
    "developer", "developers", "engineer", "engineers", "analyst", "analysts",
    "programmer", "specialist", "manager", "architect", "designer",
    "consultant", "administrator", "intern", "senior", "junior", "lead",
    "desarrollador", "desarrolladora", "ingeniero", "ingeniera", "analista",
    "programador", "programadora", "especialista", "tecnico", "técnico",
    "coordinador", "coordinadora", "asistente", "auxiliar", "supervisor",
    "operario", "ejecutivo", "ejecutiva", "lider", "líder",
})

_MIN_TOKEN_LENGTH = 3

# ---------------------------------------------------------------------------
# The composite.
# ---------------------------------------------------------------------------

#: The weight of the keyword component (the title keywords the CV names).
WEIGHT_KEYWORD_MATCH = 0.40
#: The weight of the skills component (the technologies the posting wants).
WEIGHT_SKILLS_COVERAGE = 0.20
#: The weight of the title component (the role and seniority of the CV).
WEIGHT_TITLE_MATCH = 0.15
#: The weight of the criteria component (the posting's criteria the CV
#: satisfies). It only exists when the board publishes criteria.
WEIGHT_CRITERIA_MATCH = 0.25

#: The components of the composite, in the order they are reported.
COMPONENT_WEIGHTS: tuple[tuple[str, float], ...] = (
    ("keyword_match", WEIGHT_KEYWORD_MATCH),
    ("skills_coverage", WEIGHT_SKILLS_COVERAGE),
    ("title_match", WEIGHT_TITLE_MATCH),
    ("criteria_match", WEIGHT_CRITERIA_MATCH),
)

# ---------------------------------------------------------------------------
# Skills.
# ---------------------------------------------------------------------------

#: A small, local taxonomy of the technologies a posting asks for.
#:
#: It is deliberately local and dependency-free: a skill the taxonomy does
#: not know is simply not counted, so a component that has nothing to
#: score stays ``None`` instead of dragging the score down.
_SKILL_PHRASES: tuple[str, ...] = (
    # Languages
    "python", "java", "javascript", "typescript", "php", "ruby", "rust",
    "kotlin", "swift", "scala", "perl", "dart", "bash", "shell", "sql",
    "html", "css", "sass", "less", "c++", "c#", "objective-c", "cobol",
    "abap", "matlab", "solidity", "groovy", "elixir", "haskell", "clojure",
    "lua", "pascal", "visual basic",
    # Frameworks and libraries
    "django", "flask", "fastapi", "rails", "laravel", "symfony", "spring",
    "spring boot", "react", "reactjs", "angular", "vue", "vuejs", "svelte",
    "nextjs", "nuxt", "express", "nestjs", "jquery", "bootstrap",
    "tailwind", "tailwindcss", "pydantic", "celery", "pytest", "unittest",
    "jest", "mocha", "redux", "mobx", "graphql", "grpc", "rest", "soap",
    "pandas", "numpy", "scipy", "matplotlib", "seaborn", "tensorflow",
    "pytorch", "keras", "scikit-learn", "spark", "flink", "hadoop", "hive",
    "airflow", "dbt", "lodash", "axios", "openapi", "microservices",
    # Data
    "postgres", "postgresql", "mysql", "mariadb", "mssql", "sqlserver",
    "oracle", "mongodb", "redis", "memcached", "elasticsearch", "elastic",
    "dynamodb", "cassandra", "snowflake", "bigquery", "redshift",
    "clickhouse", "kafka", "rabbitmq", "salesforce", "tableau", "power bi",
    "powerbi", "excel", "looker", "databricks", "powerquery",
    # Infrastructure and cloud
    "aws", "azure", "gcp", "docker", "kubernetes", "terraform", "ansible",
    "jenkins", "gitlab", "github", "bitbucket", "git", "nginx", "apache",
    "linux", "unix", "windows", "serverless", "lambda", "cloudformation",
    "splunk", "datadog", "grafana", "prometheus", "sentry", "newrelic",
    "devops", "ci/cd", "unit testing", "agile", "scrum", "kanban",
    "waterfall", "tdd", "mvc", "ddd", "jira", "confluence", "sonarqube",
    # Domain
    "machine learning", "deep learning", "data science", "nlp",
    "computer vision", "etl", "business intelligence", "blockchain",
    "seo", "google analytics", "hubspot", "sap", "powerpoint", "wordpress",
)


def _compile_skill_pattern() -> re.Pattern[str]:
    """Build the pattern that finds the skills of a text."""
    alternatives = []
    for phrase in _SKILL_PHRASES:
        escaped = re.escape(phrase).replace(r"\ ", r"\s+")
        alternatives.append(escaped)
    # The lookarounds are not word boundaries: a skill may end with a
    # symbol ("c++", "ci/cd") and then there is no word boundary.
    return re.compile(
        r"(?<!\w)(?:" + "|".join(alternatives) + r")(?!\w)",
        re.IGNORECASE,
    )


_SKILL_PATTERN = _compile_skill_pattern()

# ---------------------------------------------------------------------------
# Roles, seniority and languages.
# ---------------------------------------------------------------------------

#: The role families: the same role, in the two languages of the market.
_ROLE_FAMILIES: dict[str, str] = {
    "developer": "dev", "developers": "dev", "desarrollador": "dev",
    "desarrolladora": "dev", "programador": "dev", "programadora": "dev",
    "ingeniero": "dev", "ingeniera": "dev", "engineer": "dev",
    "engineers": "dev", "software": "dev",
    "analyst": "analyst", "analysts": "analyst", "analista": "analyst",
    "analistas": "analyst", "scientist": "data", "cientifico": "data",
    "cientifica": "data",
    "designer": "design", "designers": "design", "disenador": "design",
    "disenadora": "design",
    "tester": "qa", "testers": "qa", "qa": "qa",
    "devops": "devops", "sre": "devops",
    "sales": "sales", "comercial": "sales", "vendedor": "sales",
    "vendedora": "sales",
    "marketing": "marketing", "mercadeo": "marketing",
    "recruiter": "hr", "reclutador": "hr", "reclutadora": "hr",
    "accountant": "accounting", "contador": "accounting",
    "contable": "accounting",
    "teacher": "education", "profesor": "education", "docente": "education",
    "nurse": "health", "enfermer": "health", "enfermera": "health",
    "chef": "gastronomy", "cocinero": "gastronomy", "cocinera": "gastronomy",
    "manager": "management", "gerente": "management",
}

#: The levels of seniority, and the words that name them.
_SENIORITY_LEVELS: dict[str, str] = {
    "senior": "senior",
    "semisenior": "semisenior",
    "junior": "junior",
    "entry": "entry",
    "entrylevel": "entry",
    "lead": "lead",
    "staff": "staff",
    "intern": "intern",
    "pasante": "intern",
    "practicante": "intern",
    "trainee": "intern",
}

#: The languages a criterion can ask for, and the words that name them.
_LANGUAGES: dict[str, tuple[str, ...]] = {
    "espanol": ("espanol", "spanish", "castellano"),
    "ingles": ("ingles", "english"),
    "portugues": ("portugues", "portuguese"),
    "frances": ("frances", "french"),
    "aleman": ("aleman", "german"),
    "italiano": ("italiano", "italian"),
}


@dataclass(frozen=True)
class PrescoreComponent:
    """One component of the weighted composite.

    ``value`` is ``None`` when the component could not be scored: the
    posting names no technology, the CV shows no role, the board
    published no criteria. Such a component is **not** a zero.

    ``weight`` is the effective weight, after the redistribution: the
    weights of the scored components always add up to 1.0.
    """

    name: str
    weight: float
    value: float | None


@dataclass(frozen=True)
class Prescore:
    """Pre-score of one posting against one CV.

    ``matched_keywords`` and ``missing_keywords`` exist so the UI can
    show why a posting ranked where it did.
    """

    score: int
    matched_keywords: tuple[str, ...]
    missing_keywords: tuple[str, ...]
    components: tuple[PrescoreComponent, ...] = ()


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _tokens(text: str) -> list[str]:
    """Return every token of ``text``, lowercased and without accents."""
    return _TOKEN_RE.findall(_strip_accents(text or "").lower())


def _keywords(text: str) -> list[str]:
    """Return the meaningful tokens of ``text``, in order, without repeats."""
    keywords: list[str] = []
    seen: set[str] = set()
    for token in _tokens(text):
        if len(token) < _MIN_TOKEN_LENGTH:
            continue
        if token in _FUNCTION_WORDS or token in _ROLE_WORDS:
            continue
        if token in seen:
            continue
        seen.add(token)
        keywords.append(token)
    return keywords


def _skills(text: str) -> list[str]:
    """Return the skills ``text`` names, in order, without repeats."""
    normalized = _strip_accents(text or "").lower()
    skills: list[str] = []
    seen: set[str] = set()
    for match in _SKILL_PATTERN.finditer(normalized):
        skill = " ".join(match.group(0).split())
        if skill in seen:
            continue
        seen.add(skill)
        skills.append(skill)
    return skills


def _role_markers(text: str) -> set[tuple[str, str]]:
    """Return the roles and the seniority levels ``text`` names.

    A marker is a ``("role", family)`` or a ``("seniority", level)``
    pair. The family is what makes "engineer" and "ingeniero" the same
    role in the two languages of the market.
    """
    markers: set[tuple[str, str]] = set()
    for token in _tokens(text):
        normalized = token.replace("-", "")
        if normalized in _SENIORITY_LEVELS:
            markers.add(("seniority", _SENIORITY_LEVELS[normalized]))
            continue
        family = _ROLE_FAMILIES.get(token)
        if family is not None:
            markers.add(("role", family))
        elif token in _ROLE_WORDS:
            markers.add(("role", token))
    return markers


def _language_of(token: str) -> str | None:
    """Return the canonical name of the language ``token`` names."""
    for canonical, aliases in _LANGUAGES.items():
        if token in aliases:
            return canonical
    return None


def _criteria_facts(criteria: Mapping[str, str] | None) -> list[tuple[str, str]]:
    """Return the criteria facts a CV can be checked against.

    Only the facts the CV can settle are kept: the seniority, the
    language and the role. A criterion that says nothing the CV can
    answer (the contract type, the salary, the sector) is not evidence
    either way, so it is left out instead of counted as a failure.
    """
    facts: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for value in (criteria or {}).values():
        for token in _tokens(value or ""):
            normalized = token.replace("-", "")
            fact: tuple[str, str] | None = None
            if normalized in _SENIORITY_LEVELS:
                fact = ("seniority", _SENIORITY_LEVELS[normalized])
            else:
                language = _language_of(token)
                if language is not None:
                    fact = ("language", language)
                elif token in _ROLE_FAMILIES:
                    fact = ("role", _ROLE_FAMILIES[token])
            if fact is None or fact in seen:
                continue
            seen.add(fact)
            facts.append(fact)
    return facts


def _fact_covered(
    fact: tuple[str, str],
    cv_tokens: set[str],
    cv_markers: set[tuple[str, str]],
) -> bool:
    """Return whether the CV shows the fact a criterion asks for."""
    kind, value = fact
    if kind == "language":
        return any(alias in cv_tokens for alias in _LANGUAGES[value])
    return (kind, value) in cv_markers


def prescore_title(
    title: str,
    cv_text: str,
    *,
    criteria: Mapping[str, str] | None = None,
) -> Prescore:
    """Score how well a posting fits a CV (0-100).

    ``criteria`` are the structured facts the board published for the
    posting (the seniority, the language it asks for, ...). They feed
    the criteria component; without them that component is ``None`` and
    its weight is redistributed over the others.
    """
    title_keywords = _keywords(title or "")
    cv_tokens = set(_tokens(cv_text or ""))
    cv_keywords = set(_keywords(cv_text or ""))
    cv_skills = set(_skills(cv_text or ""))
    cv_markers = _role_markers(cv_text or "")

    matched = tuple(keyword for keyword in title_keywords if keyword in cv_keywords)
    missing = tuple(keyword for keyword in title_keywords if keyword not in cv_keywords)

    values: dict[str, float | None] = {}

    # keyword_match: the keywords of the posting the CV already names.
    values["keyword_match"] = (
        len(matched) / len(title_keywords) if title_keywords else None
    )

    # skills_coverage: the technologies the posting asks for, in the
    # title and in the criteria, that the CV covers.
    posting_skills = _skills(title or "")
    for value in (criteria or {}).values():
        for skill in _skills(value or ""):
            if skill not in posting_skills:
                posting_skills.append(skill)
    values["skills_coverage"] = (
        sum(1 for skill in posting_skills if skill in cv_skills) / len(posting_skills)
        if posting_skills
        else None
    )

    # title_match: the role and the seniority of the posting the CV shows.
    markers = _role_markers(title or "")
    values["title_match"] = (
        sum(1 for marker in markers if marker in cv_markers) / len(markers)
        if markers and cv_markers
        else None
    )

    # criteria_match: the criteria of the posting the CV satisfies.
    facts = _criteria_facts(criteria)
    values["criteria_match"] = (
        sum(1 for fact in facts if _fact_covered(fact, cv_tokens, cv_markers)) / len(facts)
        if facts
        else None
    )

    scored = {name: value for name, value in values.items() if value is not None}
    if not scored:
        components = tuple(
            PrescoreComponent(name=name, weight=0.0, value=None)
            for name, _weight in COMPONENT_WEIGHTS
        )
        return Prescore(
            score=0,
            matched_keywords=matched,
            missing_keywords=missing,
            components=components,
        )

    # The weight of the components that could not be scored is spread
    # over the ones that could: a missing component is not a zero.
    total_weight = sum(
        weight for name, weight in COMPONENT_WEIGHTS if name in scored
    )
    components = tuple(
        PrescoreComponent(
            name=name,
            weight=(weight / total_weight) if name in scored else 0.0,
            value=values[name],
        )
        for name, weight in COMPONENT_WEIGHTS
    )
    weighted = sum(
        weight * values[name] for name, weight in COMPONENT_WEIGHTS if name in scored
    )
    score = round(100 * weighted / total_weight)
    return Prescore(
        score=score,
        matched_keywords=matched,
        missing_keywords=missing,
        components=components,
    )


__all__ = [
    "COMPONENT_WEIGHTS",
    "WEIGHT_CRITERIA_MATCH",
    "WEIGHT_KEYWORD_MATCH",
    "WEIGHT_SKILLS_COVERAGE",
    "WEIGHT_TITLE_MATCH",
    "Prescore",
    "PrescoreComponent",
    "prescore_title",
]
