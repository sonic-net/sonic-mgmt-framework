#!/usr/bin/python3
###########################################################################
#
# Copyright 2019 Dell, Inc.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
###########################################################################

import base64
import re
import sys
from natsort import natsorted

from cli_client import ApiClient, Path
from rpipe_utils import pipestr
from scripts.render_cli import show_cli_output

_IFNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9._/-]{0,31}$")


def show_lldp_interface(path, template):
    resp = ApiClient().get(path, ignore404=False)
    if not resp.ok():
        print(resp.error_message())
        return 1
    if "openconfig-lldp:interfaces" in resp.content:
        data = resp.content["openconfig-lldp:interfaces"].get("interface", [])
    else:
        data = resp.content.get("openconfig-lldp:interface", [])
    # Server returns junk value for not found case!! Identify valid resp here
    neigh = data[0].get("neighbors", {}).get("neighbor", []) if data else None
    if neigh and "state" in neigh[0]:
        sorted_data = natsorted(data, key=lambda x: x["name"])
        show_cli_output(template, sorted_data)
    return 0


def _counters_row(name, container):
    container = container or {}
    return {
        "name": name,
        "frame-in": container.get("frame-in", 0),
        "frame-out": container.get("frame-out", 0),
        "frame-discard": container.get("frame-discard", 0),
        "tlv-unknown": container.get("tlv-unknown", 0),
        "tlv-accepted": container.get("tlv-accepted", 0),
        "aged-out": container.get("entries-aged-out", 0),
    }


def _oc_counters(resp):
    if not resp or not resp.ok() or not resp.content:
        return {}
    return resp.content.get("openconfig-lldp:counters") or {}


def _oc_interfaces(resp):
    if not resp or not resp.ok() or not resp.content:
        return []
    if "openconfig-lldp:interfaces" in resp.content:
        return resp.content["openconfig-lldp:interfaces"].get("interface", []) or []
    return resp.content.get("openconfig-lldp:interface", []) or []


def show_lldp_statistics(template, ifname=None):
    client = ApiClient()
    rows = []
    if ifname:
        path = Path(
            "/restconf/data/openconfig-lldp:lldp/interfaces/interface={name}/state/counters",
            name=ifname)
        counters = _oc_counters(client.get(path))
        if counters:
            rows.append(_counters_row(ifname, counters))
    else:
        iface_rows = []
        for iface in _oc_interfaces(client.get(Path("/restconf/data/openconfig-lldp:lldp/interfaces"))):
            name = iface.get("name") or (iface.get("state") or {}).get("name")
            counters = (iface.get("state") or {}).get("counters")
            if name and counters:
                iface_rows.append(_counters_row(name, counters))
        rows.extend(natsorted(iface_rows, key=lambda row: row["name"]))
        global_counters = _oc_counters(
            client.get(Path("/restconf/data/openconfig-lldp:lldp/state/counters")))
        if global_counters:
            rows.append(_counters_row("GLOBAL", global_counters))

    if not rows:
        if ifname:
            print("No LLDP statistics found for {}".format(ifname))
        else:
            print("No LLDP statistics found")
        return 0
    show_cli_output(template, rows)
    return 0


def _oc_config(resp):
    if not resp or not resp.ok() or not resp.content:
        return {}
    return resp.content.get("openconfig-lldp:config") or {}


def show_lldp_config(template):
    resp = ApiClient().get(Path("/restconf/data/openconfig-lldp:lldp/config"))
    if not resp.ok():
        print(resp.error_message())
        return 1
    cfg = _oc_config(resp)
    if not cfg:
        print("No LLDP configuration found")
        return 0
    selected = _global_custom_tlv_names()
    if selected:
        cfg["custom-tlv-names"] = selected
    show_cli_output(template, cfg)
    return 0


# OpenConfig has no leaf selecting a custom TLV for every port, so the global
# selection goes through the SONiC model of LLDP|GLOBAL.
_GLOBAL_CUSTOM_TLV_PATH = "/restconf/data/sonic-lldp:sonic-lldp/LLDP/GLOBAL/custom_tlv_names"


def _global_custom_tlv_names():
    resp = ApiClient().get(Path(_GLOBAL_CUSTOM_TLV_PATH))
    if not resp.ok() or not resp.content:
        return []
    return list(resp.content.get("sonic-lldp:custom_tlv_names") or [])


