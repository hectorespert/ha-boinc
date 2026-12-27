# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Home Assistant custom integration (`custom_components/boinc`, domain `boinc`) that polls a BOINC client over its GUI RPC protocol using the `aioboinc` library. It is distributed through HACS as a ZIP release, and the minimum Home Assistant version is 2026.10.

## Commands

```bash
python3.14 -m venv .venv
.venv/bin/pip install --group typing --group lint   # PEP 735 dependency groups in pyproject.toml; typing includes test

.venv/bin/pytest -W error                            # CI runs with -W error, so warnings fail
.venv/bin/pytest tests/test_sensor.py::test_sensors  # single test
.venv/bin/pytest -k invalid_auth                     # parametrized cases have ids
.venv/bin/pytest --snapshot-update                   # regenerate tests/snapshots/*.ambr (syrupy)

.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy                                       # strict, on custom_components only
```

mypy runs in strict mode, configured in `pyproject.toml`. aioboinc 0.12.3 and later annotate every function, so no call to it is excluded. Mark a method `@override` only when the base class defines it: `ConfigFlow` defines `async_step_user` and `async_step_hassio`, but not `async_step_reauth` or `async_step_reconfigure`.

CI also runs `hassfest` and the HACS validator (`.github/workflows/validate.yaml`). You can't run these locally. They check `manifest.json`, `hacs.json`, `translations/en.json` and `icons.json` against Home Assistant's rules.

## Architecture

- **`__init__.py`** builds one long-lived `aioboinc.RPCClient` per config entry, registers `client.close` with `entry.async_on_unload`, and stores the `BoincCoordinator` in `entry.runtime_data` (typed as `BoincConfigEntry = ConfigEntry[BoincCoordinator]`).
- **`coordinator.py`**:
  - `_async_setup` connects, authorizes and fetches `host_info` and the client `version` (`exchange_versions`). `host_info["domain_name"]` names the device. `has_gpu(host_info)` is in `coordinator.py`, so the coordinator can use it without importing `entity.py`, and the `sw_version` and `hw_version` properties format the device's versions for both the entities and the coordinator.
  - `_async_update_data` polls `get_cc_status` and `get_results` every 60 s into a `BoincData` dataclass. Its `suspend_reason` and `gpu_suspend_reason` properties say why computing or the GPU is suspended. The client only updates `gpu_suspend_reason` while computing isn't suspended, so `gpu_suspend_reason` returns the computing reason first, as the BOINC Manager does. The client already reports `CPU_THROTTLE` as not suspended. `_async_reconnect` reconnects and re-authorizes when `client.connected` is false, so a BOINC client restart recovers without reloading the entry. A new connection may reach a BOINC client that restarted, upgraded or with a GPU it found, so it reads `host_info` and `version` again. When `has_gpu` changes, it schedules a reload of the entry, so the GPU entities are created or left out. Otherwise it updates `sw_version` and `hw_version` in the device registry. The entities of a lost GPU become unavailable and keep their registry entries. An update and a mode change can both find the connection down at once. aioboinc 0.12.2 and later open only one connection then, and each of them authorizes it, so the coordinator needs no lock of its own.
  - `async_set_mode` reconnects if needed, calls the client's mode setter it is given (`set_run_mode`, `set_gpu_mode` or `set_network_mode`) and requests a refresh. Errors become `HomeAssistantError`, since it runs from an entity action, not an update. A `BOINCAuthError` also calls `config_entry.async_start_reauth`, so the reauth flow starts at once rather than at the next update. Home Assistant starts only one reauth flow per entry, so the next update finding the password rejected too adds none.
  - `BoincNewerVersionCoordinator`, `coordinator.newer_version`, calls `get_newer_version` once a day for the update entity. The BOINC client then asks the BOINC website and answers only once it has (`handle_get_newer_version()` in `client/gui_rpc_server_ops.cpp`), so the check opens its own `RPCClient` with `NEWER_VERSION_TIMEOUT`, authorizes it and closes it, and the 60 s polls go on meanwhile. The client asks the website even with its network suspended, so the check is skipped while `cc_status["network_suspend_reason"]` is not `NOT_SUSPENDED`, keeping the last data. Its data is `None` until the first check, which `update.py` starts as a background task, so the setup doesn't wait for it. Its errors are `UpdateFailed` only: the main coordinator starts reauth.
  - `BOINCAuthError` becomes `ConfigEntryAuthFailed`, and any other `BOINCError` becomes `UpdateFailed`. Both carry a `translation_key` that must exist under `exceptions` in the translation files. `ConfigEntryAuthFailed` makes Home Assistant start the reauth flow, and the coordinator stops polling until the entry is reloaded.
