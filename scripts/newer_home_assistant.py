"""Pytest plugin: run the test package on a Home Assistant newer than its own.

pytest-homeassistant-custom-component pins one Home Assistant and can lag
months behind. The jobs "current" and "beta" in validate.yml put a newer release
over it (scripts/install_home_assistant.sh) and load this module first
(``-p newer_home_assistant``, scripts/ on PYTHONPATH).
Remove what a newer test package no longer needs.
"""

# Home Assistant 2026.12 puts httpx2 in the place of httpx when it is imported,
# and refuses if a plugin (respx) imported httpx before: these come first.
from homeassistant.components import logger
from homeassistant.components.logger import helpers

# 2026.12 no longer exports this; the test package still imports it from here
if not hasattr(logger, "_clear_logger_overwrites"):
    logger._clear_logger_overwrites = helpers._clear_logger_overwrites