def _custom_tlv_advertised_on():
    """Map a custom TLV name to the ports that select it"""
    ports = {}
    resp = ApiClient().get(Path("/restconf/data/openconfig-lldp:lldp/interfaces"))
    for iface in natsorted(_oc_interfaces(resp), key=lambda x: x.get("name", "")):
        for name in (iface.get("config") or {}).get("custom-tlv-names") or []:
            ports.setdefault(name, []).append(iface.get("name"))
    return ports


def _hex_to_b64(value):
    if not value:
        return None
    cleaned = "".join(ch for ch in value if ch not in ":,- \t")
    if not cleaned:
        return None
    try:
        raw = bytes.fromhex(cleaned)
    except ValueError:
        return None
    return base64.b64encode(raw).decode("ascii")


def _oc_value_to_hex(value):
    """Show OpenConfig binary (JSON base64) as hex, matching Click CLI."""
    if not value:
        return ""
    text = str(value)
    cleaned = "".join(ch for ch in text if ch not in ":,- \t")
    try:
        if cleaned and len(cleaned) % 2 == 0:
            bytes.fromhex(cleaned)
            return cleaned.lower()
    except ValueError:
        pass
    try:
        return base64.b64decode(text).hex()
    except Exception:
        return text


def show_lldp_custom_tlvs(template):
    resp = ApiClient().get(Path("/restconf/data/openconfig-lldp:lldp/custom-tlvs"))
    if not resp.ok():
        print(resp.error_message())
        return 1
    content = resp.content or {}
    container = content.get("openconfig-lldp:custom-tlvs") or {}
    tlvs = container.get("tlv") or []
    global_names = _global_custom_tlv_names() if tlvs else []
    port_names = _custom_tlv_advertised_on() if tlvs else {}
    rows = []
    for tlv in tlvs:
        cfg = tlv.get("config") or tlv.get("state") or {}
        rows.append({
            "name": tlv.get("name") or cfg.get("name") or "",
            "type": cfg.get("type", 127),
            "oui": cfg.get("oui", ""),
            "oui-subtype": cfg.get("oui-subtype", ""),
            "value": _oc_value_to_hex(cfg.get("value", "")),
        })
        name = rows[-1]["name"]
        rows[-1]["advertised-on"] = ("all ports" if name in global_names
                                     else ", ".join(port_names.get(name, [])) or "-")
    if not rows:
        print("No LLDP custom TLVs configured")
        return 0
    show_cli_output(template, natsorted(rows, key=lambda row: row["name"]))
    return 0


def patch_management_interface(ifname):
    if not ifname or not _IFNAME_RE.match(ifname):
        print("Error: Invalid management interface name")
        return 1
    path = Path("/restconf/data/openconfig-lldp:lldp/config/management-interface")
    resp = ApiClient().patch(path, {"openconfig-lldp:management-interface": ifname})
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def delete_management_interface():
    path = Path("/restconf/data/openconfig-lldp:lldp/config/management-interface")
    resp = ApiClient().delete(path, ignore404=True)
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def patch_custom_tlv(name, oui, subtype, value=""):
    """Define a custom TLV, or overwrite the one with the same name"""
    config = {
        "name": name,
        "oui": oui,
        "oui-subtype": str(subtype),
        "type": 127,
    }
    encoded = _hex_to_b64(value)
    if value and not encoded:
        print("Error: Value must be a hex string")
        return 1
    if encoded:
        config["value"] = encoded
    client = ApiClient()
    # POST on the list creates the entry or merges into an existing one.
    resp = client.post(Path("/restconf/data/openconfig-lldp:lldp/custom-tlvs"),
                       {"openconfig-lldp:tlv": [{"name": name, "config": config}]})
    if resp.ok() and not encoded:
        # Drop the value left over from an earlier definition.
        resp = client.delete(Path(
            "/restconf/data/openconfig-lldp:lldp/custom-tlvs/tlv={name}/config/value", name=name))
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def _interface_custom_tlv_path(ifname):
    return Path("/restconf/data/openconfig-lldp:lldp/interfaces/interface={name}/config/custom-tlv-names",
                name=ifname)


