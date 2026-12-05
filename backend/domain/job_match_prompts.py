"""
backend.domain.job_match_prompts
================================

Builds the prompt for the deep vacancy-to-CV match.

Pure domain module: no infrastructure imports, so the prompt is testable
without booting the app.
"""

from __future__ import annotations

from domain.job_match import ENGLISH_LEVELS, ENGLISH_LEVEL_UNKNOWN
from domain.job_posting import JobPosting

_MAX_CV_CHARACTERS = 12000
_MAX_DESCRIPTION_CHARACTERS = 12000

_INSTRUCTIONS = f"""
Eres un reclutador técnico. Compara el CV del candidato con la vacante y
responde ÚNICAMENTE con un objeto JSON válido, sin prosa y sin bloques de
código, con exactamente estas claves:

  "score": entero de 0 a 100 que indica qué tan bien encaja el CV con la vacante.
  "summary": una o dos frases explicando el encaje.
  "strengths": lista de strings con lo que el CV ya cubre de la vacante.
  "gaps": lista de strings con lo que el CV no cubre.
  "english_level_required": uno de {list(ENGLISH_LEVELS)} o "{ENGLISH_LEVEL_UNKNOWN}".
      Es el nivel de inglés que exige la vacante, no el del candidato.
  "recommendation": una frase con la acción recomendada para el candidato.

No inventes experiencia que el CV no menciona. Si la vacante no dice nada
sobre inglés, usa "{ENGLISH_LEVEL_UNKNOWN}".
""".strip()


def build_match_prompt(cv_text: str, posting: JobPosting) -> str:
    """Return the full prompt for one posting against one CV."""
    criteria = "\n".join(f"- {key}: {value}" for key, value in posting.criteria.items())
    return f"""{_INSTRUCTIONS}

=== CV DEL CANDIDATO ===
{(cv_text or "")[:_MAX_CV_CHARACTERS]}

=== VACANTE ===
Título: {posting.title}
Empresa: {posting.company}
Ubicación: {posting.location}
Antigüedad: {posting.age_text or "desconocida"}
Criterios:
{criteria or "- (sin criterios publicados)"}

Descripción:
{(posting.description or "(sin descripción)")[:_MAX_DESCRIPTION_CHARACTERS]}
"""


__all__ = ["build_match_prompt"]
