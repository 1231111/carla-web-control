"""Legacy test and tool imports resolve to the one simulation implementation."""
from pathlib import Path

__path__.append(str(Path(__file__).resolve().parents[1] / "services/simulation-service"))
