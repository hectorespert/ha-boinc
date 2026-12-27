"""Test the BOINC switches."""

from typing import NamedTuple
from unittest.mock import MagicMock, patch

from aioboinc import BOINCAuthError, BOINCConnectionError, Mode
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from homeassistant.components.switch import (
    DOMAIN as SWITCH_DOMAIN,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er


class Switch(NamedTuple):
    """A switch, the mode in cc_status it reflects, and the client setter of it."""

    entity_id: str
    mode_key: str
    setter: str


COMPUTING = Switch("switch.cruncher_computing", "task_mode", "set_run_mode")
GPU_COMPUTING = Switch("switch.cruncher_gpu_computing", "gpu_mode", "set_gpu_mode")
NETWORK = Switch("switch.cruncher_network", "network_mode", "set_network_mode")

SWITCHES = [
    pytest.param(COMPUTING, id="computing"),
    pytest.param(GPU_COMPUTING, id="gpu_computing"),
    pytest.param(NETWORK, id="network"),
]


@pytest.mark.usefixtures("mock_boinc_client")
async def test_switches(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the BOINC switches."""
    mock_config_entry.add_to_hass(hass)
    with patch("custom_components.boinc.PLATFORMS", [Platform.SWITCH]):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


async def test_no_gpu(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test there is no GPU computing switch on a computer without a GPU."""
    mock_boinc_client.get_host_info.return_value["coprocs"] = {}
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(COMPUTING.entity_id) is not None
    assert hass.states.get(NETWORK.entity_id) is not None
    assert hass.states.get(GPU_COMPUTING.entity_id) is None


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        pytest.param(Mode.ALWAYS, STATE_ON, id="always"),
        pytest.param(Mode.AUTO, STATE_ON, id="auto"),
        pytest.param(Mode.NEVER, STATE_OFF, id="never"),
    ],
)
async def test_state(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    mode: Mode,
    expected: str,
) -> None:
    """Test each switch is off only when its mode is never."""
    for switch in (COMPUTING, GPU_COMPUTING, NETWORK):
        mock_boinc_client.get_cc_status.return_value[switch.mode_key] = mode
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    for switch in (COMPUTING, GPU_COMPUTING, NETWORK):
        assert hass.states.get(switch.entity_id).state == expected


@pytest.mark.usefixtures("init_integration")
@pytest.mark.parametrize("switch", SWITCHES)
async def test_turn_off(
    hass: HomeAssistant,
    mock_boinc_client: MagicMock,
    switch: Switch,
) -> None:
    """Test turning a switch off suspends its mode and refreshes the state."""
    mock_boinc_client.get_cc_status.return_value[switch.mode_key] = Mode.NEVER

    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: switch.entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    getattr(mock_boinc_client, switch.setter).assert_awaited_once_with(Mode.NEVER)
    assert mock_boinc_client.get_cc_status.call_count == 2
    assert hass.states.get(switch.entity_id).state == STATE_OFF


@pytest.mark.parametrize("switch", SWITCHES)
async def test_turn_on(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    switch: Switch,
) -> None:
    """Test turning a switch on sets its mode to auto and refreshes the state."""
    mock_boinc_client.get_cc_status.return_value[switch.mode_key] = Mode.NEVER
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(switch.entity_id).state == STATE_OFF

    mock_boinc_client.get_cc_status.return_value[switch.mode_key] = Mode.AUTO
    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_ON,
        {ATTR_ENTITY_ID: switch.entity_id},
        blocking=True,
    )
    await hass.async_block_till_done()

    getattr(mock_boinc_client, switch.setter).assert_awaited_once_with(Mode.AUTO)
    assert mock_boinc_client.get_cc_status.call_count == 2
    assert hass.states.get(switch.entity_id).state == STATE_ON


@pytest.mark.usefixtures("init_integration")
async def test_reconnect(
    hass: HomeAssistant,
    mock_boinc_client: MagicMock,
) -> None:
    """Test turning a switch connects again after the connection dropped."""
    mock_boinc_client.connected = False

    await hass.services.async_call(
        SWITCH_DOMAIN,
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: COMPUTING.entity_id},
        blocking=True,
    )

    assert mock_boinc_client.connect.call_count == 2
    assert mock_boinc_client.authorize.call_count == 2
    mock_boinc_client.set_run_mode.assert_awaited_once_with(Mode.NEVER)


@pytest.mark.usefixtures("init_integration")
@pytest.mark.parametrize("switch", SWITCHES)
@pytest.mark.parametrize(
    ("side_effect", "translation_key"),
    [
        pytest.param(BOINCConnectionError, "cannot_connect", id="cannot_connect"),
        pytest.param(BOINCAuthError, "invalid_auth", id="invalid_auth"),
    ],
)
async def test_error(
    hass: HomeAssistant,
    mock_boinc_client: MagicMock,
    switch: Switch,
    side_effect: type[Exception],
    translation_key: str,
) -> None:
    """Test an error of the BOINC client while turning a switch is raised."""
    getattr(mock_boinc_client, switch.setter).side_effect = side_effect

    with pytest.raises(HomeAssistantError) as exc_info:
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_OFF,
            {ATTR_ENTITY_ID: switch.entity_id},
            blocking=True,
        )

    assert exc_info.value.translation_key == translation_key
    assert hass.states.get(switch.entity_id).state == STATE_ON


@pytest.mark.parametrize("switch", SWITCHES)
async def test_auth_error_starts_reauth(
    hass: HomeAssistant,
    mock_boinc_client: MagicMock,
    init_integration: MockConfigEntry,
    switch: Switch,
) -> None:
    """Test a rejected password while turning a switch starts reauth at once.

    It doesn't wait for the next update to find the password rejected.
    """
    getattr(mock_boinc_client, switch.setter).side_effect = BOINCAuthError

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_OFF,
            {ATTR_ENTITY_ID: switch.entity_id},
            blocking=True,
        )
    await hass.async_block_till_done()

    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["step_id"] == "reauth_confirm"
    assert flows[0]["context"]["entry_id"] == init_integration.entry_id


@pytest.mark.usefixtures("init_integration")
async def test_connection_error_no_reauth(
    hass: HomeAssistant,
    mock_boinc_client: MagicMock,
) -> None:
    """Test a connection error while turning a switch doesn't start reauth."""
    mock_boinc_client.set_run_mode.side_effect = BOINCConnectionError

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            SWITCH_DOMAIN,
            SERVICE_TURN_OFF,
            {ATTR_ENTITY_ID: COMPUTING.entity_id},
            blocking=True,
        )
    await hass.async_block_till_done()

    assert hass.config_entries.flow.async_progress() == []
