"""Coordinator for RNV departures."""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    DEPARTURE_LOOKBACK_MINUTES,
    MAX_JOURNEYS_PER_PAGE,
    MAX_PAGES,
    QUERY_WINDOW_HOURS,
    RNV_DEPARTED_GRACE_SECONDS,
    SINGLE_SENSOR_DEPARTURES,
    UPDATE_INTERVAL_SECONDS,
)
from .data_hub_python_client.ClientFunctions import (
    ClientFunctions,
    ExpiredClientSecretError,
)

_LOGGER = logging.getLogger(__name__)


class RNVCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to fetch RNV departure data."""

    def __init__(
        self,
        hass: HomeAssistant,
        options: dict[str, Any],
        at_info: dict[str, Any],
        station_id: str,
        platform: str,
        line: str,
        config_entry,
        destination_label_filter: str = "",
        min_departures: int = SINGLE_SENSOR_DEPARTURES,
    ) -> None:
        """Initialize the coordinator."""
        self._client = ClientFunctions(options)
        self._at_info = at_info
        self._station_id = station_id
        self._platform = platform
        self._line = line
        try:
            self._destination_filter = (
                re.compile(destination_label_filter) if destination_label_filter else None
            )
        except re.error:
            self._destination_filter = None
        # Stop paging once this many matching upcoming departures were found
        self._min_departures = min_departures
        self._options = options
        self._config_entry = config_entry

        super().__init__(
            hass,
            logger=_LOGGER,
            name=f"RNV {station_id} {platform} {line}",
            update_interval=timedelta(seconds=UPDATE_INTERVAL_SECONDS),
            config_entry=config_entry,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from RNV API."""
        expires_on = int(self._at_info.get("expires_on", 0))
        now_ts = int(time.time())
        if now_ts >= expires_on:
            try:
                new_at_info = await self.hass.async_add_executor_job(
                    self._client.request_access_token
                )
            except ExpiredClientSecretError as err:
                self._config_entry.async_start_reauth(self.hass)
                raise ConfigEntryAuthFailed(
                    "RNV credentials are expired or invalid"
                ) from err
            except Exception as err:
                # Treat token retrieval errors as transient update failures
                # so the sensor preserves its previous state
                raise UpdateFailed(
                    f"Error requesting access token for RNV API: {err}"
                ) from err

            if new_at_info and "access_token" in new_at_info:
                self._at_info = new_at_info
            else:
                raise UpdateFailed("Token expired or authentication failed.")

        now_utc = datetime.now(UTC)
        start_time = now_utc - timedelta(minutes=DEPARTURE_LOOKBACK_MINUTES)
        # Far end time: paging stops as soon as enough departures were found.
        # (Omitting endTime makes the API use a short default window.)
        end_time = now_utc + timedelta(hours=QUERY_WINDOW_HOURS)

        # Platform and line are filtered client-side (in the sensors). The API's
        # platformIDs filter is not used: the API's response cache mixes up
        # filtered and unfiltered results for the same time window.
        return await self._fetch_journeys(start_time, end_time, now_utc)

    async def _fetch_journeys(
        self,
        start_time: datetime,
        end_time: datetime,
        now_utc: datetime,
    ) -> dict[str, Any]:
        """Fetch journeys page by page until enough upcoming departures are found.

        The API returns at most MAX_JOURNEYS_PER_PAGE journeys per request.
        Further pages are only requested while fewer than self._min_departures
        departures match this coordinator's platform, line and destination filter.
        """
        first_response: dict[str, Any] | None = None
        elements: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        cursor: str | None = None

        for page in range(MAX_PAGES):
            query = self._build_query(start_time, end_time, cursor)
            try:
                data = await self.hass.async_add_executor_job(
                    self._client.request_query_response, query, self._at_info
                )
            except Exception as err:
                if first_response is None:
                    # Surface as UpdateFailed so the entity keeps its previous
                    # state instead of becoming unknown.
                    raise UpdateFailed(f"Error fetching RNV data: {err}") from err
                _LOGGER.debug("Error fetching page %d, using earlier pages: %s", page, err)
                break

            if data is None:
                if first_response is None:
                    # Client logged the error; treat as transient failure so
                    # existing state is preserved.
                    raise UpdateFailed("No data returned from RNV API (transient error)")
                break

            journeys = self._journeys(data)
            if journeys is None:
                if first_response is None:
                    # Return as-is (e.g. GraphQL errors); sensors handle missing data
                    return data
                break

            if first_response is None:
                first_response = data
            page_elements = journeys.get("elements") or []
            for element in page_elements:
                # Skip journeys already returned by an earlier page
                journey_id = element.get("id")
                if journey_id is not None:
                    if journey_id in seen_ids:
                        continue
                    seen_ids.add(journey_id)
                elements.append(element)

            cursor = journeys.get("cursor")
            if (
                not cursor
                or len(page_elements) < MAX_JOURNEYS_PER_PAGE
                or self._count_upcoming(elements, now_utc) >= self._min_departures
            ):
                break

        self._journeys(first_response)["elements"] = elements
        return first_response

    def _build_query(
        self,
        start_time: datetime,
        end_time: datetime,
        cursor: str | None,
    ) -> str:
        """Build the GraphQL departures query for one page."""
        start = _iso_minutes(start_time)
        end = _iso_minutes(end_time)
        extra_args = f', after: "{cursor}"' if cursor else ""
        return f"""query {{
            station(id: "{self._station_id}") {{
                hafasID
                longName
                journeys(startTime: "{start}", endTime: "{end}", first: {MAX_JOURNEYS_PER_PAGE}{extra_args}) {{
                    totalCount
                    cursor
                    elements {{
                        ... on Journey {{
                            id
                            line {{
                                lineGroup {{
                                    label
                                }}
                            }}
                            loads(onlyHafasID: "{self._station_id}") {{
                                ratio
                                loadType
                            }}
                            cancelled
                            stops(onlyHafasID: "{self._station_id}") {{
                                plannedDeparture {{
                                    isoString
                                }}
                                realtimeDeparture {{
                                    isoString
                                }}
                                destinationLabel
                                pole {{
                                    platform {{
                                        label
                                    }}
                                }}
                            }}
                            nextStops: stops(startingHafasID: "{self._station_id}", first: 2) {{
                                station {{
                                    name
                                }}
                            }}
                            vehicles
                        }}
                    }}
                }}
            }}
        }}"""

    @staticmethod
    def _journeys(data: dict[str, Any] | None) -> dict[str, Any] | None:
        """Return the journeys object of a response, or None if missing."""
        try:
            journeys = data["data"]["station"]["journeys"]
        except (KeyError, TypeError):
            return None
        return journeys if isinstance(journeys, dict) else None

    def _count_upcoming(self, elements: list[dict[str, Any]], now_utc: datetime) -> int:
        """Count departures matching the configured filters that have not left yet.

        Mirrors the filtering done by the sensors in sensor.py.
        """
        earliest_allowed = now_utc - timedelta(seconds=RNV_DEPARTED_GRACE_SECONDS)
        count = 0
        for journey in elements:
            line = (journey.get("line") or {}).get("lineGroup", {}).get("label")
            if self._line and line != self._line:
                continue
            for stop in journey.get("stops") or []:
                destination = stop.get("destinationLabel") or ""
                if "$" in destination:
                    continue
                if self._destination_filter and not self._destination_filter.search(
                    destination
                ):
                    continue
                platform = (stop.get("pole") or {}).get("platform", {}).get("label")
                if self._platform and platform != self._platform:
                    continue
                dep_str = (stop.get("realtimeDeparture") or {}).get("isoString") or (
                    stop.get("plannedDeparture") or {}
                ).get("isoString")
                try:
                    dep_time = datetime.fromisoformat(dep_str)
                except (TypeError, ValueError):
                    continue
                if dep_time >= earliest_allowed:
                    count += 1
        return count


def _iso_minutes(value: datetime) -> str:
    """Format a UTC datetime as ISO string truncated to minutes, with Z suffix."""
    return value.replace(second=0, microsecond=0).isoformat().replace("+00:00", "Z")
