"""Test the BOINC config flow."""

from unittest.mock import AsyncMock, MagicMock

from aioboinc import BOINCAuthError, BOINCConnectionError, BOINCProtocolError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.boinc.const import DOMAIN
from homeassistant.config_entries import SOURCE_HASSIO, SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.hassio import HassioServiceInfo

from .conftest import HOST_CPID, MOCK_USER_INPUT


@pytest.mark.usefixtures("mock_boinc_client")
async def test_user_flow(hass: HomeAssistant, mock_setup_entry: AsyncMock) -> None:
    """Test the full user flow."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], MOCK_USER_INPUT
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "cruncher"
    assert result["data"] == MOCK_USER_INPUT
    assert result["result"].unique_id == HOST_CPID
    assert len(mock_setup_entry.mock_calls) == 1


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        pytest.param(BOINCAuthError, "invalid_auth", id="invalid_auth"),
        pytest.param(BOINCConnectionError, "cannot_connect", id="cannot_connect"),
        pytest.param(BOINCProtocolError, "cannot_connect", id="not_boinc"),
        pytest.param(RuntimeError, "unknown", id="unknown"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
    mock_boinc_client: MagicMock,
    side_effect: type[Exception],
    error: str,
) -> None:
    """Test the user flow shows errors and recovers from them."""
    mock_boinc_client.authorize.side_effect = side_effect

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], MOCK_USER_INPUT
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    mock_boinc_client.authorize.side_effect = None

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], MOCK_USER_INPUT
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(mock_setup_entry.mock_calls) == 1


@pytest.mark.usefixtures("mock_boinc_client")
@pytest.mark.parametrize(
    "host",
    [
        pytest.param(MOCK_USER_INPUT[CONF_HOST], id="same_host"),
        pytest.param("cruncher.local", id="same_client"),
    ],
)
async def test_user_flow_already_configured(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
    mock_config_entry: MockConfigEntry,
    host: str,
) -> None:
    """Test the user flow aborts for a BOINC client already configured."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**MOCK_USER_INPUT, CONF_HOST: host}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(mock_setup_entry.mock_calls) == 0


