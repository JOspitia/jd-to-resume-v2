"""
backend.domain.audit_prompts
==============================

Builds the ATS-audit system prompt body, domain-aware per game.

Pure domain module — no infrastructure imports. The audit prompt body
lives here so the per-game vocabulary (taxonomy + seed keywords) is
testable in isolation, without importing main.py (which transitively
pulls in fastapi, fitz, google.generativeai, etc).

Public API:
    build_audit_prompt(resume_text: str, jd_text: str, game, match_context=None) -> str
    parse_match_context(raw: str | None) -> dict | None
    normalize_match_alignment(audit: dict, match_context: dict) -> dict
"""

from __future__ import annotations

import json
from typing import Any, Optional


# Per-game audit-prompt seeds.
# Each game picks a few realistic matched_keywords / missing_keywords so the
# LLM has concrete anchors in ITS domain and stops recommending tech-only
# tools (e.g. 'add Docker') on HR or Psychology CVs.
_AUDIT_SEEDS: dict[str, tuple[list[str], list[str]]] = {
    "tech": (
        ["Python", "FastAPI", "React", "SQL"],
        ["Docker", "Pytest", "CI/CD"],
    ),
    "hr_recruiting": (
        ["Workday", "LinkedIn Recruiter", "Entrevista por Competencias"],
        ["Greenhouse", "Boolean Search", "Sourcing Pipeline"],
    ),
    "psychology": (
        ["16PF", "Entrevista por Competencias", "consentimiento informado"],
        ["BDI-II", "psicoeducación", "TCC"],
    ),
    "general": (
        ["Atención al cliente", "Cierre de ventas", "Manejo de caja"],
        ["Merchandising", "Punto de venta (POS)", "Fidelización de clientes"],
    ),
}


