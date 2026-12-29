"""Placeholder parent-auth dependency.

STUB until Step 2: every request is treated as the parent. Step 2 replaces this module's use with
the real token check (``api/auth_dep.py``); routes already depend on :func:`require_parent`, so the
swap is one import per router.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ParentSubject:
    scope: str = "parent"


def require_parent() -> ParentSubject:
    return ParentSubject()
