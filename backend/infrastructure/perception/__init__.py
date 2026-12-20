"""Legacy tools resolve inference in I1 and frame capture in S1."""
from pathlib import Path

_services = Path(__file__).resolve().parents[3] / "services"
__path__.extend(str(_services / project) for project in (
    "simulation-service/infrastructure/perception", "algorithm-service/domain/perception",
))
