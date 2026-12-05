# ATS output integrity templates

Copy, rename, and adapt.

## 1. Assert the URL survives the PDF text layer

The rendered PDF is what the ATS reads. Assert on the extracted text, not on the DOM.

```python
"""Assert that every profile URL appears whole in the rendered PDF."""
from __future__ import annotations

import fitz  # PyMuPDF


def extracted_text(pdf_path: str) -> str:
    """Return the text layer of the PDF, as the ATS would read it."""
    with fitz.open(pdf_path) as document:
        return "\n".join(page.get_text() for page in document)


def assert_urls_whole(pdf_path: str, urls: list[str]) -> None:
    text = extracted_text(pdf_path)
    for url in urls:
        assert url in text, f"the URL was fragmented in the text layer: {url!r}"
```

A fragmented URL fails this check because the extractor reads the two halves as separate tokens.

## 2. Print-media check at 554pt

The bug only appears in print media, which is what the PDF uses.

```typescript
// Print media, 554pt wide — the width the PDF pipeline uses.
await page.emulateMedia({ media: "print" });
await page.setViewportSize({ width: 554, height: 800 });

const links = await page.locator(".profile-links a").all();
for (const link of links) {
  const box = await link.boundingBox();
  const height = box?.height ?? 0;
  // A wrapped URL produces a link taller than one line.
  if (height > 24) {
    throw new Error(`the profile URL wrapped onto ${height}px: ${await link.innerText()}`);
  }
}
```

## 3. Send the domain game with the audit

```typescript
// frontend/src/hooks/useAudit.ts
if (domainGame) {
  formData.append("domain_game", domainGame);
}
```

Without this, `/api/analyze-ats` falls back to the tech game — the bug in `odd/tasks/bug-audit-domain-game-missing.md`.

## 4. Assert the taxonomy reached the prompt

```python
"""Assert that the audit prompt speaks the active domain."""
from domain.audit_prompts import build_audit_prompt
from domain_games import get_game

game = get_game("hr_recruiting")
prompt = build_audit_prompt(cv_text="...", game=game)

for area, skills in game.skill_taxonomy_es.items():
    assert area in prompt, f"the audit prompt is missing the taxonomy area {area!r}"
assert "Docker" not in prompt, "the prompt suggests a tool from another domain"
```

The last assertion is the one that reproduces the original bug: a tech-only suggestion on an HR CV.

## 5. Commands

```powershell
python -m pytest -q backend/tests/test_renderers.py backend/tests/test_domain_routing.py backend/tests/test_audit_prompts.py
python -m pytest -q
```