def apply_global_custom_tlv(name):
    resp = ApiClient().patch(Path(_GLOBAL_CUSTOM_TLV_PATH), {"sonic-lldp:custom_tlv_names": [name]})
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def remove_global_custom_tlv(name):
    resp = ApiClient().delete(Path(_GLOBAL_CUSTOM_TLV_PATH + "={name}", name=name), ignore404=True)
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def apply_interface_custom_tlv(ifname, name):
    resp = ApiClient().patch(_interface_custom_tlv_path(ifname),
                             {"openconfig-lldp:custom-tlv-names": [name]})
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def remove_interface_custom_tlv(ifname, name):
    path = Path(_interface_custom_tlv_path(ifname).path + "={name}", name=name)
    resp = ApiClient().delete(path, ignore404=True)
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def delete_custom_tlv(name):
    path = Path("/restconf/data/openconfig-lldp:lldp/custom-tlvs/tlv={name}", name=name)
    resp = ApiClient().delete(path, ignore404=True)
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


_GLOBAL_CONFIG_PATH = "/restconf/data/openconfig-lldp:lldp/config"
_SUPPRESS_TLV_PREFIX = "openconfig-lldp-types:"
_SUPPRESS_TLV_IDENTITIES = {
    "management-address": _SUPPRESS_TLV_PREFIX + "MANAGEMENT_ADDRESS",
    "system-capabilities": _SUPPRESS_TLV_PREFIX + "SYSTEM_CAPABILITIES",
}


def _to_bool(value):
    return str(value).strip().lower() in ("true", "1", "yes")


def _patch_global_leaf(leaf, value):
    path = Path(_GLOBAL_CONFIG_PATH + "/" + leaf)
    resp = ApiClient().patch(path, {"openconfig-lldp:" + leaf: value})
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def _delete_global_leaf(leaf):
    resp = ApiClient().delete(Path(_GLOBAL_CONFIG_PATH + "/" + leaf), ignore404=True)
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def patch_global_enabled(enabled):
    return _patch_global_leaf("enabled", _to_bool(enabled))


def patch_global_hello_timer(seconds):
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        print("Error: Invalid hello-timer")
        return 1
    return _patch_global_leaf("hello-timer", seconds)


def patch_global_text(leaf, *words):
    # Free text such as the system description may be split into words by the shell.
    return _patch_global_leaf(leaf, " ".join(words))


def _current_suppressed_tlvs():
    resp = ApiClient().get(Path(_GLOBAL_CONFIG_PATH + "/suppress-tlv-advertisement"), ignore404=True)
    if not resp.ok() or not resp.content:
        return []
    return list(resp.content.get("openconfig-lldp:suppress-tlv-advertisement") or [])


def patch_suppress_tlv(tlv):
    """Suppress one TLV, keeping the TLVs that are already suppressed.

    The OpenConfig leaf-list is written as a whole, so the new list is merged
    with the current one before the PATCH.
    """
    identity = _SUPPRESS_TLV_IDENTITIES.get(tlv)
    if identity is None:
        print("Error: TLV must be one of: {}".format(", ".join(sorted(_SUPPRESS_TLV_IDENTITIES))))
        return 1
    current = _current_suppressed_tlvs()
    if identity not in current:
        current.append(identity)
    return _patch_global_leaf("suppress-tlv-advertisement", sorted(current))


def delete_suppress_tlv(tlv):
    """Advertise one TLV again, keeping the other suppressed TLVs"""
    identity = _SUPPRESS_TLV_IDENTITIES.get(tlv)
    if identity is None:
        print("Error: TLV must be one of: {}".format(", ".join(sorted(_SUPPRESS_TLV_IDENTITIES))))
        return 1
    remaining = [item for item in _current_suppressed_tlvs() if item != identity]
    if remaining:
        return _patch_global_leaf("suppress-tlv-advertisement", remaining)
    return _delete_global_leaf("suppress-tlv-advertisement")


def _interface_enabled_path(ifname):
    return Path("/restconf/data/openconfig-lldp:lldp/interfaces/interface={name}/config/enabled", name=ifname)


def patch_interface_enabled(ifname, enabled):
    resp = ApiClient().patch(_interface_enabled_path(ifname),
                             {"openconfig-lldp:enabled": _to_bool(enabled)})
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


