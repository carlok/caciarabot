from __future__ import annotations

from pathlib import Path

import pytest
from caciarabot.localization import load_locales

_ROOT = Path(__file__).resolve().parents[1]


def test_missing_default_locale_fails_at_load(tmp_path):
    with pytest.raises(FileNotFoundError, match="'it'"):
        load_locales(tmp_path, "it")


def test_runtime_image_runs_from_the_directory_that_holds_the_locales():
    containerfile = (_ROOT / "Containerfile").read_text(encoding="utf-8")
    runtime_stage = containerfile.split("AS runtime\n", 1)[1].split("\nFROM ", 1)[0]

    assert "\nWORKDIR /app\n" in runtime_stage
    assert " /app/locales\n" in runtime_stage
