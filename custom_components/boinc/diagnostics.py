"""Diagnostics support for the BOINC integration."""

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import BoincConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: BoincConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    Only the fields the device, the switches, the mode, suspend and network
    sensors and the update entity read are included, so there is nothing to
    redact: no address, password, name or identifier of the computer.
    """
    coordinator = entry.runtime_data
    host_info = coordinator.host_info
    cc_status = coordinator.data.cc_status
    newer_version = coordinator.newer_version.data
    return {
        "version": dict(coordinator.version),
        "host_info": {
            "p_model": host_info.get("p_model"),
            "coprocs": {
                kind: {"count": gpu.get("count"), "name": gpu.get("name")}
                for kind, gpu in (host_info.get("coprocs") or {}).items()
            },
        },
        "cc_status": {
            "task_mode": cc_status["task_mode"],
            "gpu_mode": cc_status["gpu_mode"],
            "network_mode": cc_status["network_mode"],
            "task_suspend_reason": cc_status["task_suspend_reason"],
            "gpu_suspend_reason": cc_status["gpu_suspend_reason"],
            "network_suspend_reason": cc_status["network_suspend_reason"],
            "network_status": cc_status["network_status"],
        },
        "newer_version": None if newer_version is None else dict(newer_version),
    }
