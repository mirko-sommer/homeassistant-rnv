"""Sensors for RNV departures.

This module defines Home Assistant sensor entities for tracking public transport departures
from RNV stations, including next, second, and third departures, with platform and line filtering.
"""

from datetime import UTC, datetime, timedelta
import logging
from typing import Any
import re
from hashlib import sha256
import asyncio
import json
import os

import requests
from bs4 import BeautifulSoup

from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import (
    CAPACITY_LEVELS,
    CLIENT_API_URL,
    CONF_DEPARTURE_LIST,
    CONF_DEPARTURE_LIST_SIZE,
    DEFAULT_DEPARTURE_LIST_SIZE,
    OAUTH_URL_TEMPLATE,
    RNV_DEPARTED_GRACE_SECONDS,
    RNV_DEPARTURE_VALID_MINUTES,
    SINGLE_SENSOR_DEPARTURES,
    VEHICLE_CACHE_FILE,
    VEHICLE_INFO_CACHE_HOURS,
)
from .coordinator import RNVCoordinator
from .station_data import StationDataHelper

_LOGGER = logging.getLogger(__name__)

# Global lock for vehicle table cache file operations
_GLOBAL_VEHICLE_CACHE_LOCK = asyncio.Lock()

# In-memory vehicle cache to avoid blocking file I/O
_VEHICLE_CACHE: dict[str, dict[str, Any]] | None = None
_VEHICLE_CACHE_LOADED = False