def parse_match_context(raw: Optional[str]) -> Optional[dict]:
    """Parse the optional ``match_context`` field of an audit request.

    The frontend sends the deep match of the vacancy (score, gaps,
    strengths) as a JSON string. Anything that is not a usable object is
    ignored: a broken context must never break the audit — the audit
    simply behaves as if no context had been sent.

    Returns ``None`` when there is nothing usable, otherwise a dict with
    exactly three keys: ``score`` (0-100), ``gaps`` and ``strengths``
    (lists of non-empty strings).
    """
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    def _strings(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [
            item.strip()
            for item in value
            if isinstance(item, str) and item.strip()
        ]

    try:
        score = int(round(float(data.get("score"))))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        score = 0
    score = max(0, min(100, score))

    gaps = _strings(data.get("gaps"))
    strengths = _strings(data.get("strengths"))
    if not gaps and not strengths and not score:
        # Nothing to cross: behave as if no context had been sent.
        return None
    return {"score": score, "gaps": gaps, "strengths": strengths}


def build_match_context_block(match_context: dict) -> str:
    """The prompt block that asks the auditor to cross the match gaps.

    It is appended to the audit prompt only when a match context was
    sent. The block names every gap of the deep match and asks the
    auditor, gap by gap, whether the CV it is auditing (the GENERATED
    one) addresses it.
    """
    score = match_context.get("score", 0)
    gaps = match_context.get("gaps") or []
    strengths = match_context.get("strengths") or []
    gap_lines = "\n".join(f"  - {gap}" for gap in gaps) or "  (the match found no gaps)"
    strength_lines = (
        "\n".join(f"  - {item}" for item in strengths) or "  (none)"
    )
    return f"""

MATCH CONTEXT — THE AI MATCH OF THE ORIGINAL CV AGAINST THIS VACANCY:
Match score (0-100): {score}
Strengths the original CV already showed:
{strength_lines}
Gaps the original CV did NOT cover (requirements of the vacancy):
{gap_lines}

ADDITIONAL TASK — CROSS THE GAPS ONE BY ONE:
The CV you are auditing is the GENERATED one (the original CV was already
adapted to this vacancy). For every gap listed above, decide whether the
generated CV now addresses it, and say so in the JSON response.

Add ONE extra key to the JSON object (do not change, rename or remove any
of the existing keys):
  "match_alignment": {{
    "match_score": {score},
    "gaps_closed": ["the gaps the generated CV now addresses"],
    "gaps_open": ["the gaps the generated CV still misses"]
  }}
- "match_score" is the match score above (an integer).
- "gaps_closed" and "gaps_open" use the wording of the gaps listed above,
  so the user can compare them side by side.
- The ATS score and the match score measure DIFFERENT things: the ATS
  score is the keyword/format score of the CV you are auditing, and the
  match score is the AI judgement of the ORIGINAL CV. Never recompute one
  from the other.
"""


def normalize_match_alignment(audit: dict, match_context: dict) -> dict:
    """Guarantee the ``match_alignment`` object in an audit answer.

    Additive: every key the model returned is kept. When the model did
    not answer the alignment (or answered it partially), the missing
    parts get the honest default — nothing is confirmed as closed unless
    the model said so.
    """
    alignment = audit.get("match_alignment")
    if not isinstance(alignment, dict):
        alignment = {}

    try:
        match_score = int(round(float(alignment.get("match_score"))))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        match_score = int(match_context.get("score", 0) or 0)
    match_score = max(0, min(100, match_score))

    def _strings(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [
            str(item).strip()
            for item in value
            if isinstance(item, str) and item.strip()
        ]

    gaps_closed = _strings(alignment.get("gaps_closed"))
    context_gaps = [
        str(gap).strip() for gap in (match_context.get("gaps") or []) if str(gap).strip()
    ]
    raw_open = alignment.get("gaps_open")
    if isinstance(raw_open, list):
        gaps_open = _strings(raw_open)
    else:
        # The model did not say which gaps are still open: the ones it
        # did not confirm as closed are, by definition, still open.
        gaps_open = [gap for gap in context_gaps if gap not in gaps_closed]

    audit["match_alignment"] = {
        "match_score": match_score,
        "gaps_closed": gaps_closed,
        "gaps_open": gaps_open,
    }
    return audit


def build_audit_prompt(
    resume_text: str,
    jd_text: str,
    game,
    match_context: Optional[dict] = None,
) -> str:
    """
    Compose the ATS-audit system prompt for a specific game.

    `game` is a `DomainGame` instance (see backend.domain_games). The prompt
    embeds the game's `label_es` and ES skill taxonomy so the LLM only
    emits matched_keywords, missing_keywords, and actionable_tips that
    belong to the selected domain.

    The JSON example in the prompt also injects per-game seed keywords so
    the response shape stays consistent while the vocabulary rotates.

    When `match_context` is given (the deep match of the vacancy the CV
    was generated for), the prompt also asks the auditor to cross the gaps
    of that match against the CV it is auditing, and the answer gains an
    additive `match_alignment` object. WITHOUT a context the prompt is
    byte-for-byte the one it always was.
    """
    audit_taxonomy_es = ", ".join(game.skill_taxonomy_es)
    seed_matched, seed_missing = _AUDIT_SEEDS.get(game.name, _AUDIT_SEEDS["tech"])

    prompt = f"""
You are an expert Applicant Tracking System (ATS) auditor and recruitment AI analyst (like CompuTrabajo, Workday, and Greenhouse ATS screeners).
You are auditing a CV in the {game.label_es} domain. The expected skill taxonomy for this CV is: {audit_taxonomy_es}.
Your task is to analyze the candidate's Base Resume against the target Job Description (JD) or General Professional Standards if no JD is provided.

Perform 3 comprehensive evaluations:
1. ATS MATCH SCORE (%): Calculate direct keyword and skill alignment between the Resume and Job Description/Professional Standards, scoring against the {game.label_es} taxonomy listed above.
2. AI WRITING DETECTION SCORE (%): Analyze the writing style of the resume. Identify if it sounds natural/human or overly robotic/AI-generated (detect AI buzzwords like 'spearheaded revolutionary synergy', 'delved into', 'testament to', etc.). Provide a risk score (0-20% = Low AI Risk/Natural, 21-50% = Medium, 51-100% = High AI Risk) and advice to humanize the tone.
3. ATS FORMATTING & KEYWORD CHECK: Extract matched keywords, missing keywords, and actionable tips for ranking higher on platforms like CompuTrabajo. Match and missing keyword suggestions MUST belong to the {game.label_es} taxonomy — do not suggest tools/instruments unrelated to this domain (e.g. do NOT recommend 'add Docker' on a psychology or HR CV).

STRICT INSTRUCTION: Detect the language of the Job Description/Resume (e.g. Spanish). Generate ALL feedback, tips, and verdicts strictly in that language.

Respond ONLY with a JSON object in this exact structure:
{{
  "ats_score": 85,
  "match_level": "Alto",
  "matched_keywords": {seed_matched!r},
  "missing_keywords": {seed_missing!r},
  "ai_detection_score": 15,
  "ai_tone_verdict": "Bajo Riesgo de IA - Redacción Humana y Natural",
  "ai_humanize_tips": ["El lenguaje es directo, conciso y fácil de leer por reclutadores."],
  "ats_formatting_score": 95,
  "actionable_tips": [
    "Refuerza la presencia de keywords del dominio {game.label_es} en tus viñetas más relevantes.",
    "Destaca métricas cuantificables (números, %, tiempo, ahorro) en tus experiencias clave."
  ]
}}

Base Resume:
{resume_text}

Job Description / Requirements:
{jd_text}
"""

    if match_context:
        prompt += build_match_context_block(match_context)

    return prompt


__all__ = [
    "build_audit_prompt",
    "build_match_context_block",
    "normalize_match_alignment",
    "parse_match_context",
]
