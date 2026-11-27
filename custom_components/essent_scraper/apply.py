"""Turn extracted values + mapping into concrete write targets.

Pure logic (no Home Assistant imports) so it can be tested offline.
"""

from __future__ import annotations

from typing import Any

from . import formula


def resolve_targets(
    values: dict[str, dict[str, Any]],
    mapping: dict[str, str],
    derived: dict[str, dict[str, Any]],
    constants: dict[str, float] | None = None,
) -> tuple[
    list[tuple[str, str, float]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    """Return (targets, skipped, errors) without touching Home Assistant."""
    targets: list[tuple[str, str, float]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for key, entity in mapping.items():
        item = values.get(key)
        if not item or item.get("value") is None:
            skipped.append({"key": key, "entity": entity, "reason": "not in scrape"})
            continue
        targets.append((key, entity, float(item["value"])))

    if derived:
        space = formula.namespace(values, constants or {})
        for key, spec in derived.items():
            entity = str(spec["entity"])
            try:
                value = formula.evaluate(str(spec["formula"]), space)
            except formula.FormulaError as err:
                if spec.get("optional"):
                    continue
                errors.append({"key": key, "entity": entity, "error": str(err)})
                continue
            targets.append((key, entity, float(value)))

    unique: list[tuple[str, str, float]] = []
    seen: set[str] = set()
    for key, entity, value in targets:
        if entity in seen:
            skipped.append(
                {"key": key, "entity": entity, "reason": "already written"}
            )
            continue
        seen.add(entity)
        unique.append((key, entity, value))

    return unique, skipped, errors
