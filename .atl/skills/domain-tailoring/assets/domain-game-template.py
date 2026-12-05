# New domain game template

Copy to `backend/domain_games/<name>.py` and fill every field in **both** languages.

Before editing, open `backend/domain_games/_base.py:36-61` and `backend/domain_games/tech.py:171-198` and copy the exact constructor signature: the field names below are the contract's names, but the base decides whether they arrive as keyword arguments, class attributes, or both.

```python
"""<Name> domain game: <one line describing the profile this CV targets>."""
from __future__ import annotations

from domain_games._base import DomainGame

#: Display name and one-line description.
LABEL_ES = "<Nombre del perfil>"
LABEL_EN = "<Profile name>"
DESCRIPTION_ES = "<Una línea: a qué perfil de CV corresponde este dominio>"
DESCRIPTION_EN = "<One line: which CV profile this domain targets>"

#: Opening block of the system prompt for this domain.
SYSTEM_INTRO = """<Who the candidate is in this domain and how the assistant must write>"""

#: The numbered rules of this domain. Keep the same skeleton shape as tech.py
#: so the composition in generation_service.py:428-434 keeps working.
STRICT_RULES_BLOCK = """1. <Regla>
2. <Regla>
...
20. <Regla>"""

#: The narrative shapes this domain uses.
NARRATIVE_PATTERNS = {
    "A": "<Forma narrativa A>",
    "B": "<Forma narrativa B>",
    "C": "<Forma narrativa C>",
    "D": "<Forma narrativa D>",
}

#: The vocabulary of this domain. It must NOT be a copy of the tech taxonomy.
SKILL_TAXONOMY_ES = {
    "<area>": ["<habilidad>", "<habilidad>"],
    "<area>": ["<habilidad>"],
}
SKILL_TAXONOMY_EN = {
    "<area>": ["<skill>", "<skill>"],
    "<area>": ["<skill>"],
}

#: The section names of this domain. They must differ from the other games.
SECTION_LABELS_ES = {
    "summary": "<Etiqueta de sección>",
    "experience": "<Etiqueta de sección>",
    "skills": "<Etiqueta de sección>",
}
SECTION_LABELS_EN = {
    "summary": "<Section label>",
    "experience": "<Section label>",
    "skills": "<Section label>",
}

#: The headline shape of this domain.
HEADLINE_FORMAT_ES = "<forma del titular>"
HEADLINE_FORMAT_EN = "<headline shape>"


def build_game() -> DomainGame:
    """Return the registered instance of this game."""
    return DomainGame(
        name="<name>",
        label_es=LABEL_ES,
        label_en=LABEL_EN,
        description_es=DESCRIPTION_ES,
        description_en=DESCRIPTION_EN,
        system_intro=SYSTEM_INTRO,
        strict_rules_block=STRICT_RULES_BLOCK,
        narrative_patterns=NARRATIVE_PATTERNS,
        skill_taxonomy_es=SKILL_TAXONOMY_ES,
        skill_taxonomy_en=SKILL_TAXONOMY_EN,
        section_labels_es=SECTION_LABELS_ES,
        section_labels_en=SECTION_LABELS_EN,
        headline_format_es=HEADLINE_FORMAT_ES,
        headline_format_en=HEADLINE_FORMAT_EN,
    )
```

## Registration — `backend/domain_games/__init__.py`

```python
from domain_games.<name> import build_game as build_<name>_game

GAMES = {
    "tech": tech_game,
    "<name>": build_<name>_game(),
}
```

## Allow-lists

`backend/routes/generate_router.py:39` and `backend/routes/audit_router.py:53-58` both hold the accepted keys. Add `"<name>"` to each; an unknown key must answer 422.

## Tests — `backend/tests/test_domain_routing.py`

```python
def test_<name>_game_has_full_contract():
    game = get_game("<name>")
    assert game.label_es and game.label_en
    assert game.skill_taxonomy_es and game.skill_taxonomy_en
    assert game.section_labels_es and game.section_labels_en
    assert game.strict_rules_block and game.narrative_patterns


def test_<name>_taxonomy_differs_from_tech():
    assert get_game("<name>").skill_taxonomy_es != get_game("tech").skill_taxonomy_es


def test_<name>_audit_seed_exists():
    assert "<name>" in _AUDIT_SEEDS
```

Run `python -m pytest -q backend/tests/test_domain_routing.py`, then the whole suite. The tech anchor tests must stay green — if they fail, the change altered the tech prompt.
