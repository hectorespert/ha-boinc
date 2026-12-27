"""Common fixtures for the BOINC tests."""

from collections.abc import Generator
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.syrupy import (
    HomeAssistantSnapshotExtension,
)
from syrupy.assertion import SnapshotAssertion

from custom_components.boinc.const import DOMAIN
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant

FIXTURES = Path(__file__).parent / "fixtures"

HOST_CPID = "0123456789abcdef0123456789abcdef"

MOCK_USER_INPUT = {
    CONF_HOST: "192.168.1.20",
    CONF_PORT: 31416,
    CONF_PASSWORD: "test-password",
}


def load_fixture(filename: str) -> Any:
    """Load a JSON fixture of this repository."""
    return json.loads((FIXTURES / filename).read_text(encoding="utf-8"))


@pytest.fixture
def snapshot(snapshot: SnapshotAssertion) -> SnapshotAssertion:
    """Serialize snapshots like Home Assistant Core does."""
    return snapshot.use_extension(HomeAssistantSnapshotExtension)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components."""


@pytest.fixture
def entity_registry_enabled_by_default() -> Generator[None]:
    """Create the entities that are disabled by default as enabled.

    Home Assistant core has this fixture, but
    pytest-homeassistant-custom-component doesn't.
    """
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default",
        new_callable=PropertyMock,
        return_value=True,
    ):
        yield


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Override async_setup_entry."""
    with patch(
        "custom_components.boinc.async_setup_entry",
        new_callable=AsyncMock,
        return_value=True,
    ) as mock_setup_entry:
        yield mock_setup_entry


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Mock a BOINC config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="cruncher",
        data=MOCK_USER_INPUT,
        unique_id=HOST_CPID,
    )


NO_NEWER_VERSION = {
    "newer_version": "",
    "download_url": "https://boinc.berkeley.edu/download.php",
}


@pytest.fixture
def mock_newer_version_client() -> Generator[MagicMock]:
    """Mock the BOINC GUI RPC client that checks for a newer version.

    The check opens a connection of its own, so this is another mock than
    mock_boinc_client.
    """
    with patch(
        "custom_components.boinc.coordinator.RPCClient", autospec=True
    ) as mock_client_class:
        client = mock_client_class.return_value
        client.__aenter__.return_value = client
        client.get_newer_version.return_value = NO_NEWER_VERSION
        yield client


@pytest.fixture
def mock_boinc_client(mock_newer_version_client: MagicMock) -> Generator[MagicMock]:
    """Mock the BOINC GUI RPC client."""
    with (
        patch("custom_components.boinc.RPCClient", autospec=True) as mock_client_class,
        patch(
            "custom_components.boinc.config_flow.RPCClient",
            new=mock_client_class,
        ),
    ):
        client = mock_client_class.return_value
        client.__aenter__.return_value = client
        client.connected = False

        async def connect() -> None:
            client.connected = True

        client.connect.side_effect = connect
        client.get_host_info.return_value = load_fixture("host_info.json")
        client.exchange_versions.return_value = {
            "major": 8,
            "minor": 2,
            "release": 4,
        }
        client.get_cc_status.return_value = load_fixture("cc_status.json")
        client.get_results.return_value = load_fixture("results.json")
        yield client


@pytest.fixture
async def init_integration(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> MockConfigEntry:
    """Set up the BOINC integration for testing."""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    return mock_config_entry
