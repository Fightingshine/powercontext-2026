import importlib.util
from pathlib import Path


def test_same_tests_fail_for_missing_target_behavior_then_pass_for_reference(tmp_path):
    path = Path(__file__).resolve().parent.parent / "scripts/verify_sample.py"
    spec = importlib.util.spec_from_file_location("verify_sample", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    report = module.verify(tmp_path / "sample-run")
    assert report["passed"]
    assert report["tests_unchanged"]
    assert report["before_target"]["errors"] == 0
    assert report["before_target"]["failures"] == 7
    assert report["after_target"]["cases"] == 16
    assert report["after_regression"]["cases"] == 14
    assert report["candidate_provenance"] == "handwritten_reference"
    assert report["minimax_used"] is False
