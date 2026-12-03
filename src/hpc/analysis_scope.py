"""Explicit country cohort gates shared by batch jobs and local summaries."""

import json
from pathlib import Path


def load_scope(path):
    scope = json.loads(Path(path).read_text())
    included = scope["included_countries"]
    deferred = scope["deferred_countries"]
    if (
        not included
        or len(included) != len(set(included))
        or len(deferred) != len(set(deferred))
    ):
        raise ValueError(
            "Country scope must contain unique, nonempty included countries"
        )
    if set(included) & set(deferred):
        raise ValueError("Included and deferred country scopes overlap")
    if len(included) != scope["expected_country_count"]:
        raise ValueError("Scope country count does not match its country list")
    return scope


def validate_countries(countries, scope):
    countries = list(countries)
    if len(countries) != len(set(countries)) or set(countries) != set(
        scope["included_countries"]
    ):
        raise ValueError(
            "Country registry does not exactly match the explicit analysis scope"
        )