- **`entity.py`**: `BoincEntity` is the base class. Each entity's unique ID is `f"{entry.unique_id}_{key}"`, and the device identifier is the entry's unique ID. The device is the BOINC client, not the computer: manufacturer `BOINC`, model `BOINC client`, `sw_version` the client version and `hw_version` the CPU (`host_info["p_model"]`). `p_vendor` is the CPU's maker, so it isn't the manufacturer.
- **`config_flow.py`**: the schemas use `probatio`, Home Assistant's schema library, not `voluptuous`. Both steps check the connection with `_async_get_host_info`.
  - The user step asks for the host, port and password. It aborts on a duplicate host and port, then uses `host_info["host_cpid"]` as the config entry's unique ID.
  - The `hassio` step handles Supervisor discovery: the BOINC app (`hectorespert/boinc-addons`) posts `{host, port, password}` to the Supervisor, which starts this flow with a `HassioServiceInfo`. The step validates the client first, aborting with the error as reason. It then calls `_abort_if_unique_id_configured(updates=...)`, so an entry that already exists takes the app's host, port and password. Otherwise `hassio_confirm` asks the user to confirm. Supervisor removes entries on app uninstall only when their unique ID is the discovery UUID, so entries made this way are not removed with the app.
  - The reauth step asks only for the password. It aborts with `unique_id_mismatch` if another computer answers at the entry's address, and otherwise updates the password and reloads the entry.
  - The reconfigure step asks for the host, port and password, suggesting the current host and port. The password is optional, so the current one is kept without being sent to the frontend. Like reauth, it aborts with `unique_id_mismatch` if another computer answers, so an entry never changes computer.
