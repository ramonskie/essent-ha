"""Sensor exposing the last scrape and all extracted tariff values."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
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
    async_add_entities([EssentTariffSensor(entry)])


class EssentTariffSensor(CoordinatorEntity[EssentCoordinator], SensorEntity):
    """Last successful update; the tariff values are attributes."""

    _attr_has_entity_name = True
    _attr_name = "Tarieven"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:lightning-bolt"

    def __init__(self, entry: ConfigEntry) -> None:
        coordinator: EssentCoordinator = entry.runtime_data.coordinator
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_tariffs"
        self._attr_device_info = DeviceInfo(
            identifiers={(const.DOMAIN, entry.entry_id)},
            name=const.NAME,
            manufacturer="Essent",
            model="Mijn Essent tariff API",
        )

    @property
    def native_value(self):
        data: dict[str, Any] = self.coordinator.data or {}
        return data.get("updated_at")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data: dict[str, Any] = self.coordinator.data or {}
        values = {
            key: item.get("value") for key, item in (data.get("values") or {}).items()
        }
        return {
            "values": values,
            "classified": (data.get("counts") or {}).get("classified", 0),
            "written": len(data.get("written") or []),
            "skipped": len(data.get("skipped") or []),
            "errors": len(data.get("errors") or []),
            "skipped_detail": data.get("skipped") or [],
            "error_detail": data.get("errors") or [],
        }
