# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Tobias Krautkremer
"""Service actions of the fans, registered once when the integration loads (async_setup).

Registered in the fan platform, the actions only existed once that platform was set up. The
platforms start in parallel: after a restart the sensors could already be there, and an automation
triggered by them failed with "action inventer_e16.set_mode not found" (and raised a repair issue).
Registered here, the actions exist from the start; a call before the fan exists only finds no entity.
"""
import voluptuous as vol

from homeassistant.components.fan import DOMAIN as FAN_DOMAIN
from homeassistant.core import SupportsResponse, callback
from homeassistant.helpers import config_validation as cv, service

from . import client
from .const import DOMAIN
from .fan import DAYS, PROGRAM_PROFILES, SET_MODE_MODES, SPEEDS


@callback
def async_setup_services(hass):
    def register(name, schema, func, supports_response=SupportsResponse.NONE):
        service.async_register_platform_entity_service(
            hass, DOMAIN, name, entity_domain=FAN_DOMAIN, schema=schema, func=func,
            supports_response=supports_response)

    register(
        "set_mode",
        {
            vol.Required("mode"): vol.In(list(SET_MODE_MODES)),
            vol.Optional("speed", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=SPEEDS)),
            # Same range as the app: 15 min to 8 h
            vol.Optional("minutes"): vol.All(vol.Coerce(int), vol.Range(min=15, max=480)),
        },
        "async_set_mode",
    )
    register(
        "get_time_program",
        {vol.Optional("profile"): vol.In(list(PROGRAM_PROFILES))},
        "async_get_time_program",
        SupportsResponse.ONLY,
    )
    entry_fields = {
        vol.Required("profile"): vol.In(list(PROGRAM_PROFILES)),
        vol.Required("entry"): vol.All(vol.Coerce(int), vol.Range(min=0, max=client.PROGRAM_ENTRIES - 1)),
    }
    register(
        "set_time_program_entry",
        {
            **entry_fields,
            vol.Required("time"): cv.time,
            vol.Required("days"): vol.All(cv.ensure_list, [vol.In(DAYS)], vol.Length(min=1)),
            vol.Required("mode"): vol.In(list(SET_MODE_MODES)),
            vol.Optional("speed", default=1): vol.All(vol.Coerce(int), vol.Range(min=1, max=SPEEDS)),
        },
        "async_set_time_program_entry",
        SupportsResponse.OPTIONAL,
    )
    register("delete_time_program_entry", entry_fields, "async_delete_time_program_entry")
    register(
        "get_devices",
        {vol.Optional("refresh", default=False): cv.boolean},
        "async_get_devices",
        SupportsResponse.ONLY,
    )
    register(
        "set_device_zone",
        {
            # Address 0 is the controller itself
            vol.Required("address"): vol.All(vol.Coerce(int), vol.Range(min=1, max=client.MAX_DEVICES - 1)),
            vol.Required("zone"): vol.All(vol.Coerce(int), vol.Range(min=1, max=client.MAX_ZONES)),
        },
        "async_set_device_zone",
        SupportsResponse.OPTIONAL,
    )
