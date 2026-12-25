"""Legacy test import; canonical tests live in resource_library."""
from pathlib import Path as _Path
import sys as _sys
_ROOT = _Path(__file__).resolve().parent
if str(_ROOT) not in _sys.path:
    _sys.path.insert(0, str(_ROOT))
from importlib import import_module as _import_module
_canonical = _import_module("modules.platform.modules.resource_library.tests.test_actor_asset_integration")
globals().update({key: value for key, value in vars(_canonical).items()
                  if key not in {"__name__", "__file__", "__package__", "__loader__", "__spec__", "__cached__", "__builtins__"}})
__test__ = False

def load_tests(loader, tests, pattern):
    return loader.loadTestsFromModule(_canonical)

if __name__ == "__main__":
    import unittest
    unittest.main()
