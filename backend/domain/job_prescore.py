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

    requirements_match 0.60   the requirements of the posting the CV covers
    title_match        0.15   the role (and the seniority) the CV shows
    criteria_match     0.25   the criteria of the posting the CV satisfies

What the posting asks for
-------------------------
The component that carries the weight is the **requirements coverage**:
the technologies and the concrete skills the posting asks for, taken from
its title, from its criteria and from its description — the description
only when the provider already carries it in the listing (BuscoTrabajo
and Get on Board do, LinkedIn and Computrabajo do not).

The score of the component is the fraction of those requirements the CV
covers. It measures what the posting *asks for*, not how long its title
is: the generic words of a title ("remote", "work", "full", "senior",
"desarrollo", "engineer", "software") are not requirements and never
count.

``matched_keywords`` and ``missing_keywords`` are the requirements the CV
covers and the ones it lacks: the first is what the card shows as a
coincidence, the second what it shows as the gap the user acts on. A
posting that names no requirement shows neither.

A component that *cannot be scored* contributes ``None`` and its weight is
**redistributed** over the components that could be scored. It is never
counted as a zero: a posting without criteria, a CV that names no role
or a board that publishes no technologies would otherwise be punished for
the silence of the source, not for a real mismatch.

The requirements are the one exception, and the exception is the point:
when the posting names no requirement we could read, their weight stays
in the denominator as the question the estimate could not answer. A
posting we could not check therefore never claims a perfect match, and a
short generic title stops outranking a specific posting whose stack the
CV covers.

Function words and role words are not requirements either: every posting
names a role, so "developer" or "ingeniero" says nothing about how well
this CV fits. The role itself is compared in its own component, where
"engineer" and "ingeniero" do count — as the same role.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Mapping

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+#.\-]*")

_ROLE_WORDS = frozenset({
    "developer", "developers", "engineer", "engineers", "analyst", "analysts",
    "programmer", "specialist", "manager", "architect", "designer",
    "consultant", "administrator", "intern", "senior", "junior", "lead",
    "desarrollador", "desarrolladora", "ingeniero", "ingeniera", "analista",
    "programador", "programadora", "especialista", "tecnico", "técnico",
    "coordinador", "coordinadora", "asistente", "auxiliar", "supervisor",
    "operario", "ejecutivo", "ejecutiva", "lider", "líder",
})

# ---------------------------------------------------------------------------
# The composite.
# ---------------------------------------------------------------------------

#: The weight of the requirements component (the asks of the posting the
#: CV covers). It carries the weight the keyword and the skills
#: components used to carry together.
WEIGHT_REQUIREMENTS_MATCH = 0.60
#: The weight of the title component (the role and seniority of the CV).
WEIGHT_TITLE_MATCH = 0.15
#: The weight of the criteria component (the posting's criteria the CV
#: satisfies). It only exists when the board publishes criteria.
WEIGHT_CRITERIA_MATCH = 0.25

#: The components of the composite, in the order they are reported.
COMPONENT_WEIGHTS: tuple[tuple[str, float], ...] = (
    ("requirements_match", WEIGHT_REQUIREMENTS_MATCH),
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
    # "less" (the CSS preprocessor) is not in the list: in a job posting
    # "less than three years of experience" is far more common than the
    # preprocessor, and a false requirement shows up as a gap the user
    # did not ask for.
    "python", "java", "javascript", "typescript", "php", "ruby", "rust",
    "kotlin", "swift", "scala", "perl", "dart", "bash", "shell", "sql",
    "html", "css", "sass", "c++", "c#", "objective-c", "cobol",
    "abap", "matlab", "solidity", "groovy", "elixir", "haskell", "clojure",
    "lua", "pascal", "visual basic", "golang",
    # Frameworks and libraries
    "django", "flask", "fastapi", "rails", "laravel", "symfony", "spring",
    "spring boot", "react", "reactjs", "angular", "vue", "vuejs", "svelte",
    "nextjs", "nuxt", "express", "nestjs", "jquery", "bootstrap",
    "tailwind", "tailwindcss", "pydantic", "celery", "pytest", "unittest",
    "jest", "mocha", "redux", "mobx", "graphql", "grpc", "rest", "soap",
    "pandas", "numpy", "scipy", "matplotlib", "seaborn", "tensorflow",
    "pytorch", "keras", "scikit-learn", "spark", "flink", "hadoop", "hive",
    "airflow", "dbt", "lodash", "axios", "openapi", "microservices",
    "node.js", "nodejs", "node", "vue.js", "angular.js", "next.js",
    "socket.io", "prisma", "dotnet", "asp.net", ".net",
    # Data
    "postgres", "postgresql", "mysql", "mariadb", "mssql", "sqlserver",
    "oracle", "mongodb", "redis", "memcached", "elasticsearch", "elastic",
    "dynamodb", "cassandra", "snowflake", "bigquery", "redshift",
    "clickhouse", "kafka", "rabbitmq", "salesforce", "tableau", "power bi",
    "powerbi", "excel", "looker", "databricks", "powerquery",
    # Infrastructure and cloud
    "aws", "azure", "gcp", "docker", "kubernetes", "k8s", "terraform",
    "ansible", "jenkins", "gitlab", "github", "bitbucket", "git", "nginx",
    "apache", "linux", "unix", "windows", "serverless", "lambda",
    "cloudformation", "splunk", "datadog", "grafana", "prometheus", "sentry",
    "newrelic", "devops", "ci/cd", "unit testing", "agile", "scrum",
    "kanban", "waterfall", "tdd", "mvc", "ddd", "jira", "confluence",
    "sonarqube",
    # Domain
    "machine learning", "deep learning", "data science", "nlp",
    "computer vision", "etl", "business intelligence", "blockchain",
    "seo", "google analytics", "hubspot", "sap", "powerpoint", "wordpress",
)