def delete_interface_enabled(ifname):
    resp = ApiClient().delete(_interface_enabled_path(ifname), ignore404=True)
    if not resp.ok():
        print(resp.error_message())
        return 1
    return 0


class Handlers:
    @staticmethod
    def get_openconfig_lldp_lldp_interfaces(template, *args):
        allif_path = Path("/restconf/data/openconfig-lldp:lldp/interfaces")
        return show_lldp_interface(allif_path, template)

    @staticmethod
    def get_openconfig_lldp_lldp_interfaces_interface(template, ifname, *args):
        oneif_path = Path("/restconf/data/openconfig-lldp:lldp/interfaces/interface={name}", name=ifname)
        return show_lldp_interface(oneif_path, template)

    @staticmethod
    def get_openconfig_lldp_lldp_statistics(template, *args):
        return show_lldp_statistics(template)

    @staticmethod
    def get_openconfig_lldp_lldp_interface_statistics(template, ifname, *args):
        return show_lldp_statistics(template, ifname)

    @staticmethod
    def get_openconfig_lldp_lldp_config(template, *args):
        return show_lldp_config(template)

    @staticmethod
    def get_openconfig_lldp_lldp_custom_tlvs(template, *args):
        return show_lldp_custom_tlvs(template)

    @staticmethod
    def patch_openconfig_lldp_management_interface(ifname, *args):
        return patch_management_interface(ifname)

    @staticmethod
    def delete_openconfig_lldp_management_interface(*args):
        return delete_management_interface()

    @staticmethod
    def patch_openconfig_lldp_custom_tlv(name, oui, subtype, value="", *args):
        return patch_custom_tlv(name, oui, subtype, value)

    @staticmethod
    def delete_openconfig_lldp_custom_tlv(name, *args):
        return delete_custom_tlv(name)

    @staticmethod
    def patch_sonic_lldp_global_custom_tlv(name, *args):
        return apply_global_custom_tlv(name)

    @staticmethod
    def delete_sonic_lldp_global_custom_tlv(name, *args):
        return remove_global_custom_tlv(name)

    @staticmethod
    def patch_openconfig_lldp_lldp_interface_config_custom_tlv(ifname, name, *args):
        return apply_interface_custom_tlv(ifname, name)

    @staticmethod
    def delete_openconfig_lldp_lldp_interface_config_custom_tlv(ifname, name, *args):
        return remove_interface_custom_tlv(ifname, name)

    @staticmethod
    def patch_openconfig_lldp_lldp_config_enabled(enabled, *args):
        return patch_global_enabled(enabled)

    @staticmethod
    def patch_openconfig_lldp_lldp_config_hello_timer(seconds, *args):
        return patch_global_hello_timer(seconds)

    @staticmethod
    def delete_openconfig_lldp_lldp_config_hello_timer(*args):
        return _delete_global_leaf("hello-timer")

    @staticmethod
    def patch_openconfig_lldp_lldp_config_system_name(*words):
        return patch_global_text("system-name", *words)

    @staticmethod
    def delete_openconfig_lldp_lldp_config_system_name(*args):
        return _delete_global_leaf("system-name")

    @staticmethod
    def patch_openconfig_lldp_lldp_config_system_description(*words):
        return patch_global_text("system-description", *words)

    @staticmethod
    def delete_openconfig_lldp_lldp_config_system_description(*args):
        return _delete_global_leaf("system-description")

    @staticmethod
    def patch_openconfig_lldp_lldp_config_suppress_tlv(tlv, *args):
        return patch_suppress_tlv(tlv)

    @staticmethod
    def delete_openconfig_lldp_lldp_config_suppress_tlv(tlv, *args):
        return delete_suppress_tlv(tlv)

    @staticmethod
    def patch_openconfig_lldp_lldp_interface_config_enabled(ifname, enabled, *args):
        return patch_interface_enabled(ifname, enabled)

    @staticmethod
    def delete_openconfig_lldp_lldp_interface_config_enabled(ifname, *args):
        return delete_interface_enabled(ifname)


def run(func, args):
    return getattr(Handlers, func)(*args)


if __name__ == '__main__':
    pipestr().write(sys.argv)
    func = sys.argv[1]
    run(func, sys.argv[2:])
