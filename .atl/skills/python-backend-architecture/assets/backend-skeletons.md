# Backend skeletons

Copy, rename, and adapt. Every shape below matches a file that exists in the tree.

## 1. Port — `backend/ports/<family>_port.py`

```python
"""Port for the <family> integration."""
from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class <Family>Port(Protocol):
    """What the application layer needs from <family>."""

    def execute(self, payload: str, *, timeout: float) -> str:
        """Return the result. Raise a domain error on failure."""
        ...
```

## 2. Adapter — `backend/adapters/<family>/<name>_adapter.py`

```python
"""<Name> implementation of the <family> port."""
from __future__ import annotations

from domain.<errors> import <DomainError>
from ports.<family>_port import <Family>Port


class <Name>Adapter(<Family>Port):
    """<Name> backend for <family>."""

    def __init__(self, *, api_key: str, timeout: float = 30.0) -> None:
        if not api_key:
            raise ValueError("<FAMILY>_API_KEY is not set")
        self._api_key = api_key
        self._timeout = timeout

    def execute(self, payload: str, *, timeout: float) -> str:
        try:
            ...
        except TimeoutError as exc:
            raise <DomainError>("the <family> request timed out") from exc
```

Rules that travel with the template: no cascade inside the adapter, no `HTTPException` here (that belongs to the router), and a domain error whose message names the cause.

## 3. Factory — `backend/adapters/<family>/factory.py`

```python
"""Builds the concrete <family> implementation from the environment."""
from __future__ import annotations

import os

from adapters.<family>.<name>_adapter import <Name>Adapter


def build_<family>(...) -> <Family>Port | None:
    """Return the configured implementation, or None when it is disabled."""
    if os.getenv("<FAMILY>_ENABLED", "1") == "0":
        return None
    key = os.getenv("<FAMILY>_API_KEY", "").strip()
    if not key:
        return None
    return <Name>Adapter(api_key=key)
```

Key-gated providers are **not built** without their key — that is why the `ValueError` in the adapter never fires in production.

## 4. Router — `backend/routes/<family>_router.py`

```python
"""HTTP routes for <family>."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from application.services.<family>_service import <Family>Service
from domain.<errors> import <DomainError>
from ports.<family>_port import <Family>Port
from schemas.<family>_models import <Family>Request


def build_<family>_router(service: <Family>Service) -> APIRouter:
    """Build the router with its dependencies injected."""
    router = APIRouter(prefix="/api/<family>", tags=["<family>"])

    @router.post("/search")
    async def search(payload: <Family>Request) -> dict:
        try:
            return await service.run(payload)
        except <DomainError> as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    return router
```

Register it in the composition root: `backend/main.py` → `app.include_router(build_<family>_router(...))` (`main.py:150-151,180-181`).

## 5. Test — `backend/tests/test_<family>.py`

```python
"""Tests for the <family> service."""
from __future__ import annotations

import pytest

from application.services.<family>_service import <Family>Service
from domain.<errors> import <DomainError>


class FakePort:
    """Fake <family> port that answers with one value and records the calls."""

    def __init__(self, result: str | None = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[str] = []

    def execute(self, payload: str, *, timeout: float) -> str:
        self.calls.append(payload)
        if self.error is not None:
            raise self.error
        return self.result or ""


def test_service_uses_the_injected_port():
    port = FakePort(result="ok")
    service = <Family>Service(port)
    assert service.run("payload") == "ok"
    assert port.calls == ["payload"]


def test_service_translates_the_domain_error():
    service = <Family>Service(FakePort(error=<DomainError>("upstream said no")))
    with pytest.raises(<DomainError>):
        service.run("payload")
```

## 6. Commands

```powershell
python -m pytest -q backend/tests/test_<family>.py
python -m pytest -q
grep -rn "from adapters" backend/application backend/routes
```