#: The canonical name of the technologies the taxonomy lists twice.
#:
#: A posting that asks for "NodeJS" and a CV that says "Node.js" ask for
#: the same thing: without the alias they would look like a requirement
#: the CV does not cover.
_SKILL_ALIASES: dict[str, str] = {
    "node": "node.js",
    "nodejs": "node.js",
    "reactjs": "react",
    "vuejs": "vue",
    "postgresql": "postgres",
    "sqlserver": "mssql",
    "tailwindcss": "tailwind",
    "powerbi": "power bi",
}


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

    ``weight`` is the effective weight: the weights of the components
    add up to 1.0. The weight of a component that could not be scored
    is redistributed over the ones that could — except for the
    requirements: when the posting named no requirement we could read,
    their weight stays in the denominator as the question the estimate
    could not answer.
    """

    name: str
    weight: float
    value: float | None


@dataclass(frozen=True)
class Prescore:
    """Pre-score of one posting against one CV.

    ``matched_keywords`` and ``missing_keywords`` are the requirements
    the CV covers and the requirements it lacks: they exist so the UI
    can show why a posting ranked where it did.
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


def _skills(text: str) -> list[str]:
    """Return the skills ``text`` names, in order, without repeats."""
    normalized = _strip_accents(text or "").lower()
    skills: list[str] = []
    seen: set[str] = set()
    for match in _SKILL_PATTERN.finditer(normalized):
        skill = " ".join(match.group(0).split())
        skill = _SKILL_ALIASES.get(skill, skill)
        if skill in seen:
            continue
        seen.add(skill)
        skills.append(skill)
    return skills


def _requirements(
    title: str,
    criteria: Mapping[str, str] | None,
    description: str | None,
) -> list[str]:
    """Return the requirements a posting asks for, in order, no repeats.

    The requirements are the technologies and the concrete skills of the
    title, of the criteria and of the description. The description only
    counts when the provider already carried it in the listing: the
    detail of a posting is the scarce resource of a provider, and it is
    never fetched for the whole list.
    """
    requirements = list(_skills(title or ""))
    for value in (criteria or {}).values():
        for skill in _skills(value or ""):
            if skill not in requirements:
                requirements.append(skill)
    for skill in _skills(description or ""):
        if skill not in requirements:
            requirements.append(skill)
    return requirements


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


def _composite(values: Mapping[str, float | None]) -> tuple[int, tuple[PrescoreComponent, ...]]:
    """Return the score and the components of the weighted composite.

    The weight of a component that could not be scored is redistributed
    over the ones that could: a missing component is not a zero. The
    requirements are the exception: when the posting named none we
    could read, their weight stays in the denominator, so the estimate
    says what it could check and never claims a perfect match it was
    never checked for.
    """
    scored = {name: value for name, value in values.items() if value is not None}
    if not scored:
        components = tuple(
            PrescoreComponent(name=name, weight=0.0, value=None)
            for name, _weight in COMPONENT_WEIGHTS
        )
        return 0, components

    denominator = sum(weight for name, weight in COMPONENT_WEIGHTS if name in scored)
    unanswered = "requirements_match" if "requirements_match" not in scored else None
    if unanswered is not None:
        denominator += WEIGHT_REQUIREMENTS_MATCH

    components = tuple(
        PrescoreComponent(
            name=name,
            weight=(
                (weight / denominator)
                if (name in scored or name == unanswered)
                else 0.0
            ),
            value=values[name],
        )
        for name, weight in COMPONENT_WEIGHTS
    )
    weighted = sum(
        weight * values[name] for name, weight in COMPONENT_WEIGHTS if name in scored
    )
    return round(100 * weighted / denominator), components


def prescore_title(
    title: str,
    cv_text: str,
    *,
    criteria: Mapping[str, str] | None = None,
    description: str | None = None,
) -> Prescore:
    """Score how well a posting fits a CV (0-100).

    ``criteria`` are the structured facts the board published for the
    posting (the seniority, the language it asks for, ...). They feed
    the criteria component; without them that component is ``None`` and
    its weight is redistributed over the others.

    ``description`` is the description the provider already carried in
    the listing. It is read only when it is there: the detail of a
    posting is the scarce resource of a provider and it is never
    fetched for the whole list.
    """
    requirements = _requirements(title, criteria, description)
    cv_tokens = set(_tokens(cv_text or ""))
    cv_skills = set(_skills(cv_text or ""))

    matched = tuple(requirement for requirement in requirements if requirement in cv_skills)
    missing = tuple(requirement for requirement in requirements if requirement not in cv_skills)

    values: dict[str, float | None] = {}

    # requirements_match: the asks of the posting the CV covers. A
    # posting that names no requirement leaves the component unscored:
    # there is nothing to cover, and nothing that says it is a fit.
    values["requirements_match"] = (
        len(matched) / len(requirements) if requirements else None
    )

    # title_match: the role and the seniority of the posting the CV shows.
    markers = _role_markers(title or "")
    cv_markers = _role_markers(cv_text or "")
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

    score, components = _composite(values)
    return Prescore(
        score=score,
        matched_keywords=matched,
        missing_keywords=missing,
        components=components,
    )


__all__ = [
    "COMPONENT_WEIGHTS",
    "WEIGHT_CRITERIA_MATCH",
    "WEIGHT_REQUIREMENTS_MATCH",
    "WEIGHT_TITLE_MATCH",
    "Prescore",
    "PrescoreComponent",
    "prescore_title",
]
