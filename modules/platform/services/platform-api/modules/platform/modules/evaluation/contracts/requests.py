"""Version-preserving request contracts for this module."""
from __future__ import annotations
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field
from modules._shared.contracts import StrictModel as _StrictModel


class MetricCreate(_StrictModel):
    """P17: create a metric definition (version 1)."""

    id: Optional[str] = None
    category: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    description: Optional[str] = None
    dataSource: Optional[str] = None
    formula: Optional[str] = None
    unit: Optional[str] = None
    threshold: Optional[float] = None
    rule: Optional[str] = None
    validity: Optional[str] = None


class MetricUpdate(_StrictModel):
    """P17: update a metric definition — any change creates a new version."""

    category: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    description: Optional[str] = None
    dataSource: Optional[str] = None
    formula: Optional[str] = None
    unit: Optional[str] = None
    threshold: Optional[float] = None
    rule: Optional[str] = None
    validity: Optional[str] = None


class RuleCreate(_StrictModel):
    """P17: create an evaluation rule (version auto-assigned v<N+1>)."""

    metrics: Optional[list] = None
    required: Optional[list] = None
    note: Optional[str] = None


class EvaluateRequest(_StrictModel):
    """P17: manual (re-)evaluation of a terminal Run."""

    ruleVersion: Optional[str] = None
    required: Optional[list] = None
    evaluationConfig: Optional[dict] = None


