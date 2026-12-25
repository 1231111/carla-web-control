"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


class ProjectCreate(_StrictModel):
    code: Optional[str] = None
    name: Optional[str] = None
    description: Optional[str] = None


class ProjectUpdate(_StrictModel):
    name: Optional[str] = None
    description: Optional[str] = None