class RNVBaseSensor(CoordinatorEntity[RNVCoordinator], RestoreEntity):
    """Base sensor entity for RNV departures.

    Provides common logic for extracting and restoring departure times and attributes
    for a specific station, platform, and line, supporting fallback to cached or restored state.
    """

    @property
    def available(self) -> bool:
        """Return True if the entity has a valid, cached, or recent restored state; False otherwise."""
        # Only available if the current, cached, or restored state is present and less than RNV_DEPARTURE_VALID_MINUTES in the past
        state = self._current_state_for_index(self._departure_index)
        if state is None:
            return False
        try:
            dt = datetime.fromisoformat(state)
        except ValueError:
            return False
        now = datetime.now(UTC)
        earliest_allowed = now - timedelta(minutes=RNV_DEPARTURE_VALID_MINUTES)
        return dt >= earliest_allowed

    _attr_has_entity_name = True
    _attr_device_class = "timestamp"
    _attr_icon = "mdi:bus-clock"

    def __init__(
        self,
        coordinator: RNVCoordinator,
        station_id: str,
        platform: str,
        line: str,
        destination_label_filter: str, 
        departure_index: int,
    ) -> None:
        """Initialize the RNVBaseSensor."""
        super().__init__(coordinator)
        self._station_id = station_id
        self._global_id: str | None = None
        self._station_name: str | None = None
        self._location: dict[str, float] | None = None
        self._platform = platform or ""
        self._line = line or ""
        self._destination_label_filter = destination_label_filter or ""
        self._departure_index = departure_index
        # restored state/attributes populated in async_added_to_hass
        self._restored_state: str | None = None
        self._restored_attributes: dict[str, Any] | None = None
        # cache last valid state/attributes for error fallback
        self._last_valid_state: str | None = None
        self._last_valid_attributes: dict[str, Any] | None = None

    async def async_added_to_hass(self) -> None:
        """Restore last known state when Home Assistant starts.

        This allows the entity to keep its state across restarts until the
        coordinator fetches fresh data.
        """
        await super().async_added_to_hass()
        
        # Load station data asynchronously
        self._global_id = await StationDataHelper.get_station_global_id(self.hass, self._station_id)
        self._station_name = await StationDataHelper.get_station_name(self.hass, self._station_id)
        self._location = await StationDataHelper.get_station_location(self.hass, self._station_id)
        
        # Ensure vehicle cache is loaded
        await self._ensure_vehicle_cache_loaded()
        
        last_state = await self.async_get_last_state()
        if last_state is not None:
            # store raw state string and attributes for fallback
            self._restored_state = last_state.state
            # copy attributes to avoid accidental mutation
            self._restored_attributes = (
                dict(last_state.attributes) if last_state.attributes else None
            )

    def _current_state_for_index(self, index: int) -> str | None:
        """Return the current state for an index, fallback to last valid or restored state if missing.

        Only restore state if it is less than RNV_DEPARTURE_VALID_MINUTES minutes in the past.
        """
        val = self._extract_departure(index)
        if val is not None:
            # update last valid state
            self._last_valid_state = val
            return val
        # If coordinator data is missing (error), use last valid state
        if self._last_valid_state is not None:
            return self._last_valid_state
        # Check restored state age (ISO8601 string) on startup
        if self._restored_state:
            try:
                restored_dt = datetime.fromisoformat(self._restored_state)
            except ValueError:
                return None
            now = datetime.now(UTC)
            earliest_allowed = now - timedelta(minutes=RNV_DEPARTURE_VALID_MINUTES)
            if restored_dt >= earliest_allowed:
                return self._restored_state
        return None

    def _current_attrs_for_index(self, index: int) -> dict[str, Any] | None:
        """Return current extra attributes for an index, fallback to last valid or restored attributes if missing."""
        attrs = self._extract_journey_info(index)
        if attrs:
            # update last valid attributes
            self._last_valid_attributes = attrs.copy()
            return self._last_valid_attributes
        if self._last_valid_attributes is not None:
            return self._last_valid_attributes
        return self._restored_attributes

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information for the RNV station sensor."""
        # Get station name from stations.json
        
        # Keep backwards compatibility: only include filter hash when filter is present
        if self._destination_label_filter:
            identifiers = {(self._station_id, self._platform, self._line, "filter"+sha256(self._destination_label_filter.encode('utf-8')).hexdigest()[:8])}
        else:
            identifiers = {(self._station_id, self._platform, self._line)}
        
        # Build device name with station name if available
        device_name_parts = []
        # Use cached station name if already loaded, otherwise try to get from cache
        station_name = self._station_name or StationDataHelper.get_station_name_cached(self._station_id)
        if station_name:
            device_name_parts.append(station_name)
        else:
            device_name_parts.append(f"ID {self._station_id}")
        
        if self._platform:
            device_name_parts.append(f"Platform {self._platform}")
        if self._line:
            device_name_parts.append(f"Line {self._line}")
        if self._destination_label_filter:
            device_name_parts.append(f"Dest. Filter: {self._destination_label_filter}")
            
        device_name = " ".join(device_name_parts)
            
        return DeviceInfo(
            identifiers=identifiers,
            name=device_name,
            manufacturer="Rhein-Neckar-Verkehr GmbH",
            model="Live Departures",
        )
        
    @staticmethod
    def _is_vehicle_table_expired() -> bool:
        """Check if vehicle table cache file is expired.
        
        Returns:
            True if cache is expired or doesn't exist
        """
        cache_path = os.path.join(os.path.dirname(__file__), VEHICLE_CACHE_FILE)
        
        if not os.path.exists(cache_path):
            return True
        
        try:
            file_mtime = os.path.getmtime(cache_path)
            file_time = datetime.fromtimestamp(file_mtime, tz=UTC)
            now = datetime.now(UTC)
            expiry_time = file_time + timedelta(hours=VEHICLE_INFO_CACHE_HOURS)
            return now > expiry_time
        except (OSError, ValueError):
            return True

    def _get_desired_stops(self, journey: dict) -> dict:
        """Return journey filtered to only non-invalid anddesired stops"""

        # Filter out invalid stops (e.g., destination label contains "$")
        stops = journey.get("stops", [])
        filtered_stops = [
            s for s in stops if "$" not in s.get("destinationLabel", "")
        ]
        
        # If a destination filter is defined, apply it. 
        if self._destination_label_filter:
            # Filter out undesired end locations
            re_destination_label_filter = re.compile(self._destination_label_filter)
            filtered_stops = [
                s for s in filtered_stops if re_destination_label_filter.search(s.get("destinationLabel", ""))
            ]

        if filtered_stops is not stops:
            # Persist the filtered list back into the cached coordinator data
            # so other sensors won't see invalid entries either
            journey["stops"] = filtered_stops
        return filtered_stops

    def _station_attributes(self) -> dict[str, Any]:
        """Return the station-level attributes shared by all departures."""
        return {
            "hafas_id": self._station_id,
            "global_id": self._global_id,
            "station_name": self._station_name,
            "location": self._location,
        }

    def _build_departures(self) -> list[tuple[datetime, dict[str, Any]]] | None:
        """Return upcoming departures matching this sensor's filters, sorted by time.

        Each entry is (departure time, departure attributes). The departure time
        is the realtime departure if known, else the planned one. Departures are
        kept until RNV_DEPARTED_GRACE_SECONDS after they left. Returns None if
        no coordinator data is available.
        """
        try:
            elements = self.coordinator.data["data"]["station"]["journeys"]["elements"]
        except (KeyError, TypeError):
            return None

        now_utc = datetime.now(UTC)
        # The coordinator also fetches journeys whose planned time has passed
        # (to keep delayed ones); drop those whose realtime departure has passed
        earliest_allowed = now_utc - timedelta(seconds=RNV_DEPARTED_GRACE_SECONDS)
        language = (self.hass.config.language or "en").lower()
        departures: list[tuple[datetime, dict[str, Any]]] = []

        for journey in elements:
            filtered_stops = self._get_desired_stops(journey)
            line = journey.get("line", {}).get("lineGroup", {}).get("label")
            if self._line and line != self._line:
                continue

            for stop in filtered_stops:
                platform_label = stop.get("pole", {}).get("platform", {}).get("label")
                if self._platform and platform_label != self._platform:
                    continue

                dep_str = stop.get("realtimeDeparture", {}).get(
                    "isoString"
                ) or stop.get("plannedDeparture", {}).get("isoString")
                if not dep_str:
                    continue

                try:
                    dep_time = datetime.fromisoformat(dep_str)
                except ValueError:
                    continue

                # include departures (cancelled ones too) that have not left yet
                if dep_time < earliest_allowed:
                    continue

                departures.append(
                    (
                        dep_time,
                        self._departure_attributes(
                            journey, stop, line, platform_label, dep_time, now_utc, language
                        ),
                    )
                )

        departures.sort(key=lambda tup: tup[0])

        # Trigger vehicle table fetch if expired
        if departures and RNVBaseSensor._is_vehicle_table_expired():
            self.hass.async_create_task(self._update_vehicle_table_cache())

        return departures

    def _departure_attributes(
        self,
        journey: dict[str, Any],
        stop: dict[str, Any],
        line: str | None,
        platform_label: str | None,
        dep_time: datetime,
        now_utc: datetime,
        language: str,
    ) -> dict[str, Any]:
        """Return the attributes of one departure (without station attributes)."""
        # Check if destination label indicates cancellation
        destination_label = stop.get("destinationLabel", "")
        cancelled = journey.get("cancelled", False)
        if destination_label.strip().lower() == "entfällt":
            cancelled = True

        loads = journey.get("loads") or [{}]
        load_type_raw = loads[0].get("loadType")
        load_ratio_raw = loads[0].get("ratio")
        dep_local = dt_util.as_local(dep_time)

        if cancelled:
            until_display = "entfällt" if language.startswith("de") else "cancelled"
        else:
            diff_seconds = int((dep_time - now_utc).total_seconds())
            minutes_remaining = max(0, diff_seconds // 60)
            if minutes_remaining >= 60:
                until_display = dep_local.strftime("%H:%M")
            elif minutes_remaining > 0:
                until_display = f"{minutes_remaining} min"
            else:
                until_display = "sofort" if language.startswith("de") else "now"

        vehicle_number = journey.get("vehicles", [None])[0] if journey.get("vehicles") else None

        # nextStops starts at this station, so the second entry is the next stop
        next_stops = journey.get("nextStops") or []
        next_stop = (
            (next_stops[1].get("station") or {}).get("name")
            if len(next_stops) > 1
            else None
        )

        return {
            "platform": platform_label,
            "label": line,
            "destination_filter": self._destination_label_filter or None,
            "destination": stop.get("destinationLabel"),
            "next_stop": next_stop,
            "planned_time": stop.get("plannedDeparture", {}).get("isoString"),
            "realtime_time": stop.get("realtimeDeparture", {}).get("isoString"),
            "realtime_time_local": dep_local.strftime("%H:%M"),
            "cancelled": cancelled,
            "time_until_departure": until_display,
            "load_ratio": f"{round(load_ratio_raw * 100)}%"
            if isinstance(load_ratio_raw, (float, int))
            else None,
            "load_type": CAPACITY_LEVELS.get(load_type_raw),
            "vehicle": vehicle_number,
            "vehicle_info": RNVBaseSensor._get_vehicle_info(vehicle_number),
        }

    def _extract_departure(self, index: int) -> str | None:
        """Extract the ISO formatted departure time at the given index."""
        departures = self._build_departures()
        if departures and index < len(departures):
            return departures[index][0].isoformat()
        return None

    def _extract_journey_info(self, index: int) -> dict[str, Any] | None:
        """Extract the attributes of the departure at the given index."""
        departures = self._build_departures()
        if departures and index < len(departures):
            return {**self._station_attributes(), **departures[index][1]}
        return None
    
    @staticmethod
    def _load_vehicle_cache_sync(cache_path: str) -> dict[str, Any]:
        """Synchronously load vehicle cache from file.
        
        This is a helper method that should only be called from an executor.
        
        Args:
            cache_path: Path to the vehicle cache file
            
        Returns:
            Dict with vehicle cache data
        """
        try:
            if os.path.exists(cache_path):
                with open(cache_path, "r", encoding="utf-8") as f:
                    return json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            _LOGGER.debug("Failed to read vehicle cache: %s", e)
        return {}
    
    @staticmethod
    def _save_vehicle_cache_sync(cache_path: str, vehicle_table: dict[str, Any]) -> None:
        """Synchronously save vehicle cache to file.
        
        This is a helper method that should only be called from an executor.
        
        Args:
            cache_path: Path to the vehicle cache file
            vehicle_table: Vehicle data to save
        """
        try:
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(vehicle_table, f, ensure_ascii=False, indent=2)
        except OSError as e:
            _LOGGER.debug("Failed to write vehicle cache: %s", e)
    
    async def _ensure_vehicle_cache_loaded(self) -> None:
        """Ensure vehicle cache is loaded into memory from disk if it exists."""
        global _VEHICLE_CACHE, _VEHICLE_CACHE_LOADED
        
        if _VEHICLE_CACHE_LOADED:
            return
        
        cache_path = os.path.join(os.path.dirname(__file__), VEHICLE_CACHE_FILE)
        
        # Load from disk in executor
        data = await self.hass.async_add_executor_job(
            self._load_vehicle_cache_sync, cache_path
        )
        
        _VEHICLE_CACHE = data
        _VEHICLE_CACHE_LOADED = True
        
    @staticmethod
    def _get_vehicle_info(vehicle_number: str) -> dict[str, Any] | None:
        """Get vehicle information from in-memory cache.
        
        Args:
            vehicle_number: The wagon/vehicle number to look up
            
        Returns:
            Dict with vehicle information or None if not found
        """
        global _VEHICLE_CACHE
        
        if not vehicle_number or _VEHICLE_CACHE is None:
            return None
        
        return _VEHICLE_CACHE.get(vehicle_number)
    
    @staticmethod
    def _fetch_vehicle_table_sync() -> dict[str, dict[str, Any]]:
        """Synchronously fetch entire vehicle table from tram-info.de.
        
        This method is designed to run in an executor thread pool.
        
        Returns:
            Dict mapping vehicle numbers to their info, or empty dict on error
        """
        try:
            url = "https://www.tram-info.de/wagenp/rnv_a.php"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.5",
                "Accept-Encoding": "gzip, deflate",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
            }
            resp = requests.get(url, headers=headers, timeout=30)
            resp.raise_for_status()
            
            soup = BeautifulSoup(resp.text, "html.parser")
            
            vehicle_table = {}
            rows_processed = 0
            
            for row in soup.find_all("tr"):
                cells = row.find_all("td")
                if len(cells) < 8:
                    continue
                    
                values = [c.get_text(strip=True) for c in cells]
                
                vehicle_table[values[0]] = {
                    "type": values[2],
                    "design": values[3],
                    "year_built": values[4],
                    "manufacturer": values[5],
                    "paint_scheme": values[6],
                    "advertising": values[7],
                }
                rows_processed += 1
                    
            return vehicle_table
            
        except Exception as e:
            _LOGGER.warning("Failed to fetch vehicle table: %s", e)
            return {}
            
    async def _update_vehicle_table_cache(self) -> None:
        """Update the shared vehicle table cache file."""
        global _GLOBAL_VEHICLE_CACHE_LOCK, _VEHICLE_CACHE
        
        # Use lock to prevent multiple simultaneous requests
        async with _GLOBAL_VEHICLE_CACHE_LOCK:
            if not RNVBaseSensor._is_vehicle_table_expired():
                return

            try:
                # Use executor to run the blocking HTTP request in a thread pool
                vehicle_table = await self.hass.async_add_executor_job(
                    RNVBaseSensor._fetch_vehicle_table_sync
                )
                
                if vehicle_table:
                    # Update in-memory cache first
                    _VEHICLE_CACHE = vehicle_table
                    
                    cache_path = os.path.join(os.path.dirname(__file__), VEHICLE_CACHE_FILE)
                    
                    # Write cache to file using executor to avoid blocking
                    await self.hass.async_add_executor_job(
                        self._save_vehicle_cache_sync, cache_path, vehicle_table
                    )
                    
                    _LOGGER.debug("Vehicle table cache updated with %d entries", len(vehicle_table))
                else:
                    _LOGGER.debug("Failed to fetch vehicle table")
                    
            except Exception as e:
                _LOGGER.debug("Failed to update vehicle table cache: %s", e)
    
    def _unique_base_id(self) -> str:
        """Return a unique base ID for derived classes to amend."""
        dst_hash ="filter"+sha256(self._destination_label_filter.encode('utf-8')).hexdigest()[:8]
        return f"rnv_{self._station_id}{f'_{self._platform}' if self._platform else ''}{f'_{self._line}' if self._line else ''}{f'_{dst_hash}' if self._destination_label_filter else ''}"


class RNVNextDepartureSensor(RNVBaseSensor):
    """Sensor entity for the next RNV departure.

    Tracks and exposes the next upcoming departure for a specific station, platform, and line.
    """

    @property
    def name(self) -> str:
        """Return the name of the sensor."""
        return "Next Departure"

    @property
    def unique_id(self) -> str:
        """Return the unique ID for the next departure sensor."""
        return self._unique_base_id()+"_next"
        
    @property
    def state(self) -> str | None:
        """Return the ISO formatted departure time for the next upcoming departure."""
        return self._current_state_for_index(0)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra state attributes for the next departure sensor."""
        return self._current_attrs_for_index(0)