- **`sensor.py`**: each sensor is a `BoincSensorEntityDescription` in `SENSORS`, with a `value_fn` that computes its value from `coordinator.data`. Task counts classify each downloaded task as exactly one of running, waiting or suspended, as the BOINC Manager does: `_is_running` first, then `_is_held` decides between suspended and waiting. "Running tasks" counts the tasks the BOINC Manager would show as running (`_is_running`, a port of `CSimpleTaskPanel::isRunning()` in BOINC's `clientgui/sg_TaskPanel.cpp`): computing not suspended, the task and its project not suspended from the GUI, `scheduler_state == SCHEDULED` and `active_task_state == EXECUTING`. BOINC has no client-wide "computing" state: `cc_status.task_suspend_reason` only says whether computing is allowed. The "Suspend reason" and "GPU suspend reason" sensors are enums in the diagnostic category: `SUSPEND_REASONS` maps the reasons `check_suspend_processing()` in BOINC's `client/cs_prefs.cpp` can return to their states, and any other value is unknown. The other enum sensors work the same way: `NETWORK_SUSPEND_REASONS` (from `check_suspend_network()`) for the network suspend reason, `MODES` for the computing, GPU computing and network modes, and `NETWORK_STATUSES` (from `NET_STATUS::network_status()` in `client/net_stats.cpp`) for the network status. The network status sensor is disabled by default (`entity_registry_enabled_default=False`), as it goes between online and no connection needed from one poll to the next.
- **`binary_sensor.py`**: each binary sensor is a `BoincBinarySensorEntityDescription` in `BINARY_SENSORS`, with an `is_on_fn`. "Suspended" and "GPU suspended" are on when `BoincData.suspend_reason` or `gpu_suspend_reason` is not `NOT_SUSPENDED`. Their states are translated as Yes and No.

- **`switch.py`**: each switch is a `BoincSwitchEntityDescription` in `SWITCHES` for a mode of the BOINC Manager's Activity menu: "Computing" for the run mode (`task_mode`, `set_run_mode`), "GPU computing" for the GPU mode (`gpu_mode`, `set_gpu_mode`) and "Network" for the network mode (`network_mode`, `set_network_mode`). A switch is off only when its mode is `Mode.NEVER`. Turning it on sets `Mode.AUTO`, so the BOINC preferences still apply, and turning it off sets `Mode.NEVER`. The GPU switch is created only when `host_info["coprocs"]` is not empty, as the BOINC Manager shows the GPU modes only then. The GPU binary sensor and sensor use the same check, `has_gpu` in `coordinator.py`, through an `exists_fn` in their descriptions.

- **`update.py`**: `BoincUpdate`, the "BOINC client" update entity, reads the main coordinator for `installed_version` and availability, and listens to `coordinator.newer_version` too. `latest_version` is the reported `newer_version`, the installed version when it is empty, or `None` before the first check. It can't install. `async_update`, which "Check for updates" calls through `homeassistant.update_entity`, refreshes both coordinators.

- **`diagnostics.py`**: returns only the fields the device, the switches, the suspend sensors and the update entity read: the client version, `p_model`, the `count` and `name` of each GPU in `coprocs`, the modes and suspend reasons of `cc_status`, and the data of `coordinator.newer_version`. So there is nothing to redact. The tasks are left out on purpose. When one of them reads a new field, add it here too.

To add an entity, also add its name under `entity.<platform>.<key>` in the translation files and its icon in `icons.json`. Then regenerate the snapshot.

The translation files are `translations/en.json` and `translations/es.json`, in Spanish as spoken in Spain. Every user-facing string goes in both, with the same keys and placeholders. There is no `strings.json`: `en.json` is the source.

## Tests

The tests use `pytest-homeassistant-custom-component`. `tests/conftest.py` provides:

- `mock_newer_version_client`: patches `RPCClient` in `custom_components.boinc.coordinator`, which the check for a newer version opens, with another mock than `mock_boinc_client`, so the calls of the two connections don't mix. It reports no newer version. `mock_boinc_client` requests it, so no test opens a real connection. The first check runs as a background task: wait for it with `hass.async_block_till_done(wait_background_tasks=True)`.
- `mock_boinc_client`: patches `RPCClient` where `custom_components.boinc` and `custom_components.boinc.config_flow` import it. If another module imports `RPCClient`, add a patch for it there too. The mock returns the JSON fixtures in `tests/fixtures/`, and its `connect` side effect sets `client.connected = True`. Each call returns the same dict, and the coordinator keeps the `host_info` it got: to test a change the client reports after a reconnect, replace `return_value` with a new dict instead of changing the old one in place, as aioboinc returns a new dict for each reply. `close` doesn't reset `connected`, so after a reload the new coordinator finds the mock connected.
- `init_integration`: sets up a config entry titled `cruncher`, so entity IDs look like `sensor.cruncher_running_tasks`.
- `entity_registry_enabled_by_default`: creates the entities that are disabled by default as enabled, as the fixture of Home Assistant core does. `snapshot_platform` fails on a disabled entity, so a snapshot test of a platform with one needs it, and so does any test that reads the state of one.
- `snapshot`: uses Home Assistant's syrupy extension. `snapshot_platform` checks the entities against `tests/snapshots/`.

## Versioning and release

- The `aioboinc` version is pinned in both `pyproject.toml` (the `test` group) and `manifest.json` `requirements`. Keep the two in sync. Dependabot may bump only one of them.
- `habluetooth` is pinned in the `test` group to the version in the `homeassistant/package_constraints.txt` of the Home Assistant that `pytest-homeassistant-custom-component` installs, because pip doesn't apply that file. Without the pin, pip installs a newer one, and every test fails in setup when `pytest-homeassistant-custom-component` patches a function that version removed. Update the pin when you bump `pytest-homeassistant-custom-component`. Dependabot ignores `habluetooth`.
- The release workflow fails if the GitHub release tag doesn't equal `manifest.json` `version`, written without a `v` prefix. It zips the contents of `custom_components/boinc` with `manifest.json` at the ZIP root, and uploads the file as `boinc.zip`, the name `hacs.json` expects.
- User-facing behavior is documented in `README.md`. Update it when you add entities or change setup.

## Commits and pull requests

Credit Claude with an `Assisted-by:` trailer, never `Co-Authored-By:`, in both commit messages and pull request descriptions. Don't add a `Claude-Session:` trailer.

```
Assisted-by: Claude Opus 5.5 <noreply@anthropic.com>
```
