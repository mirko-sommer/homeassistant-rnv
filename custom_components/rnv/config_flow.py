"""Config flow for the RNV Public Transport integration."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

from .const import (
    CLIENT_API_URL,
    CONF_DEPARTURE_LIST,
    CONF_DEPARTURE_LIST_SIZE,
    DEFAULT_DEPARTURE_LIST_SIZE,
    DOMAIN,
    MAX_DEPARTURE_LIST_SIZE,
    OAUTH_URL_TEMPLATE,
)
from .data_hub_python_client.ClientFunctions import ClientFunctions
from .station_data import StationDataHelper

_LOGGER = logging.getLogger(__name__)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required("tenantid"): str,
        vol.Required("clientid"): str,
        vol.Required("clientsecret"): str,
        vol.Required("resource"): str,
    }
)

prefixes_by_field: dict[str, tuple[str, ...]] = {
    "tenantid": ("tenantID=",),
    "clientid": ("clientID=",),
    "clientsecret": ("clientSecret=",),
    "resource": ("resource=",),
}


def build_auth_schema(initial_data: dict[str, Any] | None = None) -> vol.Schema:
    """Build the auth form schema, optionally prefilled with existing values."""
    initial_data = initial_data or {}
    return vol.Schema(
        {
            vol.Required("tenantid", default=initial_data.get("tenantid", "")): str,
            vol.Required("clientid", default=initial_data.get("clientid", "")): str,
            vol.Required("clientsecret", default=initial_data.get("clientsecret", "")): str,
            vol.Required("resource", default=initial_data.get("resource", "")): str,
        }
    )


STEP_USER_DATA_SCHEMA = build_auth_schema()

class InvalidCredentialFormat(HomeAssistantError):
    """Error raised when a credential contains unexpected formatting."""


def sanitize_credential(field: str, value: str) -> str:
    """Ensure credentials do not contain whitespace noise or known prefixes."""
    cleaned = value.strip()
    if not cleaned or cleaned != value:
        raise InvalidCredentialFormat

    for prefix in prefixes_by_field.get(field, ()):
        if cleaned.lower().startswith(prefix.lower()):
            raise InvalidCredentialFormat

    return cleaned


class RnvHub:
    """Placeholder for OAuth2 Authentication."""

    def __init__(
        self,
        hass: HomeAssistant,
        tenantid: str,
        clientid: str,
        clientsecret: str,
        resource: str,
    ) -> None:
        """Initialize RnvHub with authentication parameters.

        Args:
            hass: Home Assistant instance.
            tenantid: Tenant ID for OAuth2.
            clientid: Client ID for OAuth2.
            clientsecret: Client secret for OAuth2.
            resource: Resource identifier for OAuth2.
        """
        self.hass = hass
        self.tenantid = tenantid
        self.clientid = clientid
        self.clientsecret = clientsecret
        self.resource = resource
        self.options = {
            "CLIENT_API_URL": CLIENT_API_URL,
            "OAUTH_URL": OAUTH_URL_TEMPLATE.format(tenantid=tenantid),
            "CLIENT_ID": self.clientid,
            "CLIENT_SECRET": self.clientsecret,
            "RESOURCE_ID": self.resource,
        }
        self.at_info = None
        self._reauth_entry = None  # Initialize _reauth_entry to avoid attribute error
        self._entry_data = None  # Initialize _entry_data to avoid attribute error

    async def authenticate(self) -> dict[str, Any] | None:
        """Authenticate with the RNV API and retrieve an access token.

        Returns:
            A dictionary containing authentication information if successful, or None if authentication fails.

        Logs an error if no access token is received or if an exception occurs during authentication.
        """
        cf = ClientFunctions(self.options)
        try:
            at_info = await self.hass.async_add_executor_job(cf.request_access_token)
            if not at_info or "access_token" not in at_info:
                _LOGGER.error("No access token received")
                return None
            self.at_info = at_info
        except HomeAssistantError as err:
            _LOGGER.error("Authentication failed: %s", err)
            return None
        except Exception as err:
            if type(err).__name__ == "ExpiredClientSecretError":
                _LOGGER.error("Authentication failed: %s", err)
                return None
            raise
        else:
            return at_info

    def token_expired(self) -> bool:
        """Return True if the access token is expired or not available.

        Returns:
            bool: True if the token is expired or missing, False otherwise.
        """
        if not self.at_info:
            return True
        expires_on = int(self.at_info.get("expires_on", 0))
        now = int(time.time())
        return now >= expires_on

    async def get_access_token(self) -> str | None:
        """Retrieve the current access token, refreshing it if expired.

        Returns:
            The access token as a string if available, otherwise None.
        """
        if self.token_expired():
            await self.authenticate()
        if self.at_info:
            return self.at_info.get("access_token")
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the user step of the config flow.

        This method processes user input for authentication, validates it,
        and creates or updates the config entry accordingly.

        Args:
            user_input: Optional dictionary containing user-provided configuration data.

        Returns:
            A ConfigFlowResult indicating the next step or entry creation.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            sanitized: dict[str, Any] = {}
            for key, raw_value in user_input.items():
                try:
                    sanitized[key] = sanitize_credential(key, raw_value)
                except InvalidCredentialFormat:
                    errors[key] = "invalid_format"

            try:
                if not errors:
                    info = await validate_input(self.hass, sanitized)
            except CannotConnect:
                errors["base"] = "cannot_connect"
            except InvalidAuth:
                errors["base"] = "invalid_auth"
            except Exception:
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"
            else:
                if hasattr(self, "_reauth_entry"):
                    self.hass.config_entries.async_update_entry(
                        self._reauth_entry,
                        data=sanitized | {"at_info": info["at_info"]},
                    )
                    await self.hass.config_entries.async_reload(
                        self._reauth_entry.entry_id
                    )
                    return self.async_abort(reason="reauth_successful")

                return self.async_create_entry(
                    title=info["title"], data=sanitized | {"at_info": info["at_info"]}
                )

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual reconfiguration of the stored auth data."""
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()

        if user_input is not None:
            sanitized: dict[str, Any] = {}
            for key, raw_value in user_input.items():
                try:
                    sanitized[key] = sanitize_credential(key, raw_value)
                except InvalidCredentialFormat:
                    errors[key] = "invalid_format"

            if not errors:
                try:
                    info = await validate_input(self.hass, sanitized)
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except InvalidAuth:
                    errors["base"] = "invalid_auth"
                except Exception:
                    _LOGGER.exception("Unexpected exception")
                    errors["base"] = "unknown"
                else:
                    return self.async_update_reload_and_abort(
                        reconfigure_entry,
                        data_updates=sanitized | {"at_info": info["at_info"]},
                    )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=build_auth_schema(reconfigure_entry.data),
            errors=errors,
        )


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Validate user input and authenticate with the RNV API.

    Args:
        hass: Home Assistant instance.
        data: Dictionary containing authentication parameters.

    Returns:
        Dictionary with integration title, authentication info, and input parameters.

    Raises:
        InvalidAuth: If authentication fails.
    """
    hub = RnvHub(
        hass, data["tenantid"], data["clientid"], data["clientsecret"], data["resource"]
    )
    at_info = await hub.authenticate()
    if at_info is None:
        raise InvalidAuth

    return {
        "title": "RNV Public Transport",
        "at_info": at_info,
        "tenantid": data["tenantid"],
        "clientid": data["clientid"],
        "clientsecret": data["clientsecret"],
        "resource": data["resource"],
    }


class ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for RNV Public Transport."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step of the config flow for user input.

        Args:
            user_input: Optional dictionary containing user-provided configuration data.

        Returns:
            A ConfigFlowResult indicating the next step or entry creation.
        """
        errors: dict[str, str] = {}

        if user_input is not None:
            sanitized: dict[str, Any] = {}
            for key, raw_value in user_input.items():
                try:
                    sanitized[key] = sanitize_credential(key, raw_value)
                except InvalidCredentialFormat:
                    errors[key] = "invalid_format"

            if not errors:
                try:
                    info = await validate_input(self.hass, sanitized)
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except InvalidAuth:
                    errors["base"] = "invalid_auth"
                except Exception:  # pylint: disable=broad-except
                    _LOGGER.exception("Unexpected exception")
                    errors["base"] = "unknown"
                else:
                    return self.async_create_entry(
                        title=info["title"],
                        data=sanitized | {"at_info": info["at_info"]},
                    )

        return self.async_show_form(
            step_id="user", data_schema=STEP_USER_DATA_SCHEMA, errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual reconfiguration of the stored auth data."""
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()

        if user_input is not None:
            sanitized: dict[str, Any] = {}
            for key, raw_value in user_input.items():
                try:
                    sanitized[key] = sanitize_credential(key, raw_value)
                except InvalidCredentialFormat:
                    errors[key] = "invalid_format"

            if not errors:
                try:
                    info = await validate_input(self.hass, sanitized)
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except InvalidAuth:
                    errors["base"] = "invalid_auth_reconfigure"
                except Exception:
                    _LOGGER.exception("Unexpected exception")
                    errors["base"] = "unknown"
                else:
                    self.hass.config_entries.async_update_entry(
                        reconfigure_entry,
                        data=sanitized | {"at_info": info["at_info"]},
                    )
                    await self.hass.config_entries.async_reload(reconfigure_entry.entry_id)
                    return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=build_auth_schema(reconfigure_entry.data),
            errors=errors,
        )

    async def async_step_reauth(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle re-authentication for an existing config entry."""
        errors: dict[str, str] = {}
        reauth_entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])

        if not hasattr(self, "_reauth_started"):
            self._reauth_started = True
            self._reauth_entry = reauth_entry
            return self.async_show_form(
                step_id="reauth",
                data_schema=build_auth_schema(reauth_entry.data),
                errors=errors,
            )

        if user_input is not None:
            sanitized: dict[str, Any] = {}
            for key, raw_value in user_input.items():
                try:
                    sanitized[key] = sanitize_credential(key, raw_value)
                except InvalidCredentialFormat:
                    errors[key] = "invalid_format"

            if not errors:
                try:
                    info = await validate_input(self.hass, sanitized)
                except CannotConnect:
                    errors["base"] = "cannot_connect"
                except InvalidAuth:
                    errors["base"] = "invalid_auth"
                except Exception:
                    _LOGGER.exception("Unexpected exception")
                    errors["base"] = "unknown"
                else:
                    self.hass.config_entries.async_update_entry(
                        reauth_entry,
                        data=sanitized | {"at_info": info["at_info"]},
                    )
                    await self.hass.config_entries.async_reload(reauth_entry.entry_id)
                    return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth",
            data_schema=build_auth_schema(reauth_entry.data),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Return the options flow handler for the RNV integration.

        Args:
            config_entry: The configuration entry for which to get the options flow.

        Returns:
            An instance of RnvOptionsFlowHandler.
        """
        return RnvOptionsFlowHandler(config_entry)


class CannotConnect(HomeAssistantError):
    """Error to indicate we cannot connect."""


class InvalidAuth(HomeAssistantError):
    """Error to indicate there is invalid auth."""


class RnvOptionsFlowHandler(OptionsFlow):
    """Options flow handler for the RNV Public Transport integration.

    Manages adding and removing stations for the integration via the options flow.
    """

    def __init__(self, config_entry) -> None:
        """Initialize the RnvOptionsFlowHandler.

        Args:
            config_entry: The configuration entry for the RNV integration.
        """
        self.stations = list(config_entry.options.get("stations", []))
        self.hass = None  # wird in async_step_init gesetzt
        # Station from the add_station step, completed in the departure_list step
        self._pending_station: dict[str, Any] | None = None

    async def async_step_init(self, user_input=None):
        """Initialize the options flow.

        Args:
            user_input: Optional user input from the options flow.

        Returns:
            The result of the next step in the options flow.
        """
        self.hass = self.hass or self._config_entry.hass
        return await self.async_step_menu()

    async def async_step_menu(self, user_input=None):
        """Handle the menu step in the options flow.

        Presents actions to add, remove, or finish editing stations.

        Args:
            user_input: Optional user input from the options flow.

        Returns:
            The result of the next step in the options flow.
        """
        if user_input is not None:
            action = user_input["action"]
            if action == "add":
                return await self.async_step_add_station()
            if action == "remove":
                return await self.async_step_remove_station()
            if action == "finish":
                return self.async_create_entry(
                    title="RNV Stations", data={"stations": self.stations}
                )

        return self.async_show_form(
            step_id="menu",
            data_schema=vol.Schema(
                {
                    vol.Required("action"): vol.In(
                        {
                            "add": "➕",
                            "remove": "🗑️",
                            "finish": "✅",
                        }
                    )
                }
            ),
        )

    async def async_step_add_station(self, user_input=None):
        """Handle the step to add a new station in the options flow.

        Args:
            user_input: Optional user input containing station details.

        Returns:
            The result of the next step in the options flow.
        """
        errors = {}
        
        # Load station data for dropdown
        available_stations = await StationDataHelper.load_station_data(self.hass)
        
        if user_input is not None:
            # Get station ID from dropdown selection
            station_id = user_input.get("station_selection", "")
            
            if not station_id:
                errors["base"] = "no_station_selected"
            else:
                new_station = {
                    "id": station_id,
                    "platform": user_input.get("platform", ""),
                    "line": user_input.get("line", ""),
                    "destination_label_filter": user_input.get("destination_label_filter", ""),
                }
                
                # Prevent duplicates
                for s in self.stations:
                    if (
                        s["id"] == new_station["id"]
                        and s.get("platform", "") == new_station["platform"]
                        and s.get("line", "") == new_station["line"]
                        and s.get("destination_label_filter", "") == new_station["destination_label_filter"]
                    ):
                        errors["base"] = "duplicate_station"
                        break

                # Check if regex is compilable, so we don't crash later.     
                try:
                    re.compile(new_station["destination_label_filter"])
                except re.error:
                    errors["base"] = "destination_label_filter_no_valid_regex"
                    
                if not errors:
                    self._pending_station = new_station
                    return await self.async_step_departure_list()

        return self.async_show_form(
            step_id="add_station",
            data_schema=vol.Schema(
                {
                    vol.Required("station_selection"): vol.In(available_stations),
                    vol.Optional("platform", default=""): str,
                    vol.Optional("line", default=""): str,
                    vol.Optional("destination_label_filter", default=""): str,
            }
            ),
            errors=errors,
        )

    async def async_step_departure_list(self, user_input=None):
        """Handle the step to configure the optional departure list sensor.

        Shown after a station was selected in the add_station step.

        Args:
            user_input: Optional user input with the departure list settings.

        Returns:
            The result of the next step in the options flow.
        """
        if self._pending_station is None:
            return await self.async_step_menu()

        if user_input is not None:
            station = self._pending_station
            station[CONF_DEPARTURE_LIST] = user_input.get(CONF_DEPARTURE_LIST, False)
            station[CONF_DEPARTURE_LIST_SIZE] = user_input.get(
                CONF_DEPARTURE_LIST_SIZE, DEFAULT_DEPARTURE_LIST_SIZE
            )
            self.stations.append(station)
            self._pending_station = None
            return await self.async_step_menu()

        return self.async_show_form(
            step_id="departure_list",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_DEPARTURE_LIST, default=False): bool,
                    vol.Optional(
                        CONF_DEPARTURE_LIST_SIZE, default=DEFAULT_DEPARTURE_LIST_SIZE
                    ): vol.All(
                        vol.Coerce(int), vol.Range(min=1, max=MAX_DEPARTURE_LIST_SIZE)
                    ),
                }
            ),
        )

    async def async_step_remove_station(self, user_input=None):
        """Handle the step to remove a station from the options flow.

        Args:
            user_input: Optional user input specifying which station to remove.

        Returns:
            The result of the next step in the options flow.
        """
        if not self.stations:
            return await self.async_step_menu()

        stations_dict = {}
        for idx, s in enumerate(self.stations):
            station_name = await StationDataHelper.get_station_name(self.hass, s['id'])
            additional_info = [v for v in (s.get('platform'), s.get('line'), s.get('destination_label_filter')) if v]
            
            if additional_info:
                display_name = f"{station_name} (ID: {s['id']}) - {', '.join(additional_info)}"
            else:
                display_name = f"{station_name} (ID: {s['id']})"
            
            stations_dict[str(idx)] = display_name

        if user_input is not None:
            idx_to_remove = user_input["station_to_remove"]
            if idx_to_remove in stations_dict:
                station_to_remove = self.stations[int(idx_to_remove)]
                await self._remove_devices_for_station(station_to_remove["id"])

                self.stations.pop(int(idx_to_remove))
            return await self.async_step_menu()

        return self.async_show_form(
            step_id="remove_station",
            data_schema=vol.Schema(
                {
                    vol.Required("station_to_remove"): vol.In(stations_dict),
                }
            ),
        )

    async def _remove_devices_for_station(self, station_id):
        device_registry = dr.async_get(self.hass)
        for device_entry in list(device_registry.devices.values()):
            if self.config_entry.entry_id in device_entry.config_entries:
                for identifier in device_entry.identifiers:
                    if identifier[0] == station_id:
                        device_registry.async_remove_device(device_entry.id)
                        break