class RNVNextNextDepartureSensor(RNVBaseSensor):
    """Sensor entity for the second RNV departure.

    Tracks and exposes the second upcoming departure for a specific station, platform, and line.
    """

    @property
    def name(self) -> str:
        """Return the name of the sensor."""
        return "Second Departure"

    @property
    def unique_id(self) -> str:
        """Return the unique ID for the second departure sensor."""
        return self._unique_base_id()+"_second"

    @property
    def state(self) -> str | None:
        """Return the ISO formatted departure time for the second upcoming departure."""
        return self._current_state_for_index(1)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra state attributes for the second departure sensor."""
        return self._current_attrs_for_index(1)


class RNVNextNextNextDepartureSensor(RNVBaseSensor):
    """Sensor entity for the third RNV departure.

    Tracks and exposes the third upcoming departure for a specific station, platform, and line.
    """

    @property
    def name(self) -> str:
        """Return the name of the sensor."""
        return "Third Departure"

    @property
    def unique_id(self) -> str:
        """Return the unique ID for the third departure sensor."""
        return self._unique_base_id()+"_third"

    @property
    def state(self) -> str | None:
        """Return the ISO formatted departure time for the third upcoming departure."""
        return self._current_state_for_index(2)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra state attributes for the third departure sensor."""
        return self._current_attrs_for_index(2)

