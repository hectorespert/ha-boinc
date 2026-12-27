"""Test the BOINC update entity."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

from aioboinc import (
    BOINCAuthError,
    BOINCConnectionError,
    BOINCTimeoutError,
    SuspendReason,
)
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from custom_components.boinc.coordinator import (
    NEWER_VERSION_INTERVAL,
    NEWER_VERSION_TIMEOUT,
)
from homeassistant.components.homeassistant import (
    DOMAIN as HOMEASSISTANT_DOMAIN,
    SERVICE_UPDATE_ENTITY,
)
from homeassistant.components.update import ATTR_LATEST_VERSION, ATTR_RELEASE_URL
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from .conftest import MOCK_USER_INPUT

ENTITY_ID = "update.cruncher_boinc_client"
DOWNLOAD_URL = "https://boinc.berkeley.edu/download.php"
NEWER_VERSION = {"newer_version": "8.2.11", "download_url": DOWNLOAD_URL}


async def _async_setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up the entry, and wait for the first check for a newer version."""
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _async_check_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Let a day go by, so the update entity checks again."""
    freezer.tick(NEWER_VERSION_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.usefixtures("mock_boinc_client")
async def test_update(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the BOINC update entity."""
    with patch("custom_components.boinc.PLATFORMS", [Platform.UPDATE]):
        await _async_setup(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


@pytest.mark.usefixtures("mock_boinc_client")
async def test_check_connection(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_newer_version_client: MagicMock,
) -> None:
    """Test the check opens, authorizes and closes a connection of its own."""
    with patch(
        "custom_components.boinc.coordinator.RPCClient",
        return_value=mock_newer_version_client,
    ) as mock_client_class:
        await _async_setup(hass, mock_config_entry)

    mock_client_class.assert_called_once_with(
        MOCK_USER_INPUT["host"],
        MOCK_USER_INPUT["password"],
        MOCK_USER_INPUT["port"],
        NEWER_VERSION_TIMEOUT,
    )
    mock_newer_version_client.__aenter__.assert_awaited_once()
    mock_newer_version_client.authorize.assert_awaited_once()
    mock_newer_version_client.get_newer_version.assert_awaited_once()
    mock_newer_version_client.__aexit__.assert_awaited_once()


@pytest.mark.usefixtures("mock_boinc_client")
async def test_newer_version(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_newer_version_client: MagicMock,
) -> None:
    """Test the entity is on when the BOINC client reports a newer version."""
    mock_newer_version_client.get_newer_version.return_value = NEWER_VERSION
    await _async_setup(hass, mock_config_entry)

    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_ON
    assert state.attributes[ATTR_LATEST_VERSION] == "8.2.11"
    assert state.attributes[ATTR_RELEASE_URL] == DOWNLOAD_URL


async def test_upgraded_past_newer_version(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    mock_newer_version_client: MagicMock,
) -> None:
    """Test a version older than the one running shows no update.

    The BOINC client reports what its last check found when it can't reach the
    BOINC website, which may be from before it was upgraded.
    """
    mock_boinc_client.exchange_versions.return_value = {
        "major": 8,
        "minor": 2,
        "release": 12,
    }
    mock_newer_version_client.get_newer_version.return_value = NEWER_VERSION
    await _async_setup(hass, mock_config_entry)

    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_OFF


async def test_checks_daily(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    mock_newer_version_client: MagicMock,
) -> None:
    """Test the entity checks for a newer version once a day."""
    await _async_setup(hass, mock_config_entry)
    mock_newer_version_client.get_newer_version.return_value = NEWER_VERSION

    freezer.tick(timedelta(hours=23))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert mock_newer_version_client.get_newer_version.await_count == 1
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_OFF

    await _async_check_again(hass, freezer)
    assert mock_newer_version_client.get_newer_version.await_count == 2
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_ON


async def test_check_for_updates(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    mock_newer_version_client: MagicMock,
) -> None:
    """Test "Check for updates" checks for a newer version at once."""
    await async_setup_component(hass, HOMEASSISTANT_DOMAIN, {})
    await _async_setup(hass, mock_config_entry)
    mock_newer_version_client.get_newer_version.return_value = NEWER_VERSION

    await hass.services.async_call(
        HOMEASSISTANT_DOMAIN,
        SERVICE_UPDATE_ENTITY,
        {ATTR_ENTITY_ID: ENTITY_ID},
        blocking=True,
    )

    assert mock_newer_version_client.get_newer_version.await_count == 2
    assert mock_boinc_client.get_cc_status.await_count == 2
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_ON


@pytest.mark.parametrize(
    "reason",
    [
        pytest.param(SuspendReason.USER_REQ, id="network_mode_never"),
        pytest.param(SuspendReason.TIME_OF_DAY, id="time_of_day"),
    ],
)
async def test_network_suspended(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    mock_newer_version_client: MagicMock,
    reason: SuspendReason,
) -> None:
    """Test there is no check while the network of the BOINC client is suspended.

    The client would still ask the BOINC website. The entity keeps what the
    last check found.
    """
    mock_newer_version_client.get_newer_version.return_value = NEWER_VERSION
    await _async_setup(hass, mock_config_entry)
    mock_boinc_client.get_cc_status.return_value = {
        **mock_boinc_client.get_cc_status.return_value,
        "network_suspend_reason": reason,
    }
    coordinator = mock_config_entry.runtime_data
    await coordinator.async_refresh()

    await coordinator.newer_version.async_refresh()

    assert mock_newer_version_client.get_newer_version.await_count == 1
    assert coordinator.newer_version.last_update_success
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_ON


async def test_network_suspended_at_setup(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    mock_newer_version_client: MagicMock,
) -> None:
    """Test the state is unknown when the network is suspended from the start."""
    mock_boinc_client.get_cc_status.return_value = {
        **mock_boinc_client.get_cc_status.return_value,
        "network_suspend_reason": SuspendReason.USER_REQ,
    }
    await _async_setup(hass, mock_config_entry)

    mock_newer_version_client.get_newer_version.assert_not_awaited()
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_UNKNOWN


@pytest.mark.parametrize(
    ("method", "error"),
    [
        pytest.param("__aenter__", BOINCConnectionError, id="cannot_connect"),
        pytest.param("authorize", BOINCAuthError, id="invalid_auth"),
        pytest.param("get_newer_version", BOINCTimeoutError, id="timeout"),
    ],
)
@pytest.mark.usefixtures("mock_boinc_client")
async def test_check_error(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_newer_version_client: MagicMock,
    method: str,
    error: type[Exception],
) -> None:
    """Test a failed check keeps what the last one found, and the entity available."""
    mock_newer_version_client.get_newer_version.return_value = NEWER_VERSION
    await _async_setup(hass, mock_config_entry)
    getattr(mock_newer_version_client, method).side_effect = error
    newer_version = mock_config_entry.runtime_data.newer_version

    await newer_version.async_refresh()

    assert not newer_version.last_update_success
    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_ON


@pytest.mark.usefixtures("mock_boinc_client")
async def test_first_check_error(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_newer_version_client: MagicMock,
) -> None:
    """Test the state is unknown when the first check fails."""
    mock_newer_version_client.get_newer_version.side_effect = BOINCConnectionError
    await _async_setup(hass, mock_config_entry)

    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_UNKNOWN


async def test_unavailable(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test the entity is unavailable while the BOINC client doesn't answer."""
    await _async_setup(hass, mock_config_entry)
    mock_boinc_client.get_cc_status.side_effect = BOINCConnectionError

    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    state = hass.states.get(ENTITY_ID)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE
