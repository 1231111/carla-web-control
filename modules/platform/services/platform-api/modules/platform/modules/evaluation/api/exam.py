"""Public evaluation port; archive validation remains the caller's responsibility."""
from ..domain.exam_evaluation import evaluate_exam, metric_catalog, validate_exam_criteria
from ..domain.exam_comparison import compare_exam_archives

__all__ = ["evaluate_exam", "metric_catalog", "validate_exam_criteria", "compare_exam_archives"]