class RNVDepartureListSensor(RNVBaseSensor):
    """Sensor entity listing the upcoming RNV departures.

    The state is the number of listed departures. The departures themselves are
    in the ``departures`` attribute (e.g. for table cards), which is excluded
    from the recorder to keep the database small.
    """

    _attr_device_class = None
    _attr_icon = "mdi:format-list-bulleted"
    _unrecorded_attributes = frozenset({"departures"})

    def __init__(
        self,
        coordinator: RNVCoordinator,
        station_id: str,
        platform: str,
        line: str,
        destination_label_filter: str,
        list_size: int,
    ) -> None:
        """Initialize the departure list sensor."""
        super().__init__(
            coordinator,
            station_id,
            platform,
            line,
            destination_label_filter,
            departure_index=0,
        )
        self._list_size = list_size

    @property
    def name(self) -> str:
        """Return the name of the sensor."""
        return "Departures"

    @property
    def unique_id(self) -> str:
        """Return the unique ID for the departure list sensor."""
        return self._unique_base_id() + "_departures"

    @property
    def available(self) -> bool:
        """Return True if departure data is available."""
        return self._build_departures() is not None

    @property
    def state(self) -> int | None:
        """Return the number of listed departures."""
        departures = self._build_departures()
        if departures is None:
            return None
        return min(len(departures), self._list_size)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the station attributes and the list of upcoming departures."""
        departures = self._build_departures()
        if departures is None:
            return None
        return {
            **self._station_attributes(),
            "departures": [attrs for _, attrs in departures[: self._list_size]],
        }


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities):
    """Set up RNV departure sensors from a config entry.

    Adds sensor entities for each configured station, platform, and line.

    Args:
        hass: Home Assistant instance.
        entry: Config entry containing integration data and options.
        async_add_entities: Function to add entities to Home Assistant.
    """
    at_info = entry.data.get("at_info")
    tenantid = entry.data.get("tenantid")
    options = {
        "CLIENT_API_URL": CLIENT_API_URL,
        "OAUTH_URL": OAUTH_URL_TEMPLATE.format(tenantid=tenantid),
        "CLIENT_ID": entry.data.get("clientid"),
        "CLIENT_SECRET": entry.data.get("clientsecret"),
        "RESOURCE_ID": entry.data.get("resource"),
    }

    # MIGRATION: If options are empty but stations exist in data, migrate them
    if not entry.options.get("stations") and entry.data.get("stations"):
        hass.config_entries.async_update_entry(
            entry, options={"stations": entry.data["stations"]}
        )

    # Always read stations from options
    station_data = entry.options.get("stations", [])

    entities = []
    for station in station_data:
        station_id = station["id"]
        platform = station.get("platform", "")
        line = station.get("line", "")
        destination_label_filter = station.get("destination_label_filter", "") 
        # Optional departure list sensor (off for stations added before it existed)
        list_enabled = station.get(CONF_DEPARTURE_LIST, False)
        list_size = int(
            station.get(CONF_DEPARTURE_LIST_SIZE, DEFAULT_DEPARTURE_LIST_SIZE)
        )

        coordinator = RNVCoordinator(
            hass,
            options,
            at_info,
            station_id,
            platform,
            line,
            entry,
            destination_label_filter,
            min_departures=max(SINGLE_SENSOR_DEPARTURES, list_size)
            if list_enabled
            else SINGLE_SENSOR_DEPARTURES,
        )
        # Do not await coordinator.async_refresh() here; let it fetch in the background

        entities.append(
            RNVNextDepartureSensor(
                coordinator,
                station_id,
                platform,
                line,
                destination_label_filter, 
                departure_index=0,
            )
        )
        entities.append(
            RNVNextNextDepartureSensor(
                coordinator,
                station_id,
                platform,
                line,
                destination_label_filter,                 
                departure_index=1,
            )
        )
        entities.append(
            RNVNextNextNextDepartureSensor(
                coordinator,
                station_id,
                platform,
                line,
                destination_label_filter,             
                departure_index=2,
            )
        )
        if list_enabled:
            entities.append(
                RNVDepartureListSensor(
                    coordinator,
                    station_id,
                    platform,
                    line,
                    destination_label_filter,
                    list_size,
                )
            )


    async_add_entities(entities)
