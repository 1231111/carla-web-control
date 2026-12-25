"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


class UserCreate(_StrictModel):
    name: Optional[str] = None
    role: Optional[str] = None


class UserUpdate(_StrictModel):
    name: Optional[str] = None
    role: Optional[str] = None


