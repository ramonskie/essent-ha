"""Offline checks for the pure modules (no Home Assistant required).

Run from the repository root:

    python3 tests/test_offline.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
INTEGRATION = HERE.parent / "custom_components" / "essent_scraper"

# A synthetic package so the modules' relative imports work without Home
# Assistant being installed.
pkg = types.ModuleType("essent_pkg")
pkg.__path__ = [str(INTEGRATION)]
sys.modules["essent_pkg"] = pkg

failures = 0


def load(name: str):
    spec = importlib.util.spec_from_file_location(
        f"essent_pkg.{name}", INTEGRATION / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def check(name: str, got, want) -> None:
    global failures
    if got == want:
        print(f"PASS {name}")
    else:
        failures += 1
        print(f"FAIL {name}: got {got!r}, want {want!r}")


def main() -> int:
    extract = load("extract")
    formula = load("formula")
    mapping = load("mapping")
    schedule = load("schedule")
    builtin = load("builtin")
    cookies = load("cookies")
    apply = load("apply")

    payload = json.loads((HERE / "fixtures" / "tariffs.json").read_text())

    extracted = extract.extract(
        [],
        [{"url": "https://mijn.essent.nl/api/contracting/changecontract/tariffs/v1",
          "json": payload}],
        assume_btw="excl",
    )
    values = extracted["values"]
    check("22 parsed keys", len(values), 22)
    check("stroom normaal", values["stroom_normaal_excl"]["value"], 0.28)
    check("gas", values["gas_excl"]["value"], 1.35)
    check("vermindering", values["vermindering_eb_jaar_excl"]["value"], -511.0)

    space = formula.namespace(values, {})
    resolved = {
        spec["entity"]: formula.evaluate(spec["formula"], space)
        for spec in builtin.BUILTIN_DERIVED.values()
    }
    check("11 built-in targets", len(resolved), 11)
    check(
        "piek all-in",
        resolved["input_number.ha_energy_all_in_dubbeltarief_piek_stroom"],
        0.3388,
    )
    check(
        "gas all-in",
        resolved["input_number.ha_energy_all_in_enkeltarief_gas"],
        1.6335,
    )
    check(
        "feed-in positive",
        resolved["input_number.ha_energy_teruglevering_all_in_enkeltarief_stroom"],
        0.16,
    )
    check(
        "tax credit",
        resolved["input_number.energy_vermindering_energiebelasting_stroom"],
        -618.31,
    )

    targets, skipped, errors = apply.resolve_targets(
        values, {}, builtin.BUILTIN_DERIVED, {}
    )
    check("11 resolved targets", len(targets), 11)
    check("no skipped targets", skipped, [])
    check("no mapping errors", errors, [])
    by_entity = {entity: value for _, entity, value in targets}
    check(
        "resolved piek",
        by_entity["input_number.ha_energy_all_in_dubbeltarief_piek_stroom"],
        0.3388,
    )

    def pairs(raw):
        return [(c.name, c.value) for c in cookies.parse_cookies(raw)]

    check("cookie header", pairs("a=1; b=2"), [("a", "1"), ("b", "2")])
    check(
        "cookie json map",
        pairs('{"a": "1", "b": "2"}'),
        [("a", "1"), ("b", "2")],
    )
    check(
        "cookie storage state",
        pairs('[{"name": "a", "value": "1"}]'),
        [("a", "1")],
    )
    check("cookie empty", pairs("  "), [])

    stored = cookies.parse_cookies(
        '[{"name": "auth0", "value": "s", "domain": "auth.essent.nl"},'
        ' {"name": "access_token-0", "value": "t", "domain": ".mijn.essent.nl"},'
        ' {"name": "rl_user_id", "value": "x", "domain": ".essent.nl"}]'
    )
    check(
        "storage state domains",
        [(c.name, c.domain) for c in stored],
        [("auth0", "auth.essent.nl"), ("access_token-0", "mijn.essent.nl")],
    )
    check(
        "auth cookie routed by name",
        cookies.hosts_for(cookies.Cookie("auth0", "s")),
        ("auth.essent.nl",),
    )
    check(
        "token cookie routed by name",
        cookies.hosts_for(cookies.Cookie("access_token-0", "t")),
        ("mijn.essent.nl",),
    )
    check(
        "auth session detected",
        cookies.has_session_cookie(cookies.parse_cookies("auth0=x; did=y")),
        True,
    )
    check(
        "token-only paste rejected",
        cookies.has_renewable_cookie(cookies.parse_cookies("access_token-0=x")),
        False,
    )
    check(
        "refresh token is renewable",
        cookies.has_renewable_cookie(
            cookies.parse_cookies("refresh_token-0=x; refresh_token-length=1")
        ),
        True,
    )
    check(
        "refresh token length marker alone is not enough",
        cookies.has_renewable_cookie(
            cookies.parse_cookies("refresh_token-length=1")
        ),
        False,
    )
    check(
        "auth paste is renewable",
        cookies.has_renewable_cookie(cookies.parse_cookies("auth0=x")),
        True,
    )
    check(
        "cookie seed is stable",
        cookies.cookie_seed("a=1") == cookies.cookie_seed(" a=1 "),
        True,
    )
    check(
        "cookie seed changes",
        cookies.cookie_seed("a=1") != cookies.cookie_seed("a=2"),
        True,
    )

    friday = datetime(2026, 11, 27, 12, 0)
    check(
        "daily before run_at",
        schedule.next_run_at("daily", "06:00", datetime(2026, 11, 27, 5, 0)),
        datetime(2026, 11, 27, 6, 0),
    )
    check(
        "daily after run_at",
        schedule.next_run_at("daily", "06:00", friday),
        datetime(2026, 11, 28, 6, 0),
    )
    check(
        "weekly Monday",
        schedule.next_run_at("weekly", "06:00", friday),
        datetime(2026, 11, 30, 6, 0),
    )
    check(
        "monthly 1st",
        schedule.next_run_at("monthly", "06:00", friday),
        datetime(2026, 12, 1, 6, 0),
    )
    check(
        "quarterly",
        schedule.next_run_at("quarterly", "06:00", friday),
        datetime(2027, 1, 1, 6, 0),
    )
    check(
        "yearly",
        schedule.next_run_at("yearly", "06:00", friday),
        datetime(2027, 1, 1, 6, 0),
    )
    check("off", schedule.next_run_at("off", "06:00", friday), None)
    check(
        "invalid interval -> daily",
        schedule.next_run_at("hourly", "06:00", friday),
        datetime(2026, 11, 28, 6, 0),
    )
    check(
        "invalid time -> 06:00",
        schedule.next_run_at("daily", "25:99", friday),
        datetime(2026, 11, 28, 6, 0),
    )

    check("mapping module has loader", callable(mapping.load_derived), True)

    print()
    if failures:
        print(f"{failures} check(s) failed")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
