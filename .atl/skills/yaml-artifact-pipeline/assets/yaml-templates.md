# YAML templates

Templates for the YAML artifact pipeline. Copy, rename, and adapt.

## 1. Serializer skeleton — `frontend/src/lib/yamlFormData.ts`

```ts
const LIST_KEY_INDENT = "  ";   // column 2
const LIST_ITEM_INDENT = "    "; // column 4

/** A key that opens a list entry: its first key sits at column 4. */
function fieldLine(key: string, value: string): string {
  return `${LIST_ITEM_INDENT}${key}: ${value}`;
}

/** A sibling key of the same entry: column 2. */
function siblingFieldLine(key: string, value: string): string {
  return `${LIST_KEY_INDENT}${key}: ${value}`;
}

/** An empty list is emitted inline: "key: []". Never "key:" then "[]". */
function emptyListLine(key: string): string {
  return `${LIST_KEY_INDENT}${key}: []`;
}

/** Folded prose: ">-" and never "|". Every line is indented, first one included. */
function yamlMultiline(key: string, value: string): string {
  const body = value.trim();
  if (!body) return `${LIST_KEY_INDENT}${key}: ''`;
  const lines = body.split(/\r?\n/).map((line) => `  ${line}`);
  return `${LIST_KEY_INDENT}${key}: >-\n${lines.join("\n")}`;
}

/** Quote a scalar when it matches YAML_UNSAFE, escaping with JSON quotes. */
function yamlString(value: string): string {
  if (!value) return "''";
  if (YAML_UNSAFE.test(value)) return JSON.stringify(value);
  return value;
}
```

The `>-` versus `|` line above is deliberately marked: `yamlMultiline` must emit `>-`. Copy the shipped implementation from `frontend/src/lib/yamlFormData.ts:343-350` rather than this reminder.

## 2. Broken fixture — `backend/tests/fixtures/`

Use a real broken document, not a synthetic one. The shape that exposed the bug:

```yaml
summary: >
 lines
  with two spaces of indent
skills:
  - name: "Docker"
    detail: >
      container work
    tags: []
achievements: []
```

The failure modes it must cover: `key:` with `[]` on the next line, a literal `|` instead of `>-`, a missing indent on the first line of a folded block, and an empty list written inline.

## 3. Drift test harness — `backend/tests/test_content_drift.py`

The shipped harness runs without pytest; keep it that way so it can be executed as a plain script.

```python
"""Content-drift cases: a repair must never change the candidate's facts."""
from __future__ import annotations

import re
import sys

NUMBERS = re.compile(r"\d+(?:[.,]\d+)*")
WORDS = re.compile(r"[^\W\d_]{3,}")


def _tokens(text: str) -> tuple[set[str], set[str]]:
    return set(NUMBERS.findall(text)), set(WORDS.findall(text.lower()))


def _cases() -> list[tuple[str, str, bool]]:
    """Return (name, original, repaired) triples; the repaired one must drift."""
    return [
        ("metric dropped", "years: 5", "years"),
        ("company renamed", "at Acme Corp", "at Globex"),
        ("date changed", "from 2021 to 2024", "from 2021 to 2025"),
    ]


def main() -> int:
    failures = 0
    for name, original, repaired in _cases():
        original_numbers, original_words = _tokens(original)
        repaired_numbers, repaired_words = _tokens(repaired)
        drifted = (
            original_numbers - repaired_numbers
            or original_words - repaired_words
        )
        if not drifted:
            failures += 1
            print(f"FAIL {name}: the guard missed this drift")
    print("drift guard ok" if not failures else f"{failures} failures")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
```

Run it with `backend/venv/Scripts/python.exe backend/tests/test_content_drift.py`.

## 4. Dual-parser round-trip check

A serializer change is only done when both parsers accept the output.

```powershell
# Frontend (strict)
cd frontend; node -e "const y=require('js-yaml');const fs=require('fs');const t=fs.readFileSync(process.argv[1],'utf8');console.log(JSON.stringify(y.load(t)))" ..\backend\tests\fixtures\<name>_jobs.yaml
# Backend (lenient)
cd ..; backend\venv\Scripts\python.exe -c "import sys,yaml;print(yaml.safe_load(open(sys.argv[1],encoding='utf-8').read()))" backend/tests/fixtures/<name>_jobs.yaml
```

If the two outputs differ, or the frontend rejects the file, the serializer is broken — fix it before touching the repair path.

## 5. Commands

```powershell
backend\venv\Scripts\python.exe -m pytest -q backend/tests
cd frontend; ./node_modules/.bin/tsc --noEmit --project tsconfig.json
```

There is no frontend test runner: `frontend/package.json` has no test script, so frontend changes are verified with `tsc` plus a scratch script against js-yaml.