async def test_reauth_flow(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test the reauth flow updates the password and reloads the entry."""
    mock_config_entry.add_to_hass(hass)

    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["description_placeholders"]["host"] == MOCK_USER_INPUT[CONF_HOST]
    assert result["description_placeholders"]["port"] == str(MOCK_USER_INPUT[CONF_PORT])

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data == {
        **MOCK_USER_INPUT,
        CONF_PASSWORD: "new-password",
    }
    assert mock_config_entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        pytest.param(BOINCAuthError, "invalid_auth", id="invalid_auth"),
        pytest.param(BOINCConnectionError, "cannot_connect", id="cannot_connect"),
        pytest.param(RuntimeError, "unknown", id="unknown"),
    ],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_reauth_flow_errors(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    side_effect: type[Exception],
    error: str,
) -> None:
    """Test the reauth flow shows errors and recovers from them."""
    mock_config_entry.add_to_hass(hass)
    mock_boinc_client.authorize.side_effect = side_effect

    result = await mock_config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    mock_boinc_client.authorize.side_effect = None

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_PASSWORD] == "new-password"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reauth_flow_unique_id_mismatch(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test the reauth flow aborts when another computer answers at the address."""
    mock_config_entry.add_to_hass(hass)
    mock_boinc_client.get_host_info.return_value = {
        **mock_boinc_client.get_host_info.return_value,
        "host_cpid": "fedcba9876543210fedcba9876543210",
    }

    result = await mock_config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"
    assert mock_config_entry.data == MOCK_USER_INPUT


RECONFIGURE_INPUT = {
    CONF_HOST: "192.168.1.30",
    CONF_PORT: 31417,
    CONF_PASSWORD: "new-password",
}


async def test_reconfigure_flow(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test the reconfigure flow updates the entry and reloads it."""
    mock_config_entry.add_to_hass(hass)

    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    # The form shows the current host and port, but not the password
    suggested = {
        key: (key.description or {}).get("suggested_value")
        for key in result["data_schema"].schema
    }
    assert suggested == {
        CONF_HOST: MOCK_USER_INPUT[CONF_HOST],
        CONF_PORT: MOCK_USER_INPUT[CONF_PORT],
        CONF_PASSWORD: None,
    }

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], RECONFIGURE_INPUT
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == RECONFIGURE_INPUT
    assert mock_config_entry.state is ConfigEntryState.LOADED


@pytest.mark.usefixtures("mock_boinc_client", "mock_setup_entry")
async def test_reconfigure_flow_keep_password(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the reconfigure flow keeps the password when none is entered."""
    mock_config_entry.add_to_hass(hass)

    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.30", CONF_PORT: 31416}
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == {**MOCK_USER_INPUT, CONF_HOST: "192.168.1.30"}


@pytest.mark.parametrize(
    ("side_effect", "error"),
    [
        pytest.param(BOINCAuthError, "invalid_auth", id="invalid_auth"),
        pytest.param(BOINCConnectionError, "cannot_connect", id="cannot_connect"),
        pytest.param(RuntimeError, "unknown", id="unknown"),
    ],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_flow_errors(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    side_effect: type[Exception],
    error: str,
) -> None:
    """Test the reconfigure flow shows errors and recovers from them."""
    mock_config_entry.add_to_hass(hass)
    mock_boinc_client.authorize.side_effect = side_effect

    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], RECONFIGURE_INPUT
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    assert mock_config_entry.data == MOCK_USER_INPUT

    mock_boinc_client.authorize.side_effect = None

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], RECONFIGURE_INPUT
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == RECONFIGURE_INPUT


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_flow_unique_id_mismatch(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test the reconfigure flow aborts when another computer answers."""
    mock_config_entry.add_to_hass(hass)
    mock_boinc_client.get_host_info.return_value = {
        **mock_boinc_client.get_host_info.return_value,
        "host_cpid": "fedcba9876543210fedcba9876543210",
    }

    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], RECONFIGURE_INPUT
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "unique_id_mismatch"
    assert mock_config_entry.data == MOCK_USER_INPUT


ADDON_INPUT = {
    CONF_HOST: "1a2b3c4d-boinc",
    CONF_PORT: 31416,
    CONF_PASSWORD: "addon-password",
}

HASSIO_DISCOVERY = HassioServiceInfo(
    config={**ADDON_INPUT, "addon": "BOINC"},
    name="BOINC",
    slug="1a2b3c4d_boinc",
    uuid="5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b",
)


@pytest.mark.usefixtures("mock_boinc_client")
async def test_hassio_flow(hass: HomeAssistant, mock_setup_entry: AsyncMock) -> None:
    """Test setting up the BOINC client announced by the BOINC app."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_HASSIO}, data=HASSIO_DISCOVERY
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "hassio_confirm"
    assert result["description_placeholders"]["addon"] == "BOINC"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "cruncher"
    assert result["data"] == ADDON_INPUT
    assert result["result"].unique_id == HOST_CPID
    assert len(mock_setup_entry.mock_calls) == 1


@pytest.mark.usefixtures("mock_boinc_client", "mock_setup_entry")
async def test_hassio_flow_already_configured(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test the BOINC app updates the entry of a client already set up."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_HASSIO}, data=HASSIO_DISCOVERY
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert mock_config_entry.data == ADDON_INPUT


@pytest.mark.parametrize(
    ("side_effect", "reason"),
    [
        pytest.param(BOINCAuthError, "invalid_auth", id="invalid_auth"),
        pytest.param(BOINCConnectionError, "cannot_connect", id="cannot_connect"),
        pytest.param(RuntimeError, "unknown", id="unknown"),
    ],
)
@pytest.mark.usefixtures("mock_setup_entry")
async def test_hassio_flow_errors(
    hass: HomeAssistant,
    mock_boinc_client: MagicMock,
    side_effect: type[Exception],
    reason: str,
) -> None:
    """Test the discovery aborts when the announced client does not answer."""
    mock_boinc_client.authorize.side_effect = side_effect

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_HASSIO}, data=HASSIO_DISCOVERY
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == reason
