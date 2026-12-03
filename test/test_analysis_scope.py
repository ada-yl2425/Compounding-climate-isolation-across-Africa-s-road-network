import json
import pytest
from hpc.analysis_scope import load_scope, validate_countries


def test_scope_rejects_missing_deferred_duplicate_and_overlapping_countries(tmp_path):
    p = tmp_path / "scope.json"
    included = [f"C{i}" for i in range(44)]
    value = {
        "included_countries": included,
        "deferred_countries": [f"C{i}" for i in range(44, 49)],
        "expected_country_count": 44,
    }
    p.write_text(json.dumps(value))
    scope = load_scope(p)
    validate_countries(reversed(included), scope)
    for wrong in [included[:-1], included + ["C44"], included[:-1] + [included[0]]]:
        with pytest.raises(ValueError, match="exactly"):
            validate_countries(wrong, scope)
    value["deferred_countries"].append("C0")
    p.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="overlap"):
        load_scope(p)
