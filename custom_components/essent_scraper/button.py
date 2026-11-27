"""Button to force a tariff refresh."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import const
from .coordinator import EssentCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([EssentUpdateButton(entry)])


class EssentUpdateButton(CoordinatorEntity[EssentCoordinator], ButtonEntity):
    """Fetch the tariffs now instead of waiting for the schedule."""

    _attr_has_entity_name = True
    _attr_name = "Nu bijwerken"
    _attr_icon = "mdi:refresh"

    def __init__(self, entry: ConfigEntry) -> None:
        coordinator: EssentCoordinator = entry.runtime_data.coordinator
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_update"
        self._attr_device_info = DeviceInfo(
            identifiers={(const.DOMAIN, entry.entry_id)},
            name=const.NAME,
            manufacturer="Essent",
            model="Mijn Essent tariff API",
        )

    async def async_press(self) -> None:
        await self.coordinator.async_refresh()
