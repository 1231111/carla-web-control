"""Management contracts are owned by each declared business submodule."""
from pathlib import Path

CONTRACT_ROOT = Path(__file__).resolve().parents[1] / "modules"
CONTRACT_COMPONENTS = ('business_loop', 'evaluation', 'projects', 'requirements', 'resource_library', 'resources', 'scenarios', 'system', 'tasks')
