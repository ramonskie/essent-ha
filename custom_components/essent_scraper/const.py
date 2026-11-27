"""Constants for the Essent Tarieven integration."""

from __future__ import annotations

from .builtin import BUILTIN_DERIVED
from .schedule import DEFAULT_INTERVAL, DEFAULT_RUN_AT, INTERVALS

__all__ = [
    "BASE_URL",
    "BUILTIN_DERIVED",
    "CONF_COOKIE",
    "CONF_INTERVAL",
    "CONF_MAPPING",
    "CONF_RUN_AT",
    "CONF_WRITE",
    "DEFAULT_INTERVAL",
    "DEFAULT_MAPPING",
    "DEFAULT_RUN_AT",
    "DEFAULT_WRITE",
    "DOMAIN",
    "INTERVALS",
    "NAME",
    "REQUEST_TIMEOUT",
    "VERSION",
]

DOMAIN = "essent_scraper"
NAME = "Essent Tarieven"
VERSION = "0.2.0"

BASE_URL = "https://mijn.essent.nl"
REQUEST_TIMEOUT = 30

CONF_COOKIE = "cookie"
CONF_INTERVAL = "interval"
CONF_RUN_AT = "run_at"
CONF_MAPPING = "mapping_file"
CONF_WRITE = "write_helpers"

DEFAULT_MAPPING = "essent/mapping.yaml"
DEFAULT_WRITE = True
