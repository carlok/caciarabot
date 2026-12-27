from __future__ import annotations

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def test_bot_is_started_again_after_a_host_reboot():
    # Rootless Podman has no daemon: podman-restart.service starts containers
    # at boot, and it only picks up the "always" policy.
    compose = (_ROOT / "compose.yaml").read_text(encoding="utf-8")

    assert "\n    restart: always\n" in compose
