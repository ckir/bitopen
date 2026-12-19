"""Re-export synthetic provider fixtures for tests/backtest."""

import importlib.util
from pathlib import Path

_conftest_path = (
    Path(__file__).resolve().parents[2]
    / "services"
    / "backtest-engine"
    / "tests"
    / "conftest.py"
)
_spec = importlib.util.spec_from_file_location("backtest_engine_test_conftest", _conftest_path)
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

_mock_synthetic_providers = _mod._mock_synthetic_providers
