# /// script
# requires-python = ">=3.10"
# dependencies = []
# [tool.orcaslicer.plugin]
# name = "Kobra S1 ACE Pro Integration"
# version = "0.9.2"
# description = "Local integration of the Anycubic Kobra S1 (Rinkhals) and ACE Pro with OrcaSlicer's own buttons: filament sync and the Device tab. English and Polish."
# author = "248kackir"
# ///

"""Kobra S1 ACE Pro Integration for OrcaSlicer 2.5.5.

A local Rinkhals/Moonraker printer agent. It adds no pages: it makes OrcaSlicer's own filament-sync button
and Device tab work with the Kobra S1 and ACE Pro. No Spoolman, upload bridge or cloud service is used.
"""
import contextlib
import functools
import unicodedata
import http.client
import json
import os
import re
import socket
import struct
import threading
import time
import urllib.parse
import uuid
import zipfile
import zlib

import orca

KOBRA_EDITION_VERSION = "0.9.2"
KOBRA_AGENT_ID = "kobra_s1_rinkhals_local"
KOBRA_AGENT_NAME = "Anycubic Kobra S1 (Rinkhals)"
KOBRA_PORT = 7125
KOBRA_HTTP_TIMEOUT = 5
KOBRA_MAX_NOZZLE = 320
KOBRA_MAX_BED = 120
KOBRA_MAX_DRY = 55  # ACE Pro, °C
KOBRA_SYNC_WATCH_SECONDS = 300
KOBRA_MARK_TRAYS = 64  # see _kobra_synced_trays
KOBRA_REPEAT_SECONDS = 10  # an unchanged status is repeated this often; Orca gives a silent printer up after 30 s
KOBRA_ANSWER_SECONDS = 8  # after a command every status is sent, because Orca ignores readings for its first 3 s
KOBRA_SPEEDS = {1: 50, 2: 100, 3: 124, 4: 166}  # Orca's Silent / Standard / Sport / Ludicrous, in percent
KOBRA_SIDE_FANS = {2: "box_fan", 3: "air_filter_fan"}  # Orca's auxiliary (P2) and exhaust (P3) fan
KOBRA_LIGHT = "chamber_light"  # Moonraker power device
KOBRA_PAUSE_SECONDS = 8  # how long to wait for the reason of a pause
KOBRA_ERROR_SECONDS = 5  # how often the printer's console is checked for errors
KOBRA_JOURNAL_SECONDS = 24 * 3600  # errors older than this leave the HMS page
KOBRA_JOURNAL_SIZE = 20
KOBRA_READY_STATUS = (1, 2)
# Error codes of the Kobra's firmware: (importance on Orca's HMS page: 1 fatal, 2 serious, 3 common; text).
KOBRA_ERRORS = {
    "10010505": (3, "The printer is still busy with another task. Try again in a moment."),
    "10010506": (3, "The printer is shutting down."),
    "10011499": (2, "The nozzle's pressure sensor failed while homing Z. Clean the nozzle and the bed."),
    "10011500": (2, "Homing failed. Check that nothing blocks the toolhead or the bed."),
    "10011501": (2, "Extrusion error."),
    "10011502": (2, "Bed levelling failed. Clean the nozzle and the plate, then try again."),
    "10011503": (2, "The levelling sensor triggered too early."),
    "10011504": (2, "The levelling sensor is not calibrated."),
    "10011505": (2, "The levelling sensor did not trigger."),
    "10011506": (2, "The levelling sensor may be damaged."),
    "10011507": (1, "Nozzle temperature sensor error. Turn the printer off and check the sensor's cable."),
    "10011508": (1, "Bed temperature sensor error. Turn the printer off and check the sensor's cable."),
    "10011509": (3, "The print record does not exist."),
    "10011510": (3, "The G-code file does not exist on the printer."),
    "10011511": (1, "The nozzle does not heat up correctly. Check the hotend and its cables."),
    "10011512": (1, "The bed does not heat up correctly."),
    "10011600": (3, "Home the axes first."),
    "10011601": (3, "The move would leave the print area."),
    "10011602": (3, "Home the X and Y axes first."),
    "10011700": (3, "Invalid ACE slot number."),
    "10011701": (3, "Invalid ACE number."),
    "10011702": (2, "The ACE was not found. Check its cable."),
    "10011703": (2, "The printer detects unknown filament in the toolhead. Unload it; if there is none, check the toolhead's filament sensor."),
    "10011704": (3, "Invalid drying temperature."),
    "10011705": (3, "Invalid drying time."),
    "10011706": (3, "Invalid ACE fan speed."),
    "10011707": (3, "Invalid filament type for the ACE."),
    "10011708": (2, "The ACE did not answer in time."),
    "10011709": (3, "This spool's data cannot be edited."),
    "10011710": (2, "Feeding the filament took too long. Check the spool and the tube from the ACE to the toolhead."),
    "10011711": (2, "Retracting the filament took too long. Check the spool and the tube from the ACE to the toolhead."),
    "10011712": (2, "The ACE was not ready in time."),
    "10011713": (2, "The ACE did not finish its task in time."),
    "10011714": (2, "No communication with the ACE. Check its cable."),
    "10011715": (3, "Heat the nozzle first."),
    "10011716": (2, "There is no filament in the toolhead."),
    "10011717": (2, "The ACE slot is empty."),
    "10011718": (2, "The filament is stuck. Check the nozzle, the extruder and the spool."),
    "10011719": (2, "The filament is tangled. Check the spool and the tube from the ACE to the toolhead."),
    "10011720": (2, "The filament has run out."),
    "10011721": (2, "The ACE's feeder gear is stuck."),
    "10011722": (2, "The ACE is disconnected. Check its cable."),
    "10011723": (2, "The ACE does not hold enough filaments for this print."),
    "10011801": (1, "Motor wiring error. Turn the printer off and check the motor cables."),
}
KOBRA_LOCK = threading.RLock()
KOBRA_RUNTIME = {"agent": None, "polish": False, "language": "en", "mappings": {}, "queued_jobs": {}}
KOBRA_OK = 0
KOBRA_ERR_INVALID_HANDLE = -1
KOBRA_ERR_INVALID_RESULT = -19
KOBRA_ERR_CONNECT = -6010
KOBRA_ERR_UNSUPPORTED = -7010


def _t(text):
    """The text in OrcaSlicer's language: Polish, or English for every other language."""
    return KOBRA_POLISH.get(text, text) if KOBRA_RUNTIME["polish"] else text


def _kobra_read_language():
    """Orca tells its language on the UI thread only, so it is read when Orca calls the plugin there."""
    if threading.current_thread() is threading.main_thread():
        try:
            KOBRA_RUNTIME["language"] = str(orca.host.app_info()["language"])
            KOBRA_RUNTIME["polish"] = KOBRA_RUNTIME["language"].lower().startswith("pl")
        except Exception as exc:
            _kobra_log("Orca's language is unknown: %s" % exc)


def _kobra_log(message):
    try:
        print("[Kobra S1 ACE Pro Integration] " + str(message))
    except Exception:
        pass


def _kobra_host(value):
    value = str(value or "").strip().strip('"')
    if not value:
        return ""
    if "://" in value:
        value = value.split("://", 1)[1]
    value = value.split("/", 1)[0]
    if value.startswith("[") and "]" in value:
        return value[1:value.index("]")]
    if value.count(":") == 1:
        host, port = value.rsplit(":", 1)
        if port.isdigit():
            return host
    return value


def _kobra_int(value, default=0):
    try:
        if isinstance(value, bool):
            return default
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _kobra_num(value, default=0.0):
    try:
        if isinstance(value, bool):
            return default
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _kobra_http(host, method, path, query=None, body=None, headers=None, timeout=KOBRA_HTTP_TIMEOUT):
    if not host:
        raise RuntimeError(_t("No printer address was given."))
    if query:
        path += ("&" if "?" in path else "?") + urllib.parse.urlencode(query)
    conn = http.client.HTTPConnection(host, KOBRA_PORT, timeout=timeout)
    try:
        conn.request(method, path, body=body, headers={"Connection": "close", **(headers or {})})
        response = conn.getresponse()
        raw = response.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise RuntimeError(_t("The printer's answer is over the 8 MB limit."))
        if response.status not in (200, 201):
            detail = raw.decode("utf-8", "replace")[:500]
            raise RuntimeError("Moonraker HTTP %s: %s" % (response.status, detail))
        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(_t("Moonraker returned invalid JSON: %s") % exc)
        if isinstance(payload, dict) and "result" in payload:
            return payload["result"]
        return payload
    finally:
        conn.close()


def _kobra_post(host, path, data, timeout=15):
    return _kobra_http(host, "POST", path, body=json.dumps(data), headers={"Content-Type": "application/json"}, timeout=timeout)


def _kobra_server_info(host):
    info = _kobra_http(host, "GET", "/server/info")
    if "kobra" not in ((info or {}).get("components") or []):
        raise RuntimeError(_t("Rinkhals' Moonraker does not answer at this address."))
    return info


def _kobra_print_state(host):
    status = (_kobra_http(host, "GET", "/printer/objects/query", query={"print_stats": "state"}) or {}).get("status") or {}
    return str((status.get("print_stats") or {}).get("state") or "").lower()


def _first(value, fallback=""):
    if isinstance(value, (list, tuple)):
        return value[0] if value else fallback
    return value if value is not None else fallback


def _hex_colour(value):
    text = str(value or "").strip().lstrip("#")
    if len(text) == 6 and all(c in "0123456789abcdefABCDEF" for c in text):
        return text.upper() + "FF"
    if len(text) == 8 and all(c in "0123456789abcdefABCDEF" for c in text):
        return text.upper()
    return "FFFFFFFF"


# OrcaSlicer release builds keep built-in vendor presets in binary .opc caches,
# not in individual JSON files. Read the cache so the native AMS matcher receives
# the real filament_id instead of an empty value (which makes Orca fall back to Generic).
_KOBRA_OPC_MAGIC = 0x4F52435A  # "ORCZ"
_KOBRA_OPC_VERSION = 2
_KOBRA_OPC_VECTOR = 0x4000
_KOBRA_OPC_FLOAT, _KOBRA_OPC_INT, _KOBRA_OPC_STRING = 1, 2, 3
_KOBRA_OPC_PERCENT, _KOBRA_OPC_FLOAT_OR_PERCENT = 4, 5
_KOBRA_OPC_POINT, _KOBRA_OPC_POINT3, _KOBRA_OPC_BOOL, _KOBRA_OPC_ENUM = 6, 7, 8, 9
_KOBRA_OPC_POINTS_GROUPS = 10 + _KOBRA_OPC_VECTOR
_KOBRA_OPC_INTS_GROUPS = 11 + _KOBRA_OPC_VECTOR
_KOBRA_OPC_LOCK = threading.RLock()
_KOBRA_OPC_FILE_CACHE = {}
_KOBRA_OPC_LOGGED_ERRORS = set()


class _KobraOpcFormatError(ValueError):
    pass


class _KobraOpcReader:
    __slots__ = ("data", "pos")

    def __init__(self, data):
        self.data = data
        self.pos = 0

    def _take(self, count):
        if count < 0 or self.pos + count > len(self.data):
            raise _KobraOpcFormatError("truncated OPC file")
        chunk = self.data[self.pos:self.pos + count]
        self.pos += count
        return chunk

    def u8(self): return self._take(1)[0]
    def u16(self): return struct.unpack("<H", self._take(2))[0]
    def u32(self): return struct.unpack("<I", self._take(4))[0]
    def i32(self): return struct.unpack("<i", self._take(4))[0]
    def u64(self): return struct.unpack("<Q", self._take(8))[0]
    def f64(self): return struct.unpack("<d", self._take(8))[0]

    def size(self):
        count = self.u64()
        if count > 50_000_000:
            raise _KobraOpcFormatError("invalid OPC field size")
        return count

    def string(self):
        return self._take(self.size()).decode("utf-8", "replace")

    def strings(self):
        return [self.string() for _ in range(self.size())]

    def skip(self, count):
        self._take(count)


def _kobra_opc_read_option(reader, option_type):
    # Enum vectors are encoded as a count followed by u16 dictionary indices;
    # index zero carries the original i32 value.
    if option_type in (_KOBRA_OPC_ENUM, _KOBRA_OPC_ENUM + _KOBRA_OPC_VECTOR):
        values = []
        for _ in range(reader.u32()):
            index = reader.u16()
            values.append(reader.i32() if index == 0 else index)
        return values
    if option_type == _KOBRA_OPC_POINTS_GROUPS:
        groups = []
        for _ in range(reader.size()):
            count = reader.size()
            reader.skip(16 * count)
            groups.append(count)
        return groups
    if option_type == _KOBRA_OPC_INTS_GROUPS:
        groups = []
        for _ in range(reader.size()):
            groups.append([reader.i32() for _ in range(reader.size())])
        return groups

    is_vector = bool(option_type & _KOBRA_OPC_VECTOR)
    base_type = option_type & ~_KOBRA_OPC_VECTOR
    count = reader.size() if is_vector else 1
    values = []
    for _ in range(count):
        if base_type in (_KOBRA_OPC_FLOAT, _KOBRA_OPC_PERCENT):
            values.append(reader.f64())
        elif base_type == _KOBRA_OPC_INT:
            values.append(reader.i32())
        elif base_type == _KOBRA_OPC_STRING:
            values.append(reader.string())
        elif base_type == _KOBRA_OPC_FLOAT_OR_PERCENT:
            values.append((reader.f64(), bool(reader.u8())))
        elif base_type == _KOBRA_OPC_POINT:
            values.append((reader.f64(), reader.f64()))
        elif base_type == _KOBRA_OPC_POINT3:
            values.append((reader.f64(), reader.f64(), reader.f64()))
        elif base_type == _KOBRA_OPC_BOOL:
            values.append(bool(reader.u8()))
        else:
            raise _KobraOpcFormatError("unsupported OPC option type: 0x%X" % option_type)
    return values if is_vector else values[0]


def _kobra_opc_skip_vendor_map(reader):
    # This mirrors OrcaSlicer's VendorProfile serialization in PresetCacheFormat.cpp.
    for _ in range(reader.size()):
        reader.string()  # map key
        for _field in range(5):
            reader.string()  # name, id, config version, update URL, changelog URL
        for _ in range(reader.size()):
            reader.string()  # model id
            reader.string()  # model name
            reader.string()  # model_id
            reader.u8()      # technology enum
            reader.string()  # family
            for _ in range(reader.size()):
                reader.string()  # variant
            reader.strings()  # default materials
            reader.strings()  # unsupported bed types
            for _field in range(9):
                reader.string()
        reader.strings()  # default filaments
        reader.strings()  # default SLA materials


def _kobra_opc_read_entries(reader, keys, types, wanted):
    entries = {}
    for _ in range(reader.u32()):
        name = reader.string()
        reader.string()  # sub_path
        values = {}
        for _ in range(reader.u32()):
            index = reader.u16()
            if index >= len(keys):
                raise _KobraOpcFormatError("option index outside the OPC dictionary")
            value = _kobra_opc_read_option(reader, types[index])
            if wanted and keys[index] in ("filament_vendor", "filament_type", "compatible_printers"):
                values[keys[index]] = value
        inherits = reader.string()
        reader.strings()  # includes
        reader.string()   # description
        reader.string()   # instantiation
        reader.string()   # setting_id
        filament_id = reader.string()
        reader.strings()  # renamed_from
        if wanted:
            values["name"] = name
            values["inherits"] = inherits
            values["filament_id"] = filament_id
            entries[name] = values
    return entries


def _kobra_read_opc_filaments(path):
    file_size = os.path.getsize(path)
    if file_size < 20 or file_size > 128 * 1024 * 1024:
        raise _KobraOpcFormatError("invalid OPC file size")
    with open(path, "rb") as handle:
        blob = handle.read(128 * 1024 * 1024 + 1)
    if len(blob) < 20:
        raise _KobraOpcFormatError("the OPC file is too short")
    magic, version, body_size, crc = struct.unpack("<IIQI", blob[:20])
    if magic != _KOBRA_OPC_MAGIC:
        raise _KobraOpcFormatError("invalid OPC header")
    if version != _KOBRA_OPC_VERSION:
        raise _KobraOpcFormatError("unsupported OPC version: %s" % version)
    body = blob[20:20 + body_size]
    if len(body) != body_size:
        raise _KobraOpcFormatError("truncated OPC body")
    if zlib.crc32(body) & 0xFFFFFFFF != crc:
        raise _KobraOpcFormatError("wrong CRC of the OPC file")
    reader = _KobraOpcReader(body)
    if reader.u32() != _KOBRA_OPC_VERSION:
        raise _KobraOpcFormatError("mismatched OPC body version")
    vendor_name = reader.string()
    reader.string()  # vendor profile version
    keys = reader.strings()
    types = [reader.u16() for _ in range(reader.size())]
    enum_values = reader.strings()
    if len(keys) != len(types) or not enum_values or enum_values[0] != "":
        raise _KobraOpcFormatError("damaged OPC option dictionary")
    _kobra_opc_skip_vendor_map(reader)
    _kobra_opc_read_entries(reader, keys, types, False)  # process presets
    filaments = _kobra_opc_read_entries(reader, keys, types, True)
    return vendor_name, filaments


def _kobra_opc_system_dirs():
    """Find OrcaSlicer's <datadir>/system directory from the installed plugin path."""
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = []
    base = here
    for _ in range(1, 8):
        base = os.path.dirname(base)
        candidates.append(os.path.join(base, "system"))
    out, seen = [], set()
    for path in candidates:
        path = os.path.realpath(path)
        if path not in seen and os.path.isdir(path):
            seen.add(path)
            out.append(path)
    return out


def _kobra_opc_catalog():
    """Load only the installed Anycubic vendor cache; cache it until the file changes."""
    merged = {}
    for directory in _kobra_opc_system_dirs():
        try:
            names = sorted(name for name in os.listdir(directory)
                           if name.lower().endswith(".opc") and "anycubic" in name.lower())
        except OSError as exc:
            _kobra_log("Cannot read the system preset folder %s: %s" % (directory, exc))
            continue
        for filename in names:
            path = os.path.join(directory, filename)
            try:
                stat = os.stat(path)
                stamp = (getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000)), stat.st_size)
                with _KOBRA_OPC_LOCK:
                    cached = _KOBRA_OPC_FILE_CACHE.get(path)
                if cached is None or cached[0] != stamp:
                    try:
                        vendor_name, records = _kobra_read_opc_filaments(path)
                        cached = (stamp, vendor_name, records, "")
                    except Exception as exc:
                        cached = (stamp, "", {}, str(exc))
                    with _KOBRA_OPC_LOCK:
                        _KOBRA_OPC_FILE_CACHE[path] = cached
                _stamp, vendor_name, records, error = cached
                if error:
                    if path not in _KOBRA_OPC_LOGGED_ERRORS:
                        _KOBRA_OPC_LOGGED_ERRORS.add(path)
                        _kobra_log("Cannot read the Anycubic cache %s: %s" % (filename, error))
                    continue
                if str(vendor_name).strip().lower() != "anycubic":
                    continue
                for preset_name, record in records.items():
                    merged.setdefault(preset_name, record)
            except OSError as exc:
                _kobra_log("Cannot open the Anycubic cache %s: %s" % (filename, exc))
    return merged


def _kobra_opc_value(catalog, name, key):
    """Return (first non-empty value, preset name that owns it) through an OPC inherits chain."""
    current = str(name or "")
    seen = set()
    for _ in range(16):
        if not current or current in seen:
            break
        seen.add(current)
        record = catalog.get(current) or {}
        value = record.get(key)
        if value not in (None, "", [], ()):
            return value, current
        current = str(record.get("inherits") or "")
    return None, ""


def _kobra_profile_file(preset):
    try:
        value = getattr(preset, "file", "")
        return str(value or "")
    except Exception:
        return ""


def _kobra_preset_value(preset, key, default=""):
    try:
        return _first(preset.config_value(key), default)
    except Exception:
        return default


def _kobra_read_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _kobra_profile_k(preset):
    """Pressure advance written to the G-code by this filament preset; 0 = the preset does not set it."""
    if str(_kobra_preset_value(preset, "enable_pressure_advance", "")).strip().lower() in ("0", "false"):
        return 0.0
    return _kobra_num(_kobra_preset_value(preset, "pressure_advance", 0))


def _kobra_local_profile_catalog():
    """Read the user's allowed filament presets (see _kobra_allowed_profile). UI thread only."""
    result = []
    collection = orca.host.preset_bundle().filaments
    opc_catalog = _kobra_opc_catalog()
    for name in list(collection.preset_names()):
        preset = collection.find_preset(name)
        if preset is None:
            continue
        factory = _kobra_factory_profile(preset, str(name))
        if not factory and not _kobra_allowed_profile(preset, str(name)):
            continue
        parent = str(_kobra_preset_value(preset, "inherits", "") or "").strip()
        if not parent:
            parent = str(_kobra_read_json(_kobra_profile_file(preset)).get("inherits") or "").strip()
        parent_id, _owner = _kobra_opc_value(opc_catalog, str(name) if factory else parent, "filament_id")
        result.append({
            "name": str(name),
            "vendor": str(_kobra_preset_value(preset, "filament_vendor", "") or ""),
            "type": str(_kobra_preset_value(preset, "filament_type", "") or "").strip(),
            "parent": parent,
            "parent_id": str(parent_id or "") if str(parent_id or "").upper()[:2] != "SM" else "",
            "k": _kobra_profile_k(preset),
            "factory": factory,
        })
    result.sort(key=lambda p: (p["name"].lower().startswith("generic "), p["name"].lower()))
    _kobra_log("Presets available for the ACE: %d, factory ones among them: %d" % (len(result), sum(p["factory"] for p in result)))
    return result


KOBRA_HS_SUFFIX = "@Kobra S1 0.4 HS"


def _kobra_allowed_profile(preset, name):
    """The user's working set: '... @Kobra S1 0.4 HS' presets, and the presets they saved for other makers' filament."""
    if name.strip().endswith(KOBRA_HS_SUFFIX):
        return True
    try:
        if not preset.is_user() or not preset.is_compatible:
            return False
    except Exception:
        return False
    return str(_kobra_preset_value(preset, "filament_vendor", "") or "").strip().lower() not in ("", "anycubic", "generic")


def _kobra_factory_profile(preset, name):
    """One of Orca's own presets made for the Kobra S1 that fits the selected printer; used only where the user has none."""
    try:
        if "@Anycubic Kobra S1" not in name or preset.is_user() or not preset.is_compatible:
            return False
    except Exception:
        return False
    return str(_kobra_preset_value(preset, "filament_vendor", "") or "").strip().lower() not in ("", "generic")


def _kobra_by_priority(found):
    """The user's own presets, or the factory ones when there are none."""
    return [p for p in found if not p.get("factory")] or found


# Longest/most specific first: PETG before PET, PA6 before PA.
_KOBRA_MATERIALS = (
    ("PETG", r"PETG"), ("PET", r"PET"), ("PLA", r"PLA"), ("ABS", r"ABS"), ("ASA", r"ASA"),
    ("TPU", r"TPU"), ("PEBA", r"PEBA"), ("PAHT", r"PAHT"), ("PA12", r"PA12"), ("PA6", r"PA6"),
    ("PA", r"PA|NYLON"), ("PC", r"PC"),
)
_KOBRA_VARIANTS = (
    ("matte", r"\bmatt?e?\b"), ("silk", r"\bsilk\b"), ("high_speed", r"\bhigh[\s-]*speed\b|\bhs\b|\brapid\b"),
    ("wood", r"\bwood\b"), ("marble", r"\bmarble\b"), ("metal", r"\bmetal\b"), ("galaxy", r"\bgalaxy\b"),
    ("glow", r"\bglow\b"), ("translucent", r"\btranslucent\b"), ("clear", r"\b(?:clear|transparent)\b"),
    ("plus", r"\+|\bplus\b"), ("cf", r"\bcf\b|carbon"), ("gf", r"\bgf\b|glass[\s-]*fib"),
)


@functools.lru_cache(maxsize=512)
def _kobra_base_material(text):
    text = str(text or "").upper()
    for name, pattern in _KOBRA_MATERIALS:
        if re.search(r"(?<![A-Z0-9])(?:%s)(?![A-Z0-9])" % pattern, text):
            return name
    return ""


@functools.lru_cache(maxsize=512)
def _kobra_variants(text):
    # Drop the printer part first: "@Kobra S1 0.4 HS" describes the nozzle, not a High Speed filament.
    text = str(text or "").split("@", 1)[0].lower()
    return frozenset(name for name, pattern in _KOBRA_VARIANTS if re.search(pattern, text))


def _kobra_slot_product(slot):
    material = str(slot.get("type") or "")
    label = str(slot.get("filament_name") or "")
    base = _kobra_base_material(material) or _kobra_base_material(label)
    return base, _kobra_variants(material + " " + label)


def _kobra_slot_conflict(slot):
    """Explain an ACE tag whose name and material disagree, or return ''."""
    material = _kobra_base_material(slot.get("type"))
    label = _kobra_base_material(slot.get("filament_name"))
    if material and label and material != label:
        return _t("the name in the ACE says %s but the material says %s — check the spool and choose a preset yourself") % (label, material)
    return ""


def _kobra_own_code(slot):
    """The code of a tag the user wrote, "KS-..."; factory tags never start like that. "AKS-..." is there in case an ACE wants Anycubic's "A"."""
    code = str(slot.get("sku") or "").strip().upper()
    return code if re.match(r"A?KS-.", code) else ""


def _kobra_plain(text):
    """Only A-Z, 0-9 and "+", so that a preset name can be compared with a code typed on a phone."""
    text = unicodedata.normalize("NFKD", str(text).upper().replace("Ł", "L"))
    return re.sub(r"[^A-Z0-9+]", "", text)


def _kobra_profile_for_code(slot, profiles):
    """(preset, reason) for a user's tag: "KS-" and the preset's name, which may be cut short as long as it stays unique."""
    code = _kobra_own_code(slot)
    wanted = _kobra_plain(code.split("KS-", 1)[1])
    names = [(_kobra_plain(p["name"].split(" @")[0]), p) for p in profiles]
    found = [p for name, p in names if name == wanted] or [p for name, p in names if len(wanted) >= 4 and name.startswith(wanted)]
    found = _kobra_by_priority(found)
    if len(found) > 1:
        return None, _t("tag code %s matches several presets") % code
    if not found:
        return None, _t("tag code %s matches no preset") % code
    material, expected = _kobra_base_material(slot.get("type")), _kobra_base_material(found[0].get("type") or found[0]["name"])
    if material and expected and material != expected:
        return None, _t("tag code %s points to %s, but the material on the tag is %s") % (code, found[0]["name"], material)
    return found[0], _t("tag code")


def _kobra_mapping_key(slot):
    if _kobra_own_code(slot):
        return "kod|" + _kobra_own_code(slot)
    parts = [str(slot.get(k) or "").strip().lower() for k in ("brand", "type", "filament_name")] + [""]
    if _kobra_slot_conflict(slot):
        # A contradictory tag is not a reliable identity; narrow the remembered choice to its colour too.
        parts.append(_hex_colour(slot.get("colour")))
    return "|".join(parts)


# The choice made for this contradictory tag in 0.4.1, whose settings page no longer exists.
KOBRA_INITIAL_MAPPINGS = {"anycubic|pla|anycubic basic petg black||FFFFFFFF": "Anycubic PLA @Kobra S1 0.4 HS"}


def _kobra_load_mappings():
    """Remembered manual choices, kept in the agent's own OrcaSlicer plugin config."""
    agent = KOBRA_RUNTIME.get("agent")
    if agent is not None:
        try:
            data = json.loads(agent.get_config() or "{}")
            saved = data.get("mappings") if isinstance(data, dict) else None
            saved = saved if isinstance(saved, dict) else KOBRA_INITIAL_MAPPINGS
            KOBRA_RUNTIME["mappings"] = {str(k): str(v) for k, v in saved.items()}
        except Exception as exc:
            _kobra_log("The remembered choices were not read: %s" % exc)
    return KOBRA_RUNTIME.setdefault("mappings", {})


def _kobra_save_mapping(slot, name):
    """Remember (or, with an empty name, forget) the preset chosen for this kind of spool."""
    data = dict(KOBRA_RUNTIME.get("mappings") or {})
    data.pop(_kobra_mapping_key(slot), None)
    if name:
        data[_kobra_mapping_key(slot)] = name
    agent = KOBRA_RUNTIME.get("agent")
    if agent is None or agent.save_config(json.dumps({"mappings": data}, ensure_ascii=False)) is False:
        raise RuntimeError(_t("OrcaSlicer did not save the choice."))
    KOBRA_RUNTIME["mappings"] = data


def _kobra_profile_for_filament_id(filament_id, profiles):
    """The spool editor lists factory presets; return the user's preset for the picked one, or that one itself."""
    found = _kobra_by_priority([p for p in profiles if filament_id and p.get("parent_id") == filament_id])
    same = [p for p in found if p["name"].split(" @")[0] == str(p.get("parent") or "").split(" @")[0]]
    best = same or found
    return best[0] if len(best) == 1 else None


class _KobraTray:
    """Windows notifications, seen with Orca minimised too.

    Windows ties one to an icon next to the clock and withdraws it with the icon. So the icon stays until the user is
    back in Orca, and then goes away by itself.
    """

    def __init__(self):
        self._lock, self._texts, self._thread, self._stop = threading.Lock(), [], None, threading.Event()

    def show(self, text):
        if os.name != "nt":
            return
        try:
            with self._lock:
                self._texts = (self._texts + [text])[-5:]
                if self._thread is None:
                    self._stop = threading.Event()
                    self._thread = threading.Thread(target=self._run, args=(self._stop,), name="kobra-s1-tray", daemon=True)
                    self._thread.start()
        except Exception as exc:
            self._thread = None
            _kobra_log("Windows notification failed: %s" % exc)

    def close(self):
        self._stop.set()

    def _run(self, stop):
        try:
            self._serve(stop)
        except Exception as exc:
            _kobra_log("Windows notification failed: %s" % exc)
        finally:
            with self._lock:
                if self._thread is threading.current_thread():
                    self._texts, self._thread = [], None

    def _serve(self, stop):
        import ctypes
        from ctypes import wintypes as w

        class Data(ctypes.Structure):  # NOTIFYICONDATAW
            _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT), ("uCallbackMessage", w.UINT),
                        ("hIcon", w.HICON), ("szTip", w.WCHAR * 128), ("dwState", w.DWORD), ("dwStateMask", w.DWORD),
                        ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
                        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON)]

        user, shell, kernel = (ctypes.WinDLL(name, use_last_error=True) for name in ("user32", "shell32", "kernel32"))
        user.CreateWindowExW.restype = user.GetForegroundWindow.restype = w.HWND
        user.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        user.DestroyWindow.argtypes, user.DestroyIcon.argtypes = [w.HWND], [w.HICON]
        user.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        shell.ExtractIconExW.argtypes = [w.LPCWSTR, ctypes.c_int, ctypes.POINTER(w.HICON), ctypes.POINTER(w.HICON), w.UINT]
        shell.Shell_NotifyIconW.argtypes, shell.Shell_NotifyIconW.restype = [w.DWORD, ctypes.POINTER(Data)], w.BOOL
        kernel.GetModuleFileNameW.argtypes = [w.HMODULE, w.LPWSTR, w.DWORD]

        path, icon = ctypes.create_unicode_buffer(1024), w.HICON()
        kernel.GetModuleFileNameW(None, path, 1024)
        shell.ExtractIconExW(path, 0, ctypes.byref(icon), None, 1)
        window = user.CreateWindowExW(0, "STATIC", "Kobra S1", 0, 0, 0, 0, 0, w.HWND(-3), None, None, None)  # -3: never visible
        data = Data(cbSize=ctypes.sizeof(Data), hWnd=window, uID=1, hIcon=icon, hBalloonIcon=icon)
        data.uFlags = 0x2 | 0x4 | 0x10 | 0x80  # icon, tip, info, show the tip
        data.dwInfoFlags = (0x4 | 0x20 if icon else 0x1) | 0x80  # Orca's icon, large; respect "do not disturb"
        data.szInfoTitle = "Kobra S1"
        added, shown = False, 0.0
        try:
            while not stop.is_set():
                age = time.monotonic() - shown
                with self._lock:
                    text = self._texts.pop(0) if self._texts and (not added or age >= 5) else None
                if text:
                    data.szInfo, data.szTip = (text if len(text) < 256 else text[:254] + "…"), ("Kobra S1: " + text)[:127]
                    if not shell.Shell_NotifyIconW(1 if added else 0, ctypes.byref(data)):  # NIM_MODIFY / NIM_ADD
                        raise OSError("Shell_NotifyIcon was refused")
                    added, shown = True, time.monotonic()
                elif age >= 15:
                    owner = w.DWORD()
                    user.GetWindowThreadProcessId(user.GetForegroundWindow(), ctypes.byref(owner))
                    with self._lock:
                        if owner.value == os.getpid() and not self._texts:
                            self._thread = None  # a later message starts a new thread
                            return
                stop.wait(0.5)
        finally:
            if added:
                shell.Shell_NotifyIconW(2, ctypes.byref(data))  # NIM_DELETE
            user.DestroyWindow(window)
            if icon:
                user.DestroyIcon(icon)


KOBRA_TRAY = _KobraTray()


def _kobra_notify(text):
    """Show an OrcaSlicer notification. Worker thread only.

    Orca draws these only over the 3D view (Prepare, Preview). The warning level is the mildest one that stays there
    until it is closed; "important" fades after 20 seconds, unseen by anyone who is away or on the Device tab.
    """
    _kobra_log(text)
    KOBRA_TRAY.show(text)
    try:
        ui = orca.host.ui
        ui.push_notification(ui.NotificationLevel.WarningNotificationLevel, "Kobra S1: " + text)
    except Exception as exc:
        _kobra_log("Notification failed: %s" % exc)


def _kobra_match_profile(slot, profiles, mappings=None):
    """Return (profile, reason). Only exact material + variant matches are automatic."""
    wanted = (mappings or {}).get(_kobra_mapping_key(slot), "")
    if wanted:
        item = next((p for p in profiles if p["name"] == wanted), None)
        if item:
            return item, _t("remembered choice")
    if _kobra_own_code(slot):
        # The user wrote this code to point at one preset; a guess by material could silently pick another.
        return _kobra_profile_for_code(slot, profiles)
    conflict = _kobra_slot_conflict(slot)
    if conflict:
        return None, conflict
    base, variants = _kobra_slot_product(slot)
    if not base:
        return None, _t("unknown material — choose a preset yourself")
    # Generic presets stay available for a manual choice but are never picked automatically.
    found = [p for p in profiles if str(p.get("vendor", "")).strip().lower() != "generic"
             and not p["name"].lower().startswith("generic ")
             and _kobra_base_material(p.get("type") or p["name"]) == base
             and _kobra_variants(p["name"] + " ").union(_kobra_variants(p.get("type"))) == variants]
    label = (str(slot.get("brand") or "") + " " + str(slot.get("filament_name") or "")).lower()
    own_brand = [p for p in found if str(p.get("vendor") or "").strip().lower() not in ("", "anycubic")
                 and str(p["vendor"]).strip().lower() in label]
    anycubic = [p for p in found if str(p.get("vendor") or "").strip().lower() == "anycubic"]
    best = []
    for factory in (False, True):  # the user's presets first
        best = best or [p for p in own_brand if p["factory"] == factory] or [p for p in anycubic if p["factory"] == factory]
    if len(best) == 1:
        return best[0], _t("material and variant matched")
    if best:
        return None, _t("several presets match equally well — choose one yourself")
    return None, _t("no matching preset for: %s — choose one yourself") % " ".join([base] + sorted(variants))


def _kobra_matcher(profiles, mappings):
    return lambda row: _kobra_match_profile(row, profiles, mappings)[0]


def _kobra_slot_rows(raw_status):
    status = raw_status.get("status", raw_status) if isinstance(raw_status, dict) else {}
    mmu = status.get("mmu", {}) if isinstance(status, dict) else {}
    machine = status.get("mmu_machine", {}) if isinstance(status, dict) else {}
    count = min(max(_kobra_int(machine.get("num_units"), 0), 0), 4)
    arrays = {
        "gate_status": mmu.get("gate_status", []),
        "gate_material": mmu.get("gate_material", []),
        "gate_color": mmu.get("gate_color", []),
        "gate_vendor": mmu.get("gate_vendor", []),
        "gate_filament_name": mmu.get("gate_filament_name", []),
        "gate_temperature": mmu.get("gate_temperature", []),
    }
    units = []
    rows = []
    for unit_id in range(count):
        unit = machine.get("unit_%d" % unit_id, {}) or {}
        num_gates = min(max(_kobra_int(unit.get("num_gates"), 0), 0), 4)
        first_gate = max(0, _kobra_int(unit.get("first_gate"), unit_id * 4))
        unit_name = str(unit.get("name") or ("ACE Pro" if unit_id == 0 else "ACE %d" % (unit_id + 1)))
        unit_slots = []
        for local_index in range(num_gates):
            gate = first_gate + local_index
            def at(key, default=""):
                seq = arrays.get(key, [])
                return seq[gate] if isinstance(seq, list) and gate < len(seq) else default
            raw_state = _kobra_int(at("gate_status", 0), 0)
            material = str(at("gate_material", "") or "").strip()
            brand = str(at("gate_vendor", "") or "").strip()
            filament_name = str(at("gate_filament_name", "") or "").strip()
            row = {
                "gate": gate, "unit_id": unit_id, "local_index": local_index,
                "status": raw_state, "type": material, "brand": brand,
                "filament_name": filament_name,
                "colour": _hex_colour(at("gate_color", "FFFFFFFF")),
                "temperature": _kobra_int(at("gate_temperature", 0), 0),
                "tray_id": unit_id * 4 + local_index,
            }
            # -1 is a slot at work (feeding, retracting, being checked): its spool is still there.
            row["present"] = raw_state in KOBRA_READY_STATUS or (raw_state == -1 and bool(material))
            unit_slots.append(row)
            rows.append(row)
        units.append({"id": unit_id, "name": unit_name, "first_gate": first_gate, "slots": unit_slots})
    return units, rows, mmu, machine


def _kobra_dryer(hub):
    """ACE dryer state; Rinkhals' own dryer_remaining reads a field the firmware does not have."""
    dryer = hub.get("dryer_status") or {}
    state, duration = str(dryer.get("status") or "stop").lower(), _kobra_int(dryer.get("duration"), 0)
    return {"active": state != "stop", "error": "err" in state, "target": _kobra_int(dryer.get("target_temp"), 0),
            "minutes": duration, "remain": (max(0, _kobra_int(dryer.get("remain_time"), 0)) + 59) // 60,  # the ACE counts in seconds
            "temp": _kobra_int(hub.get("temp"), 0)}


def _kobra_loaded_tray(hub, mmu, rows):
    """Orca tray id of the spool in the toolhead, or None. current_filament is "<ACE>-<slot>"."""
    match = re.fullmatch(r"(\d+)-(\d+)", str(hub.get("current_filament") or ""))
    if match:
        place = (int(match.group(1)), int(match.group(2)))
        return next((row["tray_id"] for row in rows if (row["unit_id"], row["local_index"]) == place), None)
    if _kobra_int(mmu.get("filament_pos"), -1) == 10:
        return next((row["tray_id"] for row in rows if row["gate"] == _kobra_int(mmu.get("gate"), -1)), None)
    return None


def _kobra_duration(minutes):
    return "%d h %02d min" % divmod(minutes, 60) if minutes >= 60 else "%d min" % minutes


def _kobra_news(old, new, seconds):
    """Messages about what ended or went wrong between two readings taken `seconds` apart."""
    news = []
    if old["state"] in ("printing", "paused") and new["state"] == "complete":
        # The printer may clear these counters the moment the print ends.
        elapsed, used = (max(old[key], new[key]) for key in ("elapsed_s", "used_mm"))
        text = _t("Print finished: %s. Print time: %s") % (new["filename"] or old["filename"] or _t("unnamed"), _kobra_duration(round(elapsed / 60)))
        text += _t(", filament used: %.1f m.") % (used / 1000) if used > 0 else "."
        if old.get("timelapse"):
            text += _t(" Look for the timelapse on the printer's screen; you can export it to a USB stick from there.")
        news.append(text)
    if old["state"] == new["state"] == "printing" and old["loaded_tray"] is not None:
        # Only an explicit "empty"; other states just mean that the ACE is moving the filament.
        was, now = (next((row for row in snapshot["slots"] if row["tray_id"] == old["loaded_tray"]), None) for snapshot in (old, new))
        if was and now and was["status"] != 0 and now["status"] == 0:
            news.append(_t("The filament in slot %d is running out. %s") % (now["gate"] + 1, _t("Auto refill is on.")
                        if new["refill"] else _t("Auto refill is off; get a new spool ready.")))
    dryers = {unit["id"]: unit.get("dry") or {} for unit in old["units"]}
    for unit in new["units"]:
        was, now = dryers.get(unit["id"]) or {}, unit.get("dry") or {}
        if now.get("error") and was and not was.get("error"):
            news.append(_t("%s reports a drying error.") % (unit["name"] or "ACE"))
        elif was.get("active") and not was.get("error") and now and not now.get("active") and seconds >= was["remain"] * 60 - 120:
            news.append(_t("Drying finished: %d°C, %s.") % (was["target"], _kobra_duration(was["minutes"])))
    return news


def _kobra_read_errors(host, count):
    """Errors from the printer's console, oldest first. The firmware reports them nowhere else."""
    store = _kobra_http(host, "GET", "/server/gcode_store", query={"count": count}, timeout=5) or {}
    errors = []
    for item in store.get("gcode_store") or []:
        text = str(item.get("message") or "").strip()
        if item.get("type") == "response" and text.startswith("!!"):
            match = re.search(r"code = (\d+), message = (.*)", text)
            errors.append({"time": _kobra_num(item.get("time")), "code": match.group(1) if match else "",
                           "text": (match.group(2) if match else text[2:]).strip()})
    return errors


def _kobra_error_text(error):
    known = KOBRA_ERRORS.get(error["code"])
    text = _t(known[1]) if known else error["text"][:200]
    return "%s: %s" % (error["code"], text) if error["code"] else text


def _kobra_hms_item(error):
    """(entry of Orca's HMS list, key under which Orca looks up its text). The time keeps repeated errors apart."""
    number = (int(error["code"]) if error["code"] else zlib.crc32(error["text"].encode())) & 0xFFFFFF
    level, mark = KOBRA_ERRORS.get(error["code"], (2,))[0], int(error["time"]) & 0xFFFF
    return {"attr": number << 8, "code": level << 16 | mark}, "%06X00000%d%04X" % (number, level, mark)


def _kobra_data_dir():
    return next((os.path.dirname(path) for path in _kobra_opc_system_dirs()), "")


def _kobra_write_journal(dev_id, errors):
    """Give Orca the texts for its HMS page; True when it can show them.

    Orca reads them from <datadir>/hms/hms_<language>_<first 3 characters of the printer's id>.json, again every
    minute as long as there is no matching "action" file. With Bambu's network plugin installed it would also ask
    Bambu's server each time, so there the page stays empty.
    """
    base, prefix = _kobra_data_dir(), dev_id[:3]
    if not base or not re.fullmatch(r"[A-Za-z0-9._-]{3}", prefix) or os.path.isdir(os.path.join(base, "plugins")):
        return False
    language = KOBRA_RUNTIME["language"]
    language = "zh-cn" if language == "zh_CN" else language[:2].lower()
    if language in ("", "uk", "cs", "ru", "tr", "pt", "ko"):
        language = "en"  # as Orca does
    texts = [{"ecode": _kobra_hms_item(error)[1],
              "intro": time.strftime("%d.%m %H:%M", time.localtime(error["time"])) + "  ·  " + _kobra_error_text(error)}
             for error in errors]
    try:
        os.makedirs(os.path.join(base, "hms"), exist_ok=True)
        path = os.path.join(base, "hms", "hms_%s_%s.json" % (language, prefix))
        with open(path + ".tmp", "w", encoding="utf-8") as file:
            json.dump({"version": 1, "data": {"device_hms": {language: texts}}}, file, ensure_ascii=False)
        os.replace(path + ".tmp", path)  # Orca may be reading it right now
        return True
    except OSError as exc:
        _kobra_log("The error list was not saved: %s" % exc)
        return False


def _kobra_versions(host):
    """Modules for Orca's Update page: Rinkhals and every ACE. An ACE needs a serial number, or Orca keeps asking."""
    version, units = "", []
    try:
        paths = " ".join(str(root.get("path")) for root in _kobra_http(host, "GET", "/server/files/roots", timeout=5))
        version = (re.search(r"/rinkhals/(\d[^/\s]*)/", paths) or ("", ""))[1]
    except Exception as exc:
        _kobra_log("The Rinkhals version is unknown: %s" % exc)
    try:
        units = _kobra_http(host, "GET", "/printer/filament_hub/info", timeout=5).get("infos") or []
    except Exception as exc:
        _kobra_log("The ACE version is unknown: %s" % exc)
    return [{"name": "ota", "sw_ver": ("Rinkhals " + version).strip(), "product_name": "Anycubic Kobra S1"}] + [
        {"name": "ams/%d" % _kobra_int(unit.get("id")), "sw_ver": str(unit.get("firmware")), "sn": str(unit.get("SN") or "-"),
         "product_name": "ACE Pro %d" % (_kobra_int(unit.get("id")) + 1)} for unit in units if unit.get("firmware")]


def _kobra_timelapse(host, on=None):
    """Set (when asked to) and read the printer's own timelapse switch. It takes effect when a print starts."""
    if on is not None:
        _kobra_post(host, "/printer/timelapse/set_config", {"enable": int(on)})
    return _kobra_int((_kobra_http(host, "GET", "/printer/timelapse/get_config", timeout=5) or {}).get("enable"), 0) == 1


def _kobra_snapshot(host):
    objects = {"extruder": "", "heater_bed": "", "print_stats": "", "virtual_sdcard": "", "toolhead": "", "fan": "",
               "gcode_move": "", "fan_generic air_filter_fan": "", "fan_generic box_fan": "", "filament_hub": "",
               "mmu": "", "mmu_machine": ""}
    query = _kobra_http(host, "GET", "/printer/objects/query", query=objects, timeout=5)
    printer = query.get("status", {}) if isinstance(query, dict) else {}
    units, slots, mmu, _machine = _kobra_slot_rows(query)
    light = {}
    try:
        # Asking for this one device makes Moonraker re-read it; the device list only repeats the remembered state.
        light = _kobra_http(host, "GET", "/machine/device_power/device", query={"device": KOBRA_LIGHT}, timeout=3) or {}
    except Exception:
        pass
    ps = printer.get("print_stats", {}) or {}
    sd = printer.get("virtual_sdcard", {}) or {}
    ext = printer.get("extruder", {}) or {}
    bed = printer.get("heater_bed", {}) or {}
    fan = printer.get("fan", {}) or {}
    toolhead = printer.get("toolhead", {}) or {}
    state = str(ps.get("state", "standby")).lower()
    progress = max(0.0, min(1.0, _kobra_num(sd.get("progress"), 0.0)))
    elapsed = max(0.0, _kobra_num(ps.get("print_duration"), 0.0))
    # GoKlipper's own estimate, in seconds; progress by file position is far off during the first layers.
    remain = _kobra_num(sd.get("remain_time"), 0.0)
    if remain <= 0:
        remain = elapsed * (1.0 - progress) / progress if progress > 0 else 0.0
    pinfo = ps.get("info", {}) or {}
    hub = printer.get("filament_hub") or {}
    for unit in units:
        found = next((item for item in hub.get("filament_hubs") or [] if _kobra_int(item.get("id"), -1) == unit["id"]), None)
        if found:
            unit["dry"] = _kobra_dryer(found)
            codes = {_kobra_int(item.get("index"), -1): str(item.get("sku") or "") for item in found.get("slots") or []}
            for row in unit["slots"]:
                row["sku"] = codes.get(row["local_index"], "")
    return {
        "state": state, "filename": str(ps.get("filename") or ""), "progress": round(progress * 100),
        "remaining_s": int(remain), "elapsed_s": elapsed, "used_mm": _kobra_num(ps.get("filament_used"), 0.0),
        "layer": _kobra_int(pinfo.get("current_layer"), 0), "total_layers": _kobra_int(pinfo.get("total_layer"), 0),
        "nozzle_temp": _kobra_num(ext.get("temperature"), 0), "nozzle_target": _kobra_num(ext.get("target"), 0),
        "bed_temp": _kobra_num(bed.get("temperature"), 0), "bed_target": _kobra_num(bed.get("target"), 0),
        "fan_pct": round(_kobra_num(fan.get("speed"), 0) * 100),
        "side_fans": {name: round(_kobra_num((printer.get("fan_generic " + name) or {}).get("speed"), 0) * 100)
                      for name in KOBRA_SIDE_FANS.values()},
        "speed_pct": round(_kobra_num((printer.get("gcode_move") or {}).get("speed_factor"), 1) * 100),
        "refill": _kobra_int(hub.get("auto_refill"), 0) == 1, "message": str(ps.get("message") or "").strip(),
        "loaded_tray": _kobra_loaded_tray(hub, mmu, slots),
        "light_on": str(light.get(KOBRA_LIGHT, "")).lower() == "on",
        "units": units, "slots": slots,
        "homed_axes": str(toolhead.get("homed_axes") or "").lower(),
        "has_loaded_filament": _kobra_int(mmu.get("filament_pos"), -1) == 10, "mmu": mmu,
    }


def _kobra_thumbnail(host, filename):
    """URL of the file's largest nearly square preview; Orca stretches it to a square, so a wide one would look wrong."""
    meta = _kobra_http(host, "GET", "/server/files/metadata", query={"filename": filename}, timeout=5)
    best = max((item for item in meta.get("thumbnails") or []
                if min(item["width"], item["height"]) >= 48 and 0.8 <= item["width"] / item["height"] <= 1.25),
               key=lambda item: item["width"], default=None)
    if best is None:
        return ""
    path = "/".join(filter(None, (os.path.dirname(filename), best["relative_path"])))
    # The time makes Orca fetch the preview again when another model is printed under the same name.
    return "http://%s:%d/server/files/gcodes/%s?t=%d" % (host, KOBRA_PORT, urllib.parse.quote(path), int(meta.get("modified") or 0))


def _kobra_empty_tray(index):
    return {"id": str(index), "tag_uid": "0000000000000000", "tray_info_idx": "", "tray_type": "",
            "tray_color": "00000000", "tray_slot_placeholder": "1"}


def _kobra_fan_gear(snapshot):
    """Orca packs three fan speeds (0-255) into one number: part cooling, auxiliary, exhaust."""
    side = snapshot.get("side_fans") or {}
    speeds = (snapshot.get("fan_pct", 0), side.get(KOBRA_SIDE_FANS[2], 0), side.get(KOBRA_SIDE_FANS[3], 0))
    return sum(int(max(0, min(100, pct)) * 255 / 100 + 0.5) << shift for pct, shift in zip(speeds, (0, 8, 16)))


def _kobra_refill_groups(rows, match):
    """Number the spools that can replace each other (same profile and colour) by gate; 0 = no spare."""
    keys = []
    for row in sorted(rows, key=lambda row: row["gate"]):
        profile = match(row) if row.get("present") else None
        keys.append((profile["name"], row["colour"]) if profile else None)
    shared = [key for key in dict.fromkeys(keys) if key and keys.count(key) > 1]
    return [shared.index(key) + 1 if key in shared else 0 for key in keys]


def _kobra_k_table(snapshot, profiles, mappings):
    """K shown on the spools, as Orca's calibration history: {(unit, slot): cali_idx}, [records].

    Without a record Orca draws its own default (0.020); a record with K = 0 draws nothing.
    """
    match = _kobra_matcher(profiles, mappings)
    index, records = {}, {}
    for unit in snapshot.get("units", []):
        for row in unit.get("slots", []):
            if not row.get("present"):
                continue
            profile = match(row)
            number = profiles.index(profile) + 1 if profile else 0
            index[int(unit.get("id", 0)), int(row.get("local_index", 0))] = number
            records[number] = {
                "cali_idx": number, "name": profile["name"].split(" @")[0] if profile else _t("No preset"),
                "filament_id": profile.get("parent_id", "") if profile else "",
                "setting_id": "", "k_value": "%.4f" % (profile.get("k", 0) if profile else 0), "n_coef": "0.0"}
    return index, [records[number] for number in sorted(records)]


def _kobra_device_payload(snapshot, profiles, mappings, sync_round=0):
    state = snapshot.get("state", "standby")
    state_map = {"standby": "IDLE", "printing": "RUNNING", "paused": "PAUSE", "complete": "FINISH",
                 "cancelled": "FAILED", "error": "FAILED"}
    p = {
        "command": "push_status", "msg": 0, "support_mqtt_alive": True, "sequence_id": "0",
        "gcode_state": state_map.get(state, "RUNNING"), "mc_print_stage": 1 if state == "printing" else 2 if state == "paused" else 0,
        "mc_print_error_code": 0, "print_error": 0, "sdcard": True, "home_flag": 1 << 8 | bool(snapshot.get("refill")) << 10 | sum(bit for axis, bit in (("x", 1), ("y", 2), ("z", 4)) if axis in snapshot.get("homed_axes", "")),
        "support_send_to_sd": True, "support_timelapse": True, "support_bed_leveling": 1, "support_filament_backup": True, "support_aux_fan": True, "support_chamber_fan": True,
        "nozzle_temp_range": [0, KOBRA_MAX_NOZZLE], "bed_temp_range": [0, KOBRA_MAX_BED],
        "nozzle_temper": round(snapshot.get("nozzle_temp", 0)), "nozzle_target_temper": snapshot.get("nozzle_target", 0),
        "bed_temper": round(snapshot.get("bed_temp", 0)), "bed_target_temper": snapshot.get("bed_target", 0),
        "fan_gear": _kobra_fan_gear(snapshot),
        # Orca's calibration wizard recognises its own print by the bare job name.
        "subtask_name": re.sub(r"(_calib_mode)\.gcode$", r"\1", snapshot.get("filename", "")), "gcode_file": snapshot.get("filename", ""),
        "mc_percent": int(snapshot.get("progress", 0)), "mc_remaining_time": int(snapshot.get("remaining_s", 0) // 60),
        "layer_num": int(snapshot.get("layer", 0)), "total_layer_num": int(snapshot.get("total_layers", 0)),
        "spd_lvl": min(KOBRA_SPEEDS, key=lambda level: abs(KOBRA_SPEEDS[level] - snapshot.get("speed_pct", 100))),
        "spd_mag": int(snapshot.get("speed_pct", 100)),
        "printer_type": "Anycubic Kobra S1", "nozzle_diameter": "0.4", "nozzle_type": "",
        "lights_report": [{"node": "chamber_light", "mode": "on" if snapshot.get("light_on") else "off"}],
        "ipcam": {"ipcam_dev": "1", "timelapse": "enable" if snapshot.get("timelapse") else "disable"},
    }
    k_index, k_records = _kobra_k_table(snapshot, profiles, mappings)
    if k_records:
        # Orca asks for the table (extrusion_cali_get) whenever this number changes.
        p["cali_version"] = zlib.crc32(json.dumps(k_records).encode()) & 0x3FFFFFFF
    ams, unit_bits, tray_bits = [], 0, 0
    for unit in snapshot.get("units", []):
        unit_id = int(unit.get("id", 0))
        unit_bits |= 1 << unit_id
        trays = [_kobra_empty_tray(i) for i in range(4)]
        for row in unit.get("slots", []):
            idx = int(row.get("local_index", 0))
            if idx < 0 or idx > 3:
                continue
            if row.get("present"):
                profile = _kobra_match_profile(row, profiles, mappings)[0]
                tray_type = (profile or {}).get("type") or row.get("type", "")
                tray_id = (profile or {}).get("parent_id", "")
                trays[idx] = {"id": str(idx), "tag_uid": "0000000000000000", "tray_info_idx": tray_id,
                              "tray_type": tray_type, "tray_color": _hex_colour(row.get("colour")),
                              "cols": [_hex_colour(row.get("colour"))], "remain": -1,
                              "ctype": sync_round * KOBRA_MARK_TRAYS + int(row["tray_id"]) if sync_round else 1,
                              "cali_idx": k_index[unit_id, idx]}
                if not tray_id:
                    trays[idx]["tray_slot_placeholder"] = "1"
                tray_bits |= 1 << (unit_id * 4 + idx)
        dry = unit.get("dry") or {}
        active = bool(dry.get("active"))
        status = (5 if dry.get("error") else 2) if active else 0  # DevAms::DryStatus: Error, Drying, Off
        # Type 3 is Orca's only 4-slot unit with a dryer window. No humidity is sent: the ACE Pro does not report it.
        ams.append({"id": str(unit_id), "info": "%X" % (3 | status << 4 | active << 22), "display_name": unit.get("name", ""), "tray": trays,
                    "temp": str(dry.get("temp", 0)), "dry_time": int(dry.get("remain", 0)) if active else 0,
                    "dry_setting": {"dry_filament": "", "dry_temperature": dry.get("target", 0) if active else -1,
                                    "dry_duration": dry.get("minutes", 0) // 60 if active else -1},
                    "dry_sf_reason": [2] if state in ("printing", "paused") and not active else []})  # 2 = the ACE is busy
    if ams:
        loaded = snapshot.get("loaded_tray")
        p["hw_switch_state"] = int(bool(snapshot.get("has_loaded_filament")) or loaded is not None)
        p["ams"] = {"ams": ams, "ams_exist_bits": "%X" % unit_bits, "tray_exist_bits": "%X" % tray_bits,
                    "tray_now": str(255 if loaded is None else loaded), "insert_flag": True, "power_on_flag": True}
        rows = sorted(snapshot.get("slots", []), key=lambda row: row["gate"])
        groups = _kobra_refill_groups(rows, _kobra_matcher(profiles, mappings))
        p["filam_bak"] = [sum(1 << row["tray_id"] for row, group in zip(rows, groups) if group == number)
                          for number in range(1, max(groups, default=0) + 1)]
    return {"print": p, "t_utc": int(time.time() * 1000)}


def _kobra_parse_device_message(raw):
    try:
        obj = json.loads(raw)
    except Exception:
        return {"kind": "invalid"}
    if not isinstance(obj, dict):
        return {"kind": "invalid"}
    body, section = None, ""
    for candidate in ("print", "system", "info", "pushing", "camera"):
        value = obj.get(candidate)
        if isinstance(value, dict) and "command" in value:
            body, section = value, candidate
            break
    if body is None or not isinstance(body.get("command"), str):
        return {"kind": "unsupported"}
    name = body["command"]
    if section == "system" and name == "ledctrl" and body.get("led_node") == "chamber_light":
        mode = body.get("led_mode")
        if mode in ("on", "off"):
            return {"kind": "light", "on": mode == "on"}
    if section == "system" and name in ("ledctrl", "get_access_code"):
        return {"kind": "noop"}  # Orca always addresses a second lamp too; the Kobra S1 has one
    if section == "camera" and name == "ipcam_timelapse" and body.get("control") in ("enable", "disable"):
        return {"kind": "timelapse", "on": body["control"] == "enable"}
    if section == "print":
        if name == "ams_filament_setting":
            unit, slot = body.get("ams_id"), body.get("slot_id")
            if isinstance(unit, int) and isinstance(slot, int) and 0 <= unit < 16 and 0 <= slot < 4:
                return {"kind": "assign", "unit": unit, "slot": slot, "filament_id": str(body.get("tray_info_idx") or "")}
        if name == "extrusion_cali_get":
            return {"kind": "k_table"}
        if name == "extrusion_cali_set" and isinstance(body.get("filaments"), list) and body["filaments"] \
                and isinstance(body["filaments"][0], dict):
            row = body["filaments"][0]  # one result at a time: manual calibration or an entry of "Manage Result"
            return {"kind": "k_save", "tray": _kobra_int(row.get("tray_id"), -1), "index": _kobra_int(row.get("cali_idx"), -1),
                    "filament_id": str(row.get("filament_id") or ""), "k": str(row.get("k_value") or "")}
        if name in ("extrusion_cali_sel", "extrusion_cali_set", "extrusion_cali_del"):
            return {"kind": "k_change", "unit": body.get("ams_id"), "slot": body.get("slot_id"),
                    "index": _kobra_int(body.get("cali_idx"), -1) if name == "extrusion_cali_sel" else -2}
        if name in ("pause", "resume", "stop"):
            return {"kind": name}
        if name == "gcode_line" and isinstance(body.get("param"), str):
            lines = [line.strip().upper() for line in body["param"].splitlines() if line.strip()]
            if lines == ["G90"]:
                return {"kind": "noop"}
            if len(lines) == 3 and lines[0] == "G91" and lines[2] == "G90":
                match = re.fullmatch(r"G1 ([XYZ])(-?\d+(?:\.\d+)?)(?: F\d+(?:\.\d+)?)?", lines[1])
                if match:
                    distance = float(match.group(2))
                    if abs(distance) <= 50:
                        return {"kind": "move", "axis": match.group(1).lower(), "distance": distance}
            if len(lines) == 2 and lines[0] == "M83":
                match = re.fullmatch(r"G[01] E(-?\d+(?:\.\d+)?)(?: F\d+(?:\.\d+)?)?", lines[1])
                if match and abs(float(match.group(1))) <= 50:
                    return {"kind": "extrude", "distance": float(match.group(1))}
            if len(lines) == 1:
                match = re.fullmatch(r"M(104|140) S(\d+)", lines[0])
                if match:
                    heater, limit = ("nozzle", KOBRA_MAX_NOZZLE) if match.group(1) == "104" else ("bed", KOBRA_MAX_BED)
                    if int(match.group(2)) <= limit:
                        return {"kind": "temp", "heater": heater, "target": int(match.group(2))}
                match = re.fullmatch(r"M106 P([123]) S(\d+)", lines[0])
                if match:
                    return {"kind": "fan", "fan": int(match.group(1)), "pwm": min(255, int(match.group(2)))}
                match = re.fullmatch(r"G28(?: ([XYZ]))?", lines[0])
                if match and (match.group(1) in (None, "Z")):
                    return {"kind": "home", "axes": "z" if match.group(1) == "Z" else "xyz"}
        if name == "ams_change_filament":
            slot_id, ams_id = body.get("slot_id"), body.get("ams_id")
            if slot_id == 255 or body.get("target") == 255:
                return {"kind": "unload"}
            if isinstance(slot_id, int) and isinstance(ams_id, int) and 0 <= slot_id < 4 and ams_id >= 0:
                return {"kind": "load", "unit": ams_id, "slot": slot_id}
        if name == "print_speed" and _kobra_int(body.get("param")) in KOBRA_SPEEDS:
            return {"kind": "speed", "pct": KOBRA_SPEEDS[_kobra_int(body.get("param"))]}
        if name == "print_option" and isinstance(body.get("auto_switch_filament"), bool):
            return {"kind": "refill", "on": body["auto_switch_filament"]}
        if name == "ams_filament_drying" and isinstance(body.get("ams_id"), int) and body.get("mode") in (0, 1):
            return {"kind": "dry", "unit": body["ams_id"], "on": body["mode"] == 1,
                    "temp": _kobra_int(body.get("temp")), "hours": _kobra_int(body.get("duration"))}
        if name == "ams_user_setting":
            return {"kind": "rfid_setting"}
        if name == "ams_control" and body.get("param") == "resume":
            return {"kind": "resume"}
        if name == "calibration" and _kobra_int(body.get("option")) & 6:
            option = _kobra_int(body.get("option"))
            return {"kind": "calibrate", "bed": bool(option & 2), "vibration": bool(option & 4)}
    if section == "info" and name == "get_version":
        return {"kind": "version"}
    if section == "pushing" and name in ("start", "pushall"):
        return {"kind": "refresh"}
    return {"kind": "unsupported"}


def _kobra_call_on_ui(fn, timeout=20.0):
    """Run an Orca host-model read on the UI thread (through Orca's queue_on_main_fn), waiting from a worker thread."""
    if threading.current_thread() is threading.main_thread():
        return fn()
    with KOBRA_LOCK:
        agent = KOBRA_RUNTIME.get("agent")
    if agent is None:
        raise RuntimeError(_t("The Kobra S1 agent is not active; turn on OrcaSlicer's printer agents and choose the "
                              "Kobra S1 on the Device tab."))
    with agent._lock:
        queue = agent._callbacks.get("queue_on_main")
    if queue is None:
        raise RuntimeError(_t("OrcaSlicer has not provided its UI queue. Open the Device tab and try again."))
    finished = threading.Event()
    result = {}
    def invoke():
        try:
            result["value"] = fn()
        except BaseException as exc:
            result["error"] = exc
        finally:
            finished.set()
    queue(invoke)
    if not finished.wait(timeout):
        raise RuntimeError(_t("OrcaSlicer did not answer when its presets were read. Try again."))
    if "error" in result:
        raise result["error"]
    return result.get("value")


def _kobra_request_host_access(host):
    """Trigger OrcaSlicer's audited network permission prompt from a UI-thread callback."""
    try:
        socket.getaddrinfo(host, KOBRA_PORT, type=socket.SOCK_STREAM)
    except PermissionError as exc:
        raise RuntimeError(_t("Local network access to %s was denied. The plugin needs to reach Moonraker on port "
                              "7125.") % host) from exc
    except OSError as exc:
        # A failed DNS/host lookup is not permission denial; the worker will show connection details.
        _kobra_log("First lookup of host %s: %s" % (host, exc))


def _kobra_set_project_filaments(plan, current_names):
    """Assign presets to 1-based project slots by exact name. Worker thread only.

    begin_update() performs the assignment itself. Nothing is staged or committed, so the
    presets are not edited (writing filament_colour would mark the user's preset as modified).
    """
    current = list(current_names or [])
    highest = max(number for number, _name in plan)
    if len(current) < highest:
        raise RuntimeError(_t("The project has %d filaments but needs %d. Add the missing ones on the Prepare tab "
                              "and sync again.") % (len(current), highest))
    done = []
    for number, name in plan:
        if current[number - 1] != name:
            try:
                orca.host.preset.filament.begin_update(number, name)
            except Exception as exc:
                before = _t("Already set: %s. ") % ", ".join(done) if done else ""
                raise RuntimeError(_t("Slot %d was not set (%s). %sThe slots after it were not changed.")
                                   % (number, exc, before)) from exc
        done.append("%d → %s" % (number, name))
    return done


def _kobra_project_marks():
    """Colour type of every project filament; UI thread only."""
    try:
        value = orca.host.preset_bundle().full_config_value("filament_colour_type")
        return [_kobra_int(item, 0) for item in (value.split(";") if isinstance(value, str) else value or [])]
    except Exception as exc:
        _kobra_log("Sync marks unavailable: %s" % exc)
        return []


def _kobra_synced_trays(before, after, sync_round):
    """{project index: tray id} for the filaments Orca has just synced with the ACE.

    Orca copies a tray's "ctype" into the project's filament_colour_type and only tells 0 (gradient) from the rest,
    so ctype carries the tray id and a number that grows with every reading. This proves that a sync took place and
    shows which spool each filament got, also when Orca maps them in a different order than the ACE slots.
    """
    return {i: mark % KOBRA_MARK_TRAYS for i, mark in enumerate(after)
            if mark // KOBRA_MARK_TRAYS in (sync_round, sync_round + 1) and before[i:i + 1] != [mark]}


def _kobra_native_sync_plan(snapshot, profiles, mappings, trays):
    """Return [(project slot, HS preset)] for the synced filaments. Orca itself knows only their factory parent."""
    rows = {row["tray_id"]: row for row in snapshot.get("slots", []) if row.get("present")}
    plan = []
    for index, tray_id in sorted(trays.items()):
        profile = _kobra_match_profile(rows[tray_id], profiles, mappings)[0] if tray_id in rows else None
        if profile:
            plan.append((index + 1, profile["name"]))
    return plan


KOBRA_MAX_GCODE_BYTES = 400 * 1024 * 1024


KOBRA_PLAIN = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ„”“–→", "acelnoszzACELNOSZZ\"\"\"->", "") | {ord("…"): "..."}


def _kobra_update(update_fn, stage, value, message):
    # The print dialog decodes this text with the system code page, so Polish letters would come out garbled.
    message = str(message).translate(KOBRA_PLAIN)
    if not update_fn:
        return
    try:
        update_fn(stage, value, message)
    except Exception as exc:
        _kobra_log("Progress callback rejected: %s" % exc)


def _kobra_job_path(params):
    for value in (getattr(params, "dst_file", ""), getattr(params, "filename", "")):
        path = str(value or "")
        if path and os.path.isfile(path):
            return path
    raise RuntimeError(_t("OrcaSlicer did not provide a sliced file. Slice the project first."))


def _kobra_output_filename(params, path=""):
    raw_name = str(getattr(params, "project_name", "") or getattr(params, "task_name", "") or
                   os.path.basename(path or str(getattr(params, "filename", "") or getattr(params, "dst_file", ""))))
    raw_name = os.path.basename(raw_name).strip()
    raw_name = re.sub(r"\.(3mf|gcode)$", "", raw_name, flags=re.I)
    safe = re.sub(r"[^A-Za-z0-9._ -]+", "_", raw_name).strip(" ._") or "Kobra_S1_print"
    return safe[:100] + ".gcode"


def _kobra_select_gcode_member(path, params):
    """Return the G-code member name and uncompressed size in a sliced 3MF."""
    plate = max(1, _kobra_int(getattr(params, "plate_index", 1), 1))
    try:
        with zipfile.ZipFile(path, "r") as archive:
            names = [n for n in archive.namelist() if not n.endswith("/") and n.lower().endswith(".gcode")]
            preferred = [n for n in names if re.search(r"(?:^|/)plate[_-]?%d\.gcode$" % plate, n, re.I)]
            if not preferred and plate == 1:
                preferred = [n for n in names if re.search(r"(?:^|/)plate\.gcode$", n, re.I)]
            if preferred:
                member = preferred[0]
            elif len(names) == 1:
                member = names[0]
            else:
                raise RuntimeError(_t("The 3MF project holds no unambiguous G-code for the selected plate. Slice the "
                                      "project again and check that the G-code is saved in the 3MF."))
            info = archive.getinfo(member)
            if info.file_size > KOBRA_MAX_GCODE_BYTES:
                raise RuntimeError(_t("The G-code is over the 400 MB limit."))
            return member, info.file_size
    except zipfile.BadZipFile as exc:
        raise RuntimeError(_t("The selected 3MF file is a damaged ZIP archive: %s") % exc)


@contextlib.contextmanager
def _kobra_open_job_gcode(path, member=None):
    """Open G-code as a byte stream; 3MF members are decompressed incrementally."""
    suffix = os.path.splitext(path)[1].lower()
    if suffix == ".gcode":
        with open(path, "rb") as handle:
            yield handle
        return
    if suffix == ".3mf":
        if not member:
            raise RuntimeError(_t("The selected G-code is missing from the 3MF archive."))
        with zipfile.ZipFile(path, "r") as archive:
            with archive.open(member, "r") as handle:
                yield handle
        return
    raise RuntimeError(_t("Only .gcode files and sliced .3mf projects are supported. BGCODE files are not."))


# Orca slices its calibration wizard's prints as for a Bambu printer, without the "T0" it writes in every other file.
# Without it nothing tells the ACE which spool to feed, so it is added where Orca normally puts it.
KOBRA_PREAMBLE = (b"M83 ; use relative distances", b"M82 ; use absolute distances")
KOBRA_FIRST_TOOL = b"T0\n"


def _kobra_scan_gcode_stream(handle, declared_size=None, calibration=False):
    """First pass: discover used tools and exact transformed body length, with bounded memory."""
    if declared_size is not None and declared_size > KOBRA_MAX_GCODE_BYTES:
        raise RuntimeError(_t("The G-code is over the 400 MB limit."))
    used = set()
    total = 0
    preamble = False
    first_line = None
    last_byte = b""
    probe = bytearray()
    pattern = re.compile(rb"^(?:MMU_CHANGE_TOOL(?:_STANDALONE)? .*?TOOL=|T)(?P<tool>\d{1,2})", re.I)
    while True:
        line = handle.readline(1024 * 1024 + 1)
        if not line:
            break
        if len(line) > 1024 * 1024:
            raise RuntimeError(_t("The G-code has a line longer than 1 MB; this unusual file was rejected."))
        total += len(line)
        if total > KOBRA_MAX_GCODE_BYTES:
            raise RuntimeError(_t("The G-code is over the 400 MB limit."))
        if first_line is None:
            first_line = line
        if len(probe) < 4096:
            probe.extend(line[:4096 - len(probe)])
        match = pattern.match(line)
        if match:
            used.add(int(match.group("tool")))
        preamble = preamble or line.startswith(KOBRA_PREAMBLE)
        last_byte = line[-1:]
    if total == 0:
        raise RuntimeError(_t("The G-code file is empty."))
    if b"\x00" in probe:
        raise RuntimeError(_t("The selected G-code looks like a binary file. Turn off BGCODE and export plain G-code."))

    add_tool = calibration and not used and preamble
    if add_tool:
        used.add(0)
        total += len(KOBRA_FIRST_TOOL)
    used_tools = sorted(used)
    already_processed = (first_line or b"").rstrip(b"\r\n") == b"; processed by MmuAcePatcher"
    output_size = total
    if used_tools and not already_processed:
        header = b"; processed by MmuAcePatcher\n"
        trailer = b"; referenced_tools = " + b",".join(str(tool).encode("ascii") for tool in used_tools) + b"\n"
        output_size += len(header) + len(trailer)
        if last_byte not in (b"\n", b"\r"):
            output_size += 1
    else:
        header = b""
        trailer = b""
    return {
        "used_tools": used_tools,
        "already_processed": already_processed,
        "input_size": total,
        "add_tool": add_tool,
        "output_size": output_size,
        "header": header,
        "trailer": trailer,
        "last_byte": last_byte,
    }


def _kobra_scan_job_gcode(path, member=None, declared_size=None, calibration=False):
    with _kobra_open_job_gcode(path, member) as handle:
        return _kobra_scan_gcode_stream(handle, declared_size, calibration)


def _kobra_stream_processed_gcode(handle, plan, emit):
    """Second pass: stream Rinkhals metadata and byte-preserving comment stripping."""
    if plan["header"]:
        emit(plan["header"])
    add_tool = plan["add_tool"]
    last_byte = b""
    for line in handle:
        if not plan["already_processed"] and line.lstrip().startswith(b"; filament_colour_type"):
            body = line.rstrip(b"\r\n")
            ending = line[len(body):]
            if body:
                line = b";" + (b" " * (len(body) - 1)) + ending
        emit(line)
        if add_tool and line.startswith(KOBRA_PREAMBLE):
            emit(KOBRA_FIRST_TOOL)
            add_tool = False
        if line:
            last_byte = line[-1:]
    if plan["trailer"]:
        if plan["input_size"] and last_byte not in (b"\n", b"\r"):
            emit(b"\n")
        emit(plan["trailer"])


def _kobra_upload_gcode_stream(host, filename, source_factory, plan, update_fn=None, cancel_fn=None):
    """Upload a transformed G-code stream without retaining a second full-size copy in RAM."""
    if cancel_fn and cancel_fn():
        raise RuntimeError(_t("Upload cancelled."))
    boundary = "----KobraS1Edition" + uuid.uuid4().hex
    prefix = (
        ("--%s\r\nContent-Disposition: form-data; name=\"root\"\r\n\r\ngcodes\r\n" % boundary).encode("ascii")
        + ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n" % (boundary, filename)).encode("utf-8")
    )
    suffix = ("\r\n--%s--\r\n" % boundary).encode("ascii")
    content_length = len(prefix) + int(plan["output_size"]) + len(suffix)
    conn = http.client.HTTPConnection(host, KOBRA_PORT, timeout=120)
    body_sent = 0
    buffer = bytearray()
    chunk_size = 64 * 1024

    def flush(force=False):
        nonlocal body_sent
        while len(buffer) >= chunk_size or (force and buffer):
            if cancel_fn and cancel_fn():
                raise RuntimeError(_t("Upload cancelled."))
            size = chunk_size if len(buffer) >= chunk_size else len(buffer)
            chunk = bytes(buffer[:size])
            del buffer[:size]
            conn.send(chunk)
            body_sent += len(chunk)
            _kobra_update(update_fn, 1, int(body_sent * 100 / max(1, plan["output_size"])), _t("Uploading G-code…"))

    def emit(data):
        if data:
            buffer.extend(data)
            flush()

    try:
        conn.putrequest("POST", "/server/files/upload")
        conn.putheader("Content-Type", "multipart/form-data; boundary=%s" % boundary)
        conn.putheader("Content-Length", str(content_length))
        conn.putheader("Connection", "close")
        conn.endheaders()
        conn.send(prefix)
        with source_factory() as handle:
            _kobra_stream_processed_gcode(handle, plan, emit)
        flush(force=True)
        if body_sent != plan["output_size"]:
            raise RuntimeError(_t("Internal error: wrong G-code stream length (%d/%d bytes).") % (body_sent, plan["output_size"]))
        conn.send(suffix)
        response = conn.getresponse()
        raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise RuntimeError(_t("Moonraker's answer to the upload is too large."))
        if response.status not in (200, 201):
            raise RuntimeError(_t("Moonraker rejected the upload (HTTP %s): %s") % (response.status, raw.decode("utf-8", "replace")[:500]))
    finally:
        conn.close()
    if cancel_fn and cancel_fn():
        raise RuntimeError(_t("Upload cancelled before the print started."))
    _kobra_update(update_fn, 1, 100, _t("G-code uploaded"))
    return filename


def _kobra_gcode_quote(value):
    """Quote a Rinkhals G-code string argument; remove line breaks/control bytes."""
    text = "".join(ch if ord(ch) >= 32 and ch not in "\r\n" else " " for ch in str(value or ""))
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _kobra_json_array(value):
    if isinstance(value, (list, tuple)):
        return list(value)
    if not isinstance(value, str) or not value.strip():
        return []
    try:
        result = json.loads(value)
    except Exception:
        return []
    return result if isinstance(result, list) else []


def _kobra_prepare_ace_print_mapping(params, snapshot, used_tools):
    """Plan the Rinkhals tool-to-gate map for this sliced plate; no printer I/O.

    Orca's ams_mapping is one tray id per project filament/tool. Rinkhals uses a
    separate ttg_map and tool catalogue; Device-tab AMS status alone does not
    configure it. Never guess a gate for a used tool.
    """
    used_tools = sorted(set(int(tool) for tool in used_tools))
    if any(tool < 0 or tool >= 32 for tool in used_tools):
        raise RuntimeError(_t("The G-code uses a tool number outside the ACE range (T0–T31)."))

    mmu = snapshot.get("mmu", {}) if isinstance(snapshot, dict) else {}
    ttg_map = mmu.get("ttg_map", []) if isinstance(mmu, dict) else []
    ttg_map = list(ttg_map) if isinstance(ttg_map, list) else []
    slots_by_tray = {}
    for unit in snapshot.get("units", []):
        unit_id = _kobra_int(unit.get("id"), -1)
        for row in unit.get("slots", []):
            tray_id = _kobra_int(row.get("tray_id"), unit_id * 4 + _kobra_int(row.get("local_index"), 0))
            slots_by_tray[tray_id] = row

    ams_mapping = _kobra_json_array(getattr(params, "ams_mapping", ""))
    ams_info = _kobra_json_array(getattr(params, "ams_mapping_info", ""))

    # The Rinkhals status endpoint exposes filament_pos but not loaded_gate. mmu.gate
    # is only the *selected* gate and cannot prove which physical spool is in the head.
    # Therefore never start any job while a filament is already loaded.
    if snapshot.get("has_loaded_filament") or _kobra_int(mmu.get("filament_pos"), -1) == 10:
        raise RuntimeError(_t("There is already filament in the toolhead. Unload it with the unload button on the "
                              "Device tab and print again. Rinkhals has no way to tell for certain which slot the "
                              "loaded filament came from."))

    # Without T/CHANGE_TOOL commands Rinkhals can only auto-feed one filament.
    # Use the one explicitly selected by Orca's print dialog; don't infer from
    # an arbitrary first occupied ACE slot.
    if not used_tools:
        active = []
        for index, info in enumerate(ams_info):
            if isinstance(info, dict) and any(info.get(k) for k in ("filamentType", "sourceColor", "filamentId")):
                active.append(index)
        if len(active) > 1:
            raise RuntimeError(
                _t("The G-code has no tool changes, but the project uses several materials, so the right ACE slot "
                   "cannot be determined safely. Slice the project again with the correct filament assignment.")
            )
        if not active:
            raise RuntimeError(
                _t("The G-code selects no tool and the print dialog did not pass exactly one ACE slot. Choose a "
                   "single slot in the print dialog and send again.")
            )
        tool_indices = [(0, active[0])]
        single_tool = True
    else:
        tool_indices = [(tool, tool) for tool in used_tools]
        single_tool = False

    planned = []
    for tool_index, project_index in tool_indices:
        if project_index >= len(ams_mapping):
            raise RuntimeError(_t("Orca passed no ACE mapping for tool T%d. Open the print dialog and assign a slot.") % tool_index)
        try:
            tray_id = int(ams_mapping[project_index])
        except (TypeError, ValueError, OverflowError):
            tray_id = -1
        if tray_id < 0 or tray_id >= 64:
            raise RuntimeError(_t("Tool T%d has no ACE slot assigned (tray=%s).") % (tool_index, tray_id))
        row = slots_by_tray.get(tray_id)
        if row is None or not row.get("present"):
            raise RuntimeError(_t("Tool T%d points to ACE slot %d, which is empty or does not exist.") % (tool_index, tray_id + 1))
        gate = _kobra_int(row.get("gate"), -1)
        if gate < 0:
            raise RuntimeError(_t("The ACE slot for tool T%d could not be determined.") % tool_index)
        planned.append((tool_index, gate, row))

    max_tool = max(tool for tool, _, _ in planned)
    if len(ttg_map) <= max_tool:
        raise RuntimeError(
            _t("Rinkhals has no complete ACE tool map (%d entries, T%d is needed). Open Fluidd/Mainsail → Tool "
               "Mapping, initialise the ACE map and print again.")
            % (len(ttg_map), max_tool)
        )
    gate_count = sum(len(unit.get("slots", [])) for unit in snapshot.get("units", []))
    if not gate_count or any(not isinstance(g, int) or g < 0 or g >= gate_count for g in ttg_map):
        raise RuntimeError(_t("The tool-to-slot map in Rinkhals is invalid. Initialise it in Tool Mapping before "
                              "printing."))

    new_map = list(ttg_map)
    macros = []
    for tool_index, gate, row in planned:
        new_map[tool_index] = gate
        material = str(row.get("type") or "Unknown")
        colour = "#" + _hex_colour(row.get("colour"))[:6]
        temperature = max(0, _kobra_int(row.get("temperature"), 0))
        name = str(row.get("filament_name") or (str(row.get("brand") or "") + " " + material)).strip()
        line = "MMU_SLICER_TOOL_MAP TOOL=%d MATERIAL=%s COLOR=%s TEMP=%d NAME=%s USED=1" % (
            tool_index, _kobra_gcode_quote(material), _kobra_gcode_quote(colour), temperature, _kobra_gcode_quote(name)
        )
        macros.append(line)
    macros.append("MMU_TTG_MAP MAP=" + ",".join(str(int(g)) for g in new_map))

    selected_gate = planned[0][1] if single_tool else None
    if single_tool:
        macros.append("MMU_SELECT GATE=%d" % selected_gate)
    return {
        "used_tools": used_tools,
        "macros": macros,
        "selected_gate": selected_gate,
        "ttg_map": new_map,
        "tool_gates": {str(tool): gate for tool, gate, _row in planned},
        "spools": [(project_index, row) for (_tool, project_index), (_same, _gate, row) in zip(tool_indices, planned)],
    }


def _kobra_wrong_materials(params, plan, match):
    """One line for every used ACE slot whose material differs from the project's; unknown materials are not judged."""
    wanted = _kobra_json_array(getattr(params, "ams_mapping_info", ""))
    lines = []
    for project_index, row in plan["spools"]:
        info = wanted[project_index] if project_index < len(wanted) and isinstance(wanted[project_index], dict) else {}
        need = _kobra_base_material(info.get("filamentType"))
        have = _kobra_base_material((match(row) or {}).get("type")) or _kobra_slot_product(row)[0]
        # Nylons are labelled loosely (PA, PA6, PAHT), so they count as one material here.
        if need and have and need != have and not (need.startswith("PA") and have.startswith("PA")):
            lines.append(_t("Filament %d in the project is %s, but slot %d holds %s (%s).") % (
                project_index + 1, need, row["gate"] + 1, have, row.get("filament_name") or row.get("type")))
    return lines


def _kobra_apply_ace_print_mapping(host, plan):
    """Commit and read back Rinkhals' tool metadata/gate map before print start."""
    macros = plan.get("macros") or []
    if not macros:
        return
    for macro in macros:
        # One request per macro: Rinkhals re-joins multi-macro scripts without quotes and truncates "PLA Matte" to "PLA".
        _kobra_post(host, "/printer/gcode/script", {"script": macro}, 60)
    expected_map = plan.get("ttg_map")
    selected_gate = plan.get("selected_gate")
    deadline = time.monotonic() + 6.0
    last_mmu = {}
    while True:
        result = _kobra_http(host, "GET", "/server/mmu-ace", timeout=8)
        status = result.get("status", result) if isinstance(result, dict) else {}
        last_mmu = status.get("mmu", {}) if isinstance(status, dict) else {}
        map_ok = expected_map is None or list(last_mmu.get("ttg_map") or []) == list(expected_map)
        selected_ok = selected_gate is None or _kobra_int(last_mmu.get("gate"), -1) == selected_gate
        if map_ok and selected_ok:
            if _kobra_int(last_mmu.get("filament_pos"), -1) == 10:
                raise RuntimeError(_t("Filament was loaded into the toolhead while the ACE map was being set. The "
                                      "print was not started."))
            break
        if time.monotonic() >= deadline:
            if not map_ok:
                raise RuntimeError(_t("Rinkhals did not confirm the new tool-to-slot map. The print was not started."))
            raise RuntimeError(_t("Rinkhals did not confirm the selected ACE slot. The print was not started."))
        time.sleep(0.25)


KOBRA_IDLE_PRINT_STATES = frozenset(("standby", "complete", "cancelled", "error"))


def _kobra_require_idle(host, operation="start a print"):
    """Require a known idle Klipper state; unknown states fail closed."""
    state = _kobra_print_state(host)
    if state not in KOBRA_IDLE_PRINT_STATES:
        raise RuntimeError(_t("Cannot %s while the printer's state is %s. It must be idle "
                              "(standby/complete/cancelled/error).") %
                           (_t(operation), state or _t("unknown")))


def _kobra_require_lan_mode(host):
    if any("not in lan mode" in str(item).lower() for item in _kobra_server_info(host).get("warnings") or []):
        raise RuntimeError(_t("Rinkhals needs LAN Mode turned on in the printer to start a print."))


def _kobra_set_light(host, on):
    _kobra_http(host, "POST", "/machine/device_power/device", query={"device": KOBRA_LIGHT, "action": "on" if on else "off"})


def _kobra_start_print(host, filename, leveling=False, timelapse=False):
    """Same start as /printer/print/start, plus Orca's switches. An unpatched Rinkhals ignores the leveling argument."""
    timelapse = bool(timelapse)
    try:
        _kobra_timelapse(host, timelapse)
    except Exception as exc:  # a missing film is no reason to refuse the print
        _kobra_log("Timelapse not set: %s" % exc)
    script = 'SDCARD_PRINT_FILE FILENAME="%s" AUTO_LEVELING=%d' % (filename.replace('"', ""), bool(leveling))
    try:
        answer = _kobra_post(host, "/printer/gcode/script", {"script": script}, 90)
        if leveling and answer != "auto_leveling=1":
            _kobra_notify(_t("The print started, but Rinkhals did not accept Orca's bed levelling choice. Rinkhals' "
                             "own setting is used; the patched kobra.py is needed."))
    except RuntimeError as exc:
        if "10101" in str(exc):
            raise RuntimeError(_t("The printer is still holding the previous print job (code 10101, a known firmware "
                                  "bug after a stopped print). Turn the printer off and on, then send the print "
                                  "again.")) from exc
        raise
    try:
        _kobra_set_light(host, True)  # Orca opens the Device tab now; the camera needs light
    except Exception as exc:
        _kobra_log("The light was not turned on: %s" % exc)
    if timelapse:
        try:
            timelapse = not _kobra_timelapse(host)  # the printer's own software may have switched it off for this print
        except Exception as exc:
            _kobra_log("Timelapse not checked: %s" % exc)
        if timelapse:
            _kobra_notify(_t("The print started, but the printer did not confirm that it is recording a timelapse."))


def _kobra_store_queued_job(host, filename, plan):
    manifest = {
        "host": host,
        "filename": filename,
        "created_at": time.time(),
        "ttg_map": list(plan.get("ttg_map") or []),
        "selected_gate": plan.get("selected_gate"),
        "tool_gates": dict(plan.get("tool_gates") or {}),
        "used_tools": list(plan.get("used_tools") or []),
    }
    with KOBRA_LOCK:
        KOBRA_RUNTIME.setdefault("queued_jobs", {})[filename] = manifest


def _kobra_forget_queued_job(filename):
    with KOBRA_LOCK:
        KOBRA_RUNTIME.setdefault("queued_jobs", {}).pop(filename, None)


def _kobra_get_queued_job(host, filename):
    with KOBRA_LOCK:
        manifest = KOBRA_RUNTIME.setdefault("queued_jobs", {}).get(filename)
    if not manifest or manifest.get("host") != host:
        raise RuntimeError(_t("This file was not sent and mapped by Kobra S1 ACE Pro Integration in this OrcaSlicer "
                              "session. Send it again from OrcaSlicer."))
    if time.time() - float(manifest.get("created_at", 0)) > 2 * 60 * 60:
        raise RuntimeError(_t("This file's mapping has expired. Send it again from OrcaSlicer to refresh the ACE map."))
    return manifest


def _kobra_validate_queued_job(host, manifest):
    snapshot = _kobra_snapshot(host)
    if snapshot.get("has_loaded_filament"):
        raise RuntimeError(_t("There is filament in the toolhead. Unload it before starting a file from the "
                              "printer's storage."))
    mmu = snapshot.get("mmu", {})
    current_map = list(mmu.get("ttg_map") or [])
    if current_map != list(manifest.get("ttg_map") or []):
        raise RuntimeError(_t("The tool-to-slot map has changed since the file was sent. Send the file again from "
                              "OrcaSlicer."))
    rows = {int(row.get("gate", -1)): row for unit in snapshot.get("units", []) for row in unit.get("slots", [])}
    for tool, gate in (manifest.get("tool_gates") or {}).items():
        row = rows.get(int(gate))
        if row is None or not row.get("present"):
            raise RuntimeError(_t("Tool T%s now points to ACE slot %s, which is empty or unavailable. Refill the "
                                  "slot and send the file again.") % (tool, int(gate) + 1))
    selected_gate = manifest.get("selected_gate")
    if selected_gate is not None and _kobra_int(mmu.get("gate"), -1) != int(selected_gate):
        raise RuntimeError(_t("The selected ACE slot does not match the mapping saved with the file. Send the file "
                              "again from OrcaSlicer."))
    return snapshot


# Commands that move the printer: only while no print is running, one at a time.
KOBRA_MOTION = frozenset(("home", "move", "extrude", "load", "unload", "calibrate"))
KOBRA_URGENT = frozenset(("stop", "pause", "resume", "light"))  # never queued behind G-code that may block
KOBRA_MAX_K = 0.2  # the firmware refuses more
KOBRA_LOCAL = frozenset(("noop", "k_table", "k_change", "k_save", "version"))  # these change nothing on the printer
KOBRA_LONG = {"home": "homing", "load": "loading filament", "unload": "unloading filament", "calibrate": "calibrating"}


class KobraS1Agent(orca.printer_agent.PrinterAgentBase):
    """Native OrcaSlicer Device-tab agent backed directly by Rinkhals Moonraker."""
    def __init__(self):
        super().__init__()
        self._callbacks = {}
        self._lock = threading.RLock()
        self._motion_lock = threading.Lock()
        self._quick_lock = threading.Lock()
        self._urgent_lock = threading.Lock()
        self._busy = ""  # name of a long operation in progress (homing, ACE, calibration)
        self._wake = threading.Event()
        self.host = ""
        self.dev_id = ""
        self.selected = ""
        self._stop = threading.Event()
        self._thread = None
        self._snapshot = None
        self._profiles = []
        self._sync_request = None
        self._sync_round = int(time.time()) % 10_000_000  # never repeats a number saved in an older project
        self._sync_notice = ('', 0.0)
        self._sync_deadline = 0.0
        self._sync_thread = None
        self._agent_checked = False
        self._introduce = True  # tell Orca once per connection that the ACE can dry
        self._thumbnail = (None, "", 0)  # (file and print it belongs to, URL, failed attempts)
        self._shown = (None, 0.0)  # (status, time) last sent to Orca
        self._send_all_until = 0.0
        self._noted = None  # last printer message shown to the user
        self._paused_at = None  # when a pause that nobody has explained yet began
        self._pause_sent = -60.0  # when Orca's own pause button was last used
        self._last = None  # (host, time, snapshot) of the previous reading
        self._timelapse = (None, False)  # (print state it was read for, switch)
        self._forget_errors()
        with KOBRA_LOCK:
            KOBRA_RUNTIME["agent"] = self

    def get_name(self):
        return KOBRA_AGENT_NAME

    def get_agent_info(self):
        return orca.printer_agent.AgentInfo(KOBRA_AGENT_ID, KOBRA_AGENT_NAME, KOBRA_EDITION_VERSION,
                                            "Anycubic Kobra S1 through local Rinkhals/Moonraker; no cloud, no Spoolman")

    def _store_callback(self, key, fn):
        with self._lock:
            self._callbacks[key] = fn
        return KOBRA_OK

    def set_on_ssdp_msg_fn(self, fn): return self._store_callback("ssdp", fn)
    def set_on_local_connect_fn(self, fn): return self._store_callback("local_connect", fn)
    def set_on_local_message_fn(self, fn): return self._store_callback("local_message", fn)
    def set_on_message_fn(self, fn): return self._store_callback("message", fn)
    def set_on_user_message_fn(self, fn): return self._store_callback("user_message", fn)
    def set_on_printer_connected_fn(self, fn): return self._store_callback("printer_connected", fn)
    def set_on_subscribe_failure_fn(self, fn): return self._store_callback("subscribe_failure", fn)
    def set_server_callback(self, fn): return self._store_callback("server_error", fn)

    def set_queue_on_main_fn(self, fn):
        return self._store_callback("queue_on_main", fn)

    def _emit(self, key, *args):
        with self._lock:
            fn = self._callbacks.get(key)
            queue = self._callbacks.get("queue_on_main")
        if not fn:
            return
        try:
            invoke = lambda: fn(*args)
            queue(invoke) if queue else invoke()
        except Exception as exc:
            _kobra_log("callback %s: %s" % (key, exc))

    def _announce(self, host):
        with self._lock:
            callback = self._callbacks.get("ssdp")
        if callback:
            payload = {"dev_name": "Anycubic Kobra S1", "dev_id": host, "dev_ip": host,
                       "dev_type": "Anycubic Kobra S1", "dev_signal": "0", "connect_type": "lan",
                       "bind_state": "free", "sec_link": "secure", "ssdp_version": "v1"}
            try:
                callback(json.dumps(payload))
            except Exception as exc:
                _kobra_log("announce: %s" % exc)

    def start_discovery(self, start, sending):
        # NetworkAgent may call discovery outside the UI thread. Do not query
        # orca.host/presets here; connect_printer already resolved the host.
        if start and self.host:
            self._announce(self.host)
        return True

    def _preset_host(self):
        try:
            bundle = orca.host.preset_bundle()
            preset = bundle.current_printer_preset()
            raw = _kobra_preset_value(preset, "print_host", "")
            return _kobra_host(raw)
        except Exception:
            return ""

    def get_user_selected_machine(self):
        return self.selected

    def set_user_selected_machine(self, dev_id):
        self.selected = str(dev_id or "")
        return KOBRA_OK

    def bind_detect(self, dev_ip, sec_link, detect):
        host = _kobra_host(dev_ip)
        detect.dev_id = host
        detect.dev_name = "Anycubic Kobra S1"
        detect.model_id = "Anycubic Kobra S1"
        detect.version = "Rinkhals"
        detect.connect_type = "lan"
        detect.bind_state = "free"
        return KOBRA_OK

    # PrinterAgentPluginCapabilityTrampoline marks these interface methods as pure
    # Python overrides even where IPrinterAgent's C++ interface provides defaults.
    # Local Rinkhals does not use cloud binding or certificates, so they are safe no-ops.
    def check_cert(self):
        return KOBRA_OK

    def install_device_cert(self, dev_id, lan_only):
        return None

    def ping_bind(self, ping_code):
        return KOBRA_OK

    def bind(self, dev_ip, dev_id, dev_model, sec_link, timezone, improved, update_fn):
        return KOBRA_OK

    def unbind(self, dev_id):
        return KOBRA_OK

    def request_bind_ticket(self):
        return (KOBRA_OK, "")


    def connect_printer(self, params):
        _kobra_read_language()
        host = _kobra_host(getattr(params, "host", "") or getattr(params, "dev_ip", "") or self._preset_host())
        if not host:
            return KOBRA_ERR_INVALID_HANDLE
        try:
            # connect_printer is called by OrcaSlicer on the UI thread; getaddrinfo is an audited
            # event and allows Orca to present its network permission dialog before worker I/O.
            _kobra_request_host_access(host)
        except Exception as exc:
            _kobra_log("No network permission: %s" % exc)
            return KOBRA_ERR_CONNECT
        self.host = host
        self.dev_id = str(getattr(params, "dev_id", "") or host)
        self.selected = self.dev_id
        self._profiles = _kobra_local_profile_catalog()
        if self._profiles and not any(profile["parent_id"] for profile in self._profiles):
            threading.Thread(target=_kobra_notify, name="kobra-s1-catalog-check", daemon=True, args=(
                _t("The Anycubic preset library could not be read (an OrcaSlicer update may have changed it). "
                   "Syncing will not pick presets."),)).start()
        _kobra_load_mappings()
        self._start_worker()
        return KOBRA_OK

    def _start_worker(self):
        self._stop.set()  # the old loop checks this before it publishes anything; never wait for it on the UI thread
        self._stop = threading.Event()
        self._introduce = True
        self._forget_errors()
        self._wake.set()
        self._thread = threading.Thread(target=self._poll_loop, args=(self._stop,), name="kobra-s1-device", daemon=True)
        self._thread.start()

    def disconnect_printer(self):
        self._stop.set()
        self._snapshot = None
        with KOBRA_LOCK:
            KOBRA_RUNTIME["queued_jobs"] = {}
        self.host = ""
        self.dev_id = ""
        return KOBRA_OK

    def on_load(self):
        # Avoid host preset reads during plugin materialization; connect_printer runs on the UI thread.
        pass

    def on_unload(self):
        self.disconnect_printer()
        KOBRA_TRAY.close()
        with KOBRA_LOCK:
            if KOBRA_RUNTIME.get("agent") is self:
                KOBRA_RUNTIME["agent"] = None

    def on_lifecycle_event(self, event, ctx):
        """Warn once when a Kobra S1 preset still uses another agent: the buttons then never reach this plugin."""
        if self._callbacks.get("ssdp"):
            return  # Orca is using this agent right now
        if self._agent_checked or threading.current_thread() is not threading.main_thread():
            return
        try:
            preset = orca.host.preset_bundle().current_printer_preset()
            if "Kobra S1" not in str(_kobra_preset_value(preset, "printer_model", "") or preset.name):
                return
            agent = str(_kobra_preset_value(preset, "printer_agent", "") or "")
        except Exception:
            return  # presets are not ready yet; the next event tries again
        _kobra_read_language()
        self._agent_checked = True
        if agent != KOBRA_AGENT_ID:
            text = (_t("The plugin is not in use because the printer preset has a different agent (%s). Choose: "
                       "Printer settings → Basic information → Advanced → Printer Agent → “%s” and save the preset.") % (agent or _t("default"), KOBRA_AGENT_NAME))
            threading.Thread(target=_kobra_notify, args=(text,), name="kobra-s1-agent-check", daemon=True).start()

    def _poll_loop(self, stop):
        first, failures = True, 0
        host = self.host  # pin this worker to the connection it was created for
        while not stop.is_set() and host:
            try:
                if first:
                    _kobra_server_info(host)
                snapshot = _kobra_snapshot(host)
                # A reconnect may have replaced this worker while its HTTP call
                # was in flight. Never let an old host overwrite the new status.
                if stop.is_set() or self.host != host:
                    break
                self._snapshot, failures = snapshot, 0
                if first:
                    self._emit("local_connect", 0, self.dev_id, "0")
                    self._emit("printer_connected", self.dev_id)
                    first = False
                self._check_errors(snapshot)
                self._push_status(snapshot, routine=True)
                self._pass_on_message(snapshot)
            except Exception as exc:
                failures += 1
                if failures in (1, 3):
                    _kobra_log("Reading printer %s failed: %s" % (host, exc))
                if failures >= 3 and not stop.is_set():
                    self._snapshot = None  # do not sync or act on spools that may have been changed meanwhile
            self._wake.wait(1.5)
            self._wake.clear()

    def refresh(self):
        self._wake.set()

    def _thumbnail_url(self, snapshot):
        key = (snapshot.get("filename"), snapshot.get("state") in ("printing", "paused"))
        known, url, failed = self._thumbnail
        if known != key:
            failed = 0
        if key[0] and (known != key or 0 < failed < 5):  # the metadata may appear a moment after the upload
            try:
                url, failed = _kobra_thumbnail(self.host, key[0]), 0
            except Exception as exc:
                url, failed = "", failed + 1
                _kobra_log("No thumbnail: %s" % exc)
        self._thumbnail = (key, url if key[0] else "", failed)
        return self._thumbnail[1]

    def _forget_errors(self):
        self._errors = []  # the printer's errors, oldest first
        self._errors_seen = None  # the printer's time of the newest one; None = the old ones were not read yet
        self._errors_due = 0.0
        self._errors_state = None
        self._journal = ([], [])  # (errors, entries) on Orca's HMS page
        self._told = -60.0  # when the user was last told that a command failed

    def _check_errors(self, snapshot):
        """Notify about new printer errors and keep the list for Orca's HMS page."""
        now, first = time.monotonic(), self._errors_seen is None
        if now >= self._errors_due or snapshot["state"] != self._errors_state:
            self._errors_due, self._errors_state = now + KOBRA_ERROR_SECONDS, snapshot["state"]
            try:
                found = _kobra_read_errors(self.host, 1000 if first else 50)
            except Exception as exc:
                _kobra_log("The printer's console was not read: %s" % exc)
                return
            seen = self._errors_seen or 0.0
            self._errors_seen = max([seen] + [error["time"] for error in found])
            for error in found:
                if error["time"] <= seen:
                    continue
                last = next((old for old in reversed(self._errors) if (old["code"], old["text"]) == (error["code"], error["text"])), None)
                if last and error["time"] - last["last"] < 60:  # the firmware repeats itself
                    last["last"] = error["time"]
                    continue
                self._errors.append({**error, "last": error["time"]})
                if not first and now - self._told > 10:  # a refused command has its own message
                    _kobra_notify(_t("Printer error at %s. %s") % (time.strftime("%H:%M", time.localtime(error["time"])), _kobra_error_text(error)))
        recent = [error for error in self._errors if error["time"] > time.time() - KOBRA_JOURNAL_SECONDS][-KOBRA_JOURNAL_SIZE:]
        if recent != self._journal[0]:
            shown = _kobra_write_journal(self.dev_id, recent)
            self._journal = ([dict(error) for error in recent], [_kobra_hms_item(error)[0] for error in reversed(recent)] if shown else [])

    def _timelapse_on(self, snapshot):
        """Read again only when a print starts or ends."""
        key = (self.host, snapshot.get("filename"), snapshot.get("state") in ("printing", "paused"))
        if self._timelapse[0] != key:
            on = False
            try:
                on = _kobra_timelapse(self.host)
            except Exception as exc:
                _kobra_log("No timelapse state: %s" % exc)
            self._timelapse = (key, on)
        return self._timelapse[1]

    def _push_status(self, snapshot, routine=False):
        """Send the status to Orca, which writes every one to its log twice; a routine one is left out when nothing changed."""
        snapshot["timelapse"] = self._timelapse_on(snapshot)
        payload = _kobra_device_payload(snapshot, self._profiles, KOBRA_RUNTIME.get("mappings", {}), self._sync_round)
        payload["print"]["thumbnail_url"] = self._thumbnail_url(snapshot)
        payload["print"]["hms"] = self._journal[1]
        now, (shown, sent) = time.monotonic(), self._shown
        if (routine and not self._introduce and payload["print"] == shown and now >= self._send_all_until
                and now - sent < KOBRA_REPEAT_SECONDS):
            return
        self._shown = (payload["print"], now)
        if self._introduce:
            # Orca reads the "remote drying" flag (fun2 bit 5) only from a status in Bambu's newer protocol. The four
            # empty fields select it and change nothing else; the ordinary status right after switches back.
            self._introduce = False
            self._message({"print": {**payload["print"], "cfg": "", "fun": "", "aux": "", "stat": "", "fun2": "20"}})
        self._message(payload)

    def _pass_on_message(self, snapshot):
        """Show what ended, and why the printer paused or failed, once."""
        host, seen, old = self._last or ("", 0.0, None)
        self._last = (self.host, time.time(), snapshot)
        if old and host == self.host:
            for text in _kobra_news(old, snapshot, time.time() - seen):
                _kobra_notify(text)
            self._explain_pause(old, snapshot)
        note = (snapshot.get("state"), snapshot.get("message"))
        if note != self._noted:
            self._noted = note
            if note[1] and note[0] in ("paused", "error"):
                _kobra_notify(_t("The printer %s: %s") % (_t("paused the print") if note[0] == "paused" else _t("reports an error"), note[1][:300]))

    def _explain_pause(self, old, snapshot):
        """Report a pause that came neither from Orca nor with a message or an error code."""
        now = time.monotonic()
        if snapshot["state"] != "paused":
            self._paused_at = None
        elif old["state"] == "printing" and now - self._pause_sent > 60:
            self._paused_at = now
        if self._paused_at is None or now - self._paused_at < KOBRA_PAUSE_SECONDS:
            return  # an error code may still follow
        self._paused_at = None
        if snapshot.get("message") or any(error["last"] > time.time() - 60 for error in self._errors):
            return  # already reported with its reason
        text = _t("The print is paused at %d%%, layer %d of %d.") % (snapshot["progress"], snapshot["layer"], snapshot["total_layers"])
        row = next((row for row in snapshot["slots"] if row["tray_id"] == snapshot["loaded_tray"]), None)
        if row and row["status"] == 0:
            text += " " + _t("Slot %d is empty, so the filament has probably run out.") % (row["gate"] + 1)
        else:
            text += " " + _t("The printer gave no error code. It was not paused from Orca, but on the printer's screen, "
                             "in Mainsail or by the printer itself; look at the print before resuming.")
        _kobra_notify(text)

    def _message(self, payload):
        self._emit("local_message", self.dev_id or self.host, json.dumps(payload))

    def get_filament_sync_mode(self):
        try:
            return orca.printer_agent.FilamentSyncMode.Pull
        except Exception:
            return None

    def _knows_profile(self, name):
        """Worker thread only. The preset may have been created after the last sync."""
        if not any(profile["name"] == name for profile in self._profiles):
            try:
                _kobra_call_on_ui(self._refresh_profiles)
            except Exception:
                pass  # Orca is busy; the known presets still count
        return any(profile["name"] == name for profile in self._profiles)

    def _refresh_profiles(self):
        """Pick up presets added or edited since the connection. UI thread only."""
        try:
            self._profiles = _kobra_local_profile_catalog() or self._profiles
        except Exception as exc:
            _kobra_log("The preset list was not refreshed: %s" % exc)

    def fetch_filament_info(self, dev_id, sync_mode=None):
        # Orca calls this on the UI thread right before it reads the trays (the sync button, the print dialog).
        _kobra_read_language()
        if not self.host:
            self.connect_printer(None)  # the agent was selected but Orca has not connected it yet
        snapshot = self._snapshot
        if not snapshot and self.host:
            try:
                snapshot = self._snapshot = _kobra_snapshot(self.host)
            except Exception as exc:
                _kobra_log("Sync: the ACE could not be read from %s: %s" % (self.host, exc))
        if not snapshot:
            return False
        if threading.current_thread() is threading.main_thread():
            self._refresh_profiles()
        # Orca may read the trays from the previous status or from this one, so a sync can carry either number.
        sync_round = self._sync_round
        self._sync_round += 1
        payload = _kobra_device_payload(snapshot, self._profiles, KOBRA_RUNTIME.get("mappings", {}), self._sync_round)
        with self._lock:
            deliver = self._callbacks.get("local_message")
        if deliver and threading.current_thread() is threading.main_thread():
            deliver(self.dev_id or self.host, json.dumps(payload))  # must arrive before Orca reads the trays
            before = _kobra_project_marks()
        else:
            self._message(payload)
            before = None
        _kobra_log("Sync: trays passed on %s" % ", ".join(
            tray["tray_info_idx"] or "-" for unit in payload["print"].get("ams", {}).get("ams", []) for tray in unit["tray"]))
        self._watch_native_sync(snapshot, before, sync_round)
        return True

    def _watch_native_sync(self, snapshot, before, sync_round):
        with self._lock:
            self._sync_request = (snapshot, before, sync_round)
            self._sync_deadline = time.monotonic() + KOBRA_SYNC_WATCH_SECONDS
            if self._sync_thread and self._sync_thread.is_alive():
                return
            self._sync_thread = threading.Thread(target=self._finish_native_sync, name="kobra-s1-sync", daemon=True)
            self._sync_thread.start()

    def _matcher(self):
        return _kobra_matcher(self._profiles, KOBRA_RUNTIME.get("mappings", {}))

    def _unresolved(self, snapshot):
        mappings = KOBRA_RUNTIME.get("mappings", {})
        result = {}
        for row in snapshot.get("slots", []):
            if row.get("present"):
                profile, reason = _kobra_match_profile(row, self._profiles, mappings)
                if profile is None:
                    result[int(row["gate"]) + 1] = (row, reason)
        return result

    def _finish_native_sync(self):
        # After Orca has put factory presets into the project, select the HS presets. Then, for spools that need
        # a manual choice, remember the preset the user picks in the project's filament list.
        request, open_slots, last, done_sync = None, {}, None, False
        while self.host and time.monotonic() < self._sync_deadline:
            if request is not self._sync_request:
                request, last, done_sync = self._sync_request, None, False
                open_slots = self._unresolved(request[0])
                text = "; ".join("slot %d: %s" % (n, reason) for n, (_row, reason) in sorted(open_slots.items()))
                if text and (text != self._sync_notice[0] or time.monotonic() - self._sync_notice[1] >= 60):
                    self._sync_notice = (text, time.monotonic())
                    _kobra_notify(_t("The current preset was kept — %s. Choose the filament in the project or with "
                                     "the pencil next to the spool on the Device tab; the choice will be remembered.") % text)
            time.sleep(0.5)
            snapshot, before, sync_round = request
            try:
                current, marks = _kobra_call_on_ui(lambda: (
                    list(orca.host.preset_bundle().current_filament_preset_names()),
                    [] if done_sync or before is None else _kobra_project_marks()))
            except Exception:
                continue  # Orca is busy (for example showing the sync dialog)
            if request is not self._sync_request:
                continue
            if not done_sync:
                trays = _kobra_synced_trays(before, marks, sync_round)
                if trays:
                    done_sync, last = True, None
                    plan = _kobra_native_sync_plan(snapshot, self._profiles, KOBRA_RUNTIME.get("mappings", {}), trays)
                    try:
                        done = _kobra_set_project_filaments(plan, current) if plan else []
                        _kobra_log("Presets set after Orca's sync: %s" % ", ".join(done))
                    except Exception as exc:
                        _kobra_notify(_t("The presets were not set after the sync: %s") % exc)
                    if open_slots and any(index != tray_id for index, tray_id in trays.items()):
                        open_slots = {}  # project slots no longer follow the ACE slots, so a choice there proves nothing
                        _kobra_notify(_t("The project's filaments are in a different order than the ACE slots. "
                                         "Choose the preset for the unrecognised spool with the pencil on the Device "
                                         "tab."))
                    continue
            if done_sync and not open_slots:
                return
            changed = [] if last is None or len(last) != len(current) else [
                i + 1 for i, name in enumerate(current) if name != last[i]]
            last = current
            if len(changed) == 1 and changed[0] in open_slots and self._knows_profile(current[changed[0] - 1]):
                self._remember(open_slots.pop(changed[0])[0], current[changed[0] - 1])

    def _remember(self, row, name):
        label = _kobra_own_code(row) or str(row.get("filament_name") or row.get("type") or "?")
        try:
            _kobra_save_mapping(row, name)
            _kobra_notify(_t("Remembered: “%s” → %s") % (label, name) if name else _t("The remembered choice for “%s” was removed.") % label)
        except Exception as exc:
            _kobra_notify(_t("The choice for “%s” was not saved: %s") % (label, exc))

    def get_camera_stream_mode(self):
        try:
            return orca.printer_agent.CameraStreamMode.HTTP
        except Exception:
            return None

    def get_camera_url(self):
        return "http://%s/webcam/?action=stream" % self.host if self.host else ""

    def command_start_camera(self, dev_id):
        return KOBRA_OK

    def send_message(self, dev_id, json_str, qos, flag):
        return self.send_message_to_printer(dev_id, json_str, qos, flag)

    def send_message_to_printer(self, dev_id, json_str, qos, flag):
        command = _kobra_parse_device_message(json_str)
        if command.get("kind") == "invalid":
            return KOBRA_ERR_INVALID_RESULT
        if command.get("kind") == "unsupported":
            return KOBRA_ERR_UNSUPPORTED
        if not self.host:
            return KOBRA_ERR_CONNECT
        if self._busy and command["kind"] in KOBRA_MOTION:
            _kobra_notify(_t("Please wait, the printer is still busy: %s.") % _t(self._busy))
            return KOBRA_OK
        self._busy = self._busy or KOBRA_LONG.get(command["kind"], "")
        threading.Thread(target=self._run_device_command, args=(command,), name="kobra-s1-command", daemon=True).start()
        return KOBRA_OK

    def command_axis_control(self, dev_id, axis, unit, input_val, speed, is_core_xy, supports_mqtt, sequence_id, lan_mode):
        # Orca does not know this model and would mirror Y and Z as on a bed slinger; the Kobra S1 is CoreXY.
        value = float(input_val) * float(unit)
        if axis not in ("X", "Y", "Z", "E") or not self.host:
            return KOBRA_ERR_UNSUPPORTED if self.host else KOBRA_ERR_CONNECT
        script = "M83\nG0 E%.1f F%d" % (value, speed) if axis == "E" else "G91\nG1 %s%.1f F%d\nG90" % (axis, value, speed)
        return self.send_message_to_printer(dev_id, json.dumps({"print": {"command": "gcode_line", "param": script}}), 0, 0)

    def command_ams_refresh_rfid(self, dev_id, ams_id, slot_id, sequence_id, lan_mode):
        self.refresh()  # the ACE reads tags by itself; fetch its current state
        return KOBRA_OK

    def _gcode(self, script, timeout=120):
        _kobra_post(self.host, "/printer/gcode/script", {"script": script}, timeout)

    def _relative(self, script, restore):
        """Klipper drops the rest of a script after an error, so a refused move would leave relative mode on."""
        try:
            self._gcode(script + "\n" + restore, 60)
        except Exception:
            try:
                self._gcode(restore, 10)
            except Exception as exc:
                _kobra_log("%s failed: %s" % (restore, exc))
            raise

    def _run_device_command(self, command):
        # Motion may take minutes; the lamp, fans, temperatures, pause and stop must keep working meanwhile.
        kind = command["kind"]
        if kind in KOBRA_LOCAL:
            try:
                self._execute(command)
            except Exception as exc:
                _kobra_log("%s: %s" % (kind, exc))
            return
        with (self._motion_lock if kind in KOBRA_MOTION else self._urgent_lock if kind in KOBRA_URGENT else self._quick_lock):
            done = False
            try:
                self._execute(command)
                done = True
            except Exception as exc:
                if isinstance(exc, (OSError, http.client.HTTPException)):
                    exc = _t("no answer from the printer (%s)") % exc
                self._told = time.monotonic()
                _kobra_notify(_t("The command was not carried out: %s") % exc)
            finally:
                if kind in KOBRA_LONG:
                    self._busy = ""
            self._report(command if done else {})

    def _report(self, command):
        """Show the printer's real state after a command."""
        if not self.host:
            return
        try:
            snapshot = self._snapshot = _kobra_snapshot(self.host)
        except Exception as exc:
            _kobra_log("Reading after the command failed: %s" % exc)
            return
        if command.get("kind") == "speed" and abs(snapshot["speed_pct"] - command["pct"]) > 1:
            _kobra_notify(_t("The printer did not change the print speed (still %d%%).") % snapshot["speed_pct"])
        self._send_all_until = time.monotonic() + KOBRA_ANSWER_SECONDS
        self._push_status(snapshot)

    def _set_refill(self, on):
        """The printer's own switch, as in Anycubic Slicer. Rinkhals also adds the spare spools to a print by these groups."""
        path = "/printer/filament_hub/"
        _kobra_post(self.host, path + "set_config", {"auto_refill": int(on)})
        if _kobra_int(_kobra_http(self.host, "GET", path + "get_config", timeout=8).get("auto_refill"), -1) != int(on):
            raise RuntimeError(_t("The printer did not change the auto refill setting."))
        groups = _kobra_refill_groups((self._snapshot or {}).get("slots", []), self._matcher())
        self._gcode("MMU_ENDLESS_SPOOL GROUPS=%s" % ",".join(str(group if on else 0) for group in groups))
        if on and not any(groups):
            _kobra_notify(_t("Auto refill is on, but the ACE does not hold two spools with the same preset and "
                             "colour right now."))

    def _dry(self, unit, on, temp, hours):
        if on:
            if self._busy:
                raise RuntimeError(_t("Please wait, the printer is still busy: %s.") % _t(self._busy))
            if not 35 <= temp <= KOBRA_MAX_DRY:
                raise RuntimeError(_t("The ACE Pro dries at %d°C at most. Set a lower temperature.") % KOBRA_MAX_DRY)
            if not 1 <= hours <= 24:
                raise RuntimeError(_t("The drying time must be between 1 and 24 hours."))
            _kobra_require_idle(self.host, "start drying")
        body = {"id": unit, "duration": hours * 60, "temp": temp, "fan_speed": 0} if on else {"id": unit}
        _kobra_post(self.host, "/server/filament_hub/%s_drying" % ("start" if on else "stop"), body)
        end = time.monotonic() + 15
        while time.monotonic() < end:
            status = _kobra_http(self.host, "GET", "/printer/objects/query", query={"filament_hub": ""}, timeout=5).get("status") or {}
            hubs = (status.get("filament_hub") or {}).get("filament_hubs") or []
            if any(_kobra_int(hub.get("id"), -1) == unit and _kobra_dryer(hub)["active"] == on for hub in hubs):
                return
            time.sleep(1)
        raise RuntimeError(_t("The ACE did not confirm that drying started. Check the printer's screen.") if on else
                           _t("The ACE did not confirm that drying stopped. Check the printer's screen."))

    def _execute(self, command):
        kind = command["kind"]
        if kind in KOBRA_MOTION:
            state = _kobra_print_state(self.host)
            if state not in KOBRA_IDLE_PRINT_STATES:
                raise RuntimeError(_t("Movement, calibration and the ACE only work while nothing is printing (state: "
                                      "%s).") % (state or _t("unknown")))
        if kind == "light":
            _kobra_set_light(self.host, command["on"])
        elif kind == "timelapse":
            self._timelapse = (self._timelapse[0], _kobra_timelapse(self.host, command["on"]))
        elif kind == "stop":
            self._stop_print()
        elif kind in ("pause", "resume"):
            if kind == "pause":
                self._pause_sent = time.monotonic()
            _kobra_http(self.host, "POST", "/printer/print/" + kind, timeout=30)
        elif kind == "home":
            self._gcode("G28 Z" if command["axes"] == "z" else "G28", 120)
        elif kind == "move":
            axis = command["axis"].upper()
            self._relative("G91\nG1 %s%.3f F%d" % (axis, command["distance"], 600 if axis == "Z" else 3000), "G90")
        elif kind == "extrude":
            self._relative("M83\nG1 E%.1f F300" % command["distance"], "M82")
        elif kind == "load":
            unit = next((u for u in (self._snapshot or {}).get("units", []) if u["id"] == command["unit"]), None)
            if unit is None:
                raise RuntimeError(_t("ACE unit %s was not found.") % command["unit"])
            self._load_gate(unit["first_gate"] + command["slot"])
        elif kind == "unload":
            self._gcode("MMU_UNLOAD", 900)
            if not self._wait_filament(lambda loaded, _gate: not loaded):
                raise RuntimeError(_t("The printer did not confirm that the filament was unloaded. %s") % self._mmu_message("MMU_UNLOAD"))
            self._nozzle_off()
        elif kind == "fan":
            # GoKlipper's M106 ignores P, so "M106 P2" would drive the part fan; address the side fans by name.
            if command["fan"] == 1:
                self._gcode("M106 S%d" % command["pwm"])
            else:
                self._gcode("SET_FAN_SPEED FAN=%s SPEED=%.2f" % (KOBRA_SIDE_FANS[command["fan"]], command["pwm"] / 255))
        elif kind == "speed":
            self._gcode("M220 S%d" % command["pct"])
        elif kind == "temp":
            self._gcode("M%d S%d" % (104 if command["heater"] == "nozzle" else 140, command["target"]))
        elif kind == "refill":
            self._set_refill(command["on"])
        elif kind == "dry":
            self._dry(command["unit"], command["on"], command["temp"], command["hours"])
        elif kind == "rfid_setting":
            _kobra_notify(_t("The ACE always reads RFID tags by itself; this setting cannot be changed from Orca."))
        elif kind == "k_table":
            records = _kobra_k_table(self._snapshot or {}, self._profiles, KOBRA_RUNTIME.get("mappings", {}))[1]
            self._message({"print": {"command": "extrusion_cali_get", "sequence_id": "0", "nozzle_diameter": "0.4", "filaments": records}})
        elif kind == "k_save":
            self._save_k(command)
        elif kind == "k_change":
            # The slot editor sends its K choice on every confirmation; -1 is "Default", i.e. nothing was chosen.
            current = _kobra_k_table(self._snapshot or {}, self._profiles, KOBRA_RUNTIME.get("mappings", {}))[0]
            if command["index"] not in (-1, current.get((command["unit"], command["slot"]))):
                _kobra_notify(_t("The K value comes from the filament preset. Change it in the preset's settings: "
                                 "Pressure Advance."))
        elif kind == "refresh":
            self._introduce = True
        elif kind == "calibrate":
            self._calibrate(command["bed"], command["vibration"])
        elif kind == "assign":
            unit = next((u for u in (self._snapshot or {}).get("units", []) if u["id"] == command["unit"]), {})
            row = next((s for s in unit.get("slots", []) if s.get("present") and s["local_index"] == command["slot"]), None)
            if row is None:
                raise RuntimeError(_t("There is no spool in this ACE slot."))
            profile = _kobra_profile_for_filament_id(command["filament_id"], self._profiles)
            if command["filament_id"] and profile is None:
                raise RuntimeError(_t("The chosen filament has no unambiguous preset. Choose a preset in the "
                                      "project's filament list after syncing."))
            self._remember(row, profile["name"] if profile else "")
        elif kind == "version":
            self._message({"info": {"command": "get_version", "result": "success",
                                    "module": _kobra_versions(self.host)}})

    def _save_k(self, command):
        """Put a calibration result into the HS preset it was measured for; the user saves the preset."""
        try:
            value = round(float(command["k"]), 4)
        except ValueError:
            value = 0
        if not 0 < value <= KOBRA_MAX_K:
            return _kobra_notify(_t("The calibration result was not saved: K must be between 0 and %s.") % KOBRA_MAX_K)
        profiles, text = self._profiles, "%g" % value
        profile = None
        if command["tray"] >= 0:
            match = _kobra_matcher(profiles, KOBRA_RUNTIME.get("mappings", {}))
            row = next((s for s in (self._snapshot or {}).get("slots", []) if s.get("tray_id") == command["tray"]), None)
            profile = match(row) if row and row.get("present") else None
        elif 0 < command["index"] <= len(profiles):
            profile = profiles[command["index"] - 1]
        if profile is None or profile["parent_id"] != command["filament_id"]:
            # Another filament was chosen in the wizard than the one this spool is linked to.
            profile = _kobra_profile_for_filament_id(command["filament_id"], profiles)
        if profile is None:
            return _kobra_notify(_t("Calibration result: K = %s. It is not clear which HS preset it belongs to; enter it "
                                    "yourself in the filament's settings: Pressure Advance.") % text)
        if profile.get("factory"):
            return _kobra_notify(_t("K = %s was measured for the factory preset %s, which is not changed. Save your own copy "
                                    "with a name ending in “%s” and enter K there: Pressure Advance.") % (text, profile["name"], KOBRA_HS_SUFFIX))
        try:
            current = _kobra_call_on_ui(lambda: list(orca.host.preset_bundle().current_filament_preset_names()))
            if profile["name"] not in current:
                raise RuntimeError(_t("this preset is not in the project's filament list"))
            edit = orca.host.preset.filament.begin_update(current.index(profile["name"]) + 1, profile["name"])
            edit.set("enable_pressure_advance", "1")
            edit.set("pressure_advance", text)
            edit.commit()
        except Exception as exc:
            return _kobra_notify(_t("K = %s was not entered in the preset %s (%s). Enter it yourself in the filament's "
                                    "settings: Pressure Advance.") % (text, profile["name"], exc))
        _kobra_notify(_t("K = %s is entered in the preset %s. Save the preset to keep it.") % (text, profile["name"]))

    def _stop_print(self):
        """Rinkhals starts prints over MQTT and only its CANCEL_PRINT handler stops them the same way;
        /printer/print/cancel bypasses it. The firmware may still reject the next print with code 10101 (Rinkhals #406).

        The heaters go off at once, but the state stays "printing" for about 1.5 minutes while the filament
        returns to the ACE, so heaters going off also counts as a stop that was accepted."""
        def live():
            status = _kobra_http(self.host, "GET", "/printer/objects/query", timeout=5, query={
                "print_stats": "state", "extruder": "target", "heater_bed": "target"}).get("status") or {}
            heating = any(_kobra_num((status.get(name) or {}).get("target"), 0) > 0 for name in ("extruder", "heater_bed"))
            return str((status.get("print_stats") or {}).get("state", "")).lower() in ("printing", "paused"), heating
        try:
            try:
                was_heating = live()[1]
            except Exception:
                was_heating = False
            self._gcode("CANCEL_PRINT", 10)
            end = time.monotonic() + 15
            while time.monotonic() < end:
                active, heating = live()
                if not active:
                    return
                if was_heating and not heating:
                    _kobra_notify(_t("Print stopped. The printer is still retracting the filament, which can take up "
                                     "to 2 minutes."))
                    return
                time.sleep(1)
        except Exception as exc:
            _kobra_log("CANCEL_PRINT failed: %s" % exc)
        # Stopping matters more than the leftover task.
        _kobra_http(self.host, "POST", "/printer/print/cancel", timeout=30)

    def _saved_calibration(self):
        """GoKlipper saves calibration here; unlike Klipper, SAVE_CONFIG then does not restart the firmware."""
        return _kobra_http(self.host, "GET", "/server/files/config/printer_mutable.cfg", timeout=10)

    def _calibrate(self, bed, vibration):
        try:
            before = self._saved_calibration()
        except Exception as exc:
            # Without this file SAVE_CONFIG would restart GoKlipper, which hangs it until a power cycle.
            raise RuntimeError(_t("Calibration was not started because the printer's saved settings cannot be read "
                                  "(%s).") % exc) from exc
        _kobra_notify(_t("Calibration started. It takes several minutes, up to about twenty; the printer will move "
                         "and heat up."))
        results = []
        if vibration:
            self._gcode("G28\nSHAPER_CALIBRATE", 1800)
            self._gcode("SAVE_CONFIG", 60)
            shaper = self._saved_calibration().get("input_shaper") or {}
            if not shaper.get("shaper_freq_x") or not shaper.get("shaper_freq_y"):
                raise RuntimeError(_t("The printer did not save the vibration calibration result."))
            results.append(_t("vibration X %s Hz, Y %s Hz") % (
                shaper["shaper_freq_x"], shaper["shaper_freq_y"]))
        if bed:
            self._gcode("BED_MESH_CALIBRATE", 1800)  # Rinkhals adds heating, wiping and SAVE_CONFIG
            points = str((self._saved_calibration().get("bed_mesh default") or {}).get("points") or "")
            if not points or points == str((before.get("bed_mesh default") or {}).get("points") or ""):
                raise RuntimeError(_t("The printer did not save a new bed mesh. Check the console in Mainsail."))
            heights = [float(value) for value in re.findall(r"-?\d+(?:\.\d+)?", points)]
            results.append(_t("bed unevenness %.2f mm") % (max(heights) - min(heights)))
        _kobra_notify(_t("Calibration finished: %s.") % "; ".join(results))

    def _nozzle_off(self):
        """Rinkhals heats the nozzle to unload and leaves it hot. A print started meanwhile keeps its temperature."""
        try:
            if _kobra_print_state(self.host) in KOBRA_IDLE_PRINT_STATES:
                self._gcode("M104 S0", 30)
        except Exception as exc:
            _kobra_log("Turning off the nozzle failed: %s" % exc)
            raise RuntimeError(_t("The filament is unloaded, but the nozzle may still be heating. Set its "
                                  "temperature to 0.")) from exc

    def _filament_state(self):
        """(is the selected gate's filament in the toolhead, selected gate) as Rinkhals sees it now."""
        _units, _rows, mmu, _machine = _kobra_slot_rows(_kobra_http(self.host, "GET", "/server/mmu-ace", timeout=8))
        return _kobra_int(mmu.get("filament_pos"), -1) == 10, _kobra_int(mmu.get("gate"), -1)

    def _wait_filament(self, reached, limit=10):
        end = time.monotonic() + limit
        while True:
            if reached(*self._filament_state()):
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.5)

    def _mmu_message(self, prefix):
        """The last console line about an ACE command: Rinkhals reports its failures only there."""
        try:
            store = _kobra_http(self.host, "GET", "/server/gcode_store", query={"count": 30}, timeout=8)
            lines = [str(item.get("message") or "").strip() for item in store.get("gcode_store", []) if item.get("type") == "response"]
            return next((_t("Rinkhals says: ") + line[:200] for line in reversed(lines) if line.startswith((prefix, "ERROR"))), "")
        except Exception:
            return ""

    def _load_gate(self, gate):
        # Rinkhals unloads a different spool first, but feeding the same one again jams the ACE until a restart.
        # MMU_SELECT moves nothing; with the gate selected, filament_pos tells whether that very spool is loaded.
        self._gcode("MMU_SELECT GATE=%d" % gate)
        if not self._wait_filament(lambda _loaded, selected: selected == gate):
            raise RuntimeError(_t("Rinkhals did not confirm that slot %d is selected. Nothing was loaded.") % (gate + 1))
        if self._filament_state()[0]:
            raise RuntimeError(_t("The filament from slot %d is already in the toolhead. Unload it first.") % (gate + 1))
        self._gcode("MMU_LOAD GATE=%d" % gate, 900)
        if not self._wait_filament(lambda loaded, selected: loaded and selected == gate):
            raise RuntimeError(_t("The printer did not confirm that slot %d was loaded. %s") % (gate + 1, self._mmu_message("MMU_LOAD")))

    def _job_host(self, params):
        # start_* callbacks run on job threads. Use the already connected host
        # or the job's explicit address; never read GUI preset state here.
        host = self.host or _kobra_host(getattr(params, "dev_ip", "")) or _kobra_host(getattr(params, "host", ""))
        if not host:
            raise RuntimeError(_t("No printer address. Connect the Kobra S1 agent to Rinkhals on the Device tab."))
        return host

    def _prepare_job_stream(self, params):
        path = _kobra_job_path(params)
        suffix = os.path.splitext(path)[1].lower()
        member = None
        if suffix == ".gcode":
            declared_size = os.path.getsize(path)
            if declared_size > KOBRA_MAX_GCODE_BYTES:
                raise RuntimeError(_t("The G-code is over the 400 MB limit."))
        elif suffix == ".3mf":
            member, declared_size = _kobra_select_gcode_member(path, params)
        else:
            raise RuntimeError(_t("Only .gcode files and sliced .3mf projects are supported. BGCODE files are not."))
        filename = _kobra_output_filename(params, path)
        plan = _kobra_scan_job_gcode(path, member, declared_size, filename.endswith("_calib_mode.gcode"))
        source_factory = lambda: _kobra_open_job_gcode(path, member)
        return filename, plan, source_factory

    def _run_job(self, job, code, params, update_fn, cancel_fn):
        """Run one upload/print job; never together with homing, ACE loading or calibration.

        Klipper reports "standby" during those operations, so its print state alone does not protect them.
        """
        error = _t("Please wait, the printer is still busy: %s.") % _t(self._busy or "moving")
        if not self._busy and self._motion_lock.acquire(timeout=5):
            self._busy = "sending a print"
            try:
                return job(self._job_host(params), params, update_fn, cancel_fn)
            except Exception as exc:
                error = str(exc)
            finally:
                self._busy = ""
                self._motion_lock.release()
        _kobra_log("Job rejected: %s" % error)
        _kobra_update(update_fn, 7, code, error)
        return code

    def _materials_accepted(self, params, plan):
        """Ask before printing with a different material than the project was sliced for. Job thread only."""
        wrong = _kobra_wrong_materials(params, plan, self._matcher())
        if not wrong:
            return True
        text = "\n".join(wrong)
        try:
            answer = orca.host.ui.message(text + "\n\n" + _t("The temperatures may be wrong for it. Print anyway?"), "Kobra S1", "yes_no", "warning")
        except Exception as exc:
            _kobra_log("The question about the material was not shown: %s" % exc)
            raise RuntimeError(text) from exc  # never print a wrong material unasked
        _kobra_log("Different material, answer %s: %s" % (answer, text))
        return answer == "yes"

    def start_send_gcode_to_sdcard(self, params, update_fn, cancel_fn, wait_fn):
        if update_fn is None and str(getattr(params, "project_name", "")) == "verify_job":
            # Before every LAN print Orca "uploads" a dummy file to test the connection. It holds no G-code;
            # refusing it would cancel the print, so only check that the printer answers.
            try:
                _kobra_server_info(self._job_host(params))
                return KOBRA_OK
            except Exception as exc:
                _kobra_log("The connection check before printing failed: %s" % exc)
                return KOBRA_ERR_CONNECT
        return self._run_job(self._store_job, -5010, params, update_fn, cancel_fn)

    def _store_job(self, host, params, update_fn, cancel_fn):
        """Upload and pre-map a job for later start from printer storage in this Orca session."""
        filename = ""
        try:
            if cancel_fn and cancel_fn():
                return -18
            _kobra_require_idle(host, "send and map a file")
            _kobra_update(update_fn, 0, 0, _t("Preparing G-code…"))
            filename, gcode_plan, source_factory = self._prepare_job_stream(params)
            _kobra_forget_queued_job(filename)
            ace_snapshot = _kobra_snapshot(host)
            ace_plan = _kobra_prepare_ace_print_mapping(params, ace_snapshot, used_tools=gcode_plan["used_tools"])
            if not self._materials_accepted(params, ace_plan):
                return -18
            if cancel_fn and cancel_fn():
                return -18
            _kobra_update(update_fn, 1, 0, _t("Uploading G-code to the Kobra S1…"))
            _kobra_upload_gcode_stream(host, filename, source_factory, gcode_plan, update_fn, cancel_fn)
            if cancel_fn and cancel_fn():
                return -18
            _kobra_update(update_fn, 2, 0, _t("Matching tools with ACE slots…"))
            _kobra_require_idle(host, "change the ACE mapping")
            _kobra_apply_ace_print_mapping(host, ace_plan)
            _kobra_store_queued_job(host, filename, ace_plan)
            _kobra_update(update_fn, 6, 100, "3")
            return KOBRA_OK
        except Exception as exc:
            _kobra_forget_queued_job(filename)
            if cancel_fn and cancel_fn():
                return -18  # the user cancelled; that is not an error to report
            _kobra_log("G-code upload failed: %s" % exc)
            _kobra_update(update_fn, 7, -5010, str(exc))
            return -5010

    def start_local_print(self, params, update_fn, cancel_fn):
        return self._run_job(self._print_job, -4030, params, update_fn, cancel_fn)

    def _print_job(self, host, params, update_fn, cancel_fn):
        """Stream the selected plate to Moonraker, map ACE tools, then start the print."""
        stage = "prepare"
        filename = ""
        try:
            if cancel_fn and cancel_fn():
                return -18
            _kobra_update(update_fn, 0, 0, _t("Preparing the print…"))
            _kobra_require_idle(host)
            _kobra_require_lan_mode(host)
            filename, gcode_plan, source_factory = self._prepare_job_stream(params)
            _kobra_forget_queued_job(filename)
            ace_snapshot = _kobra_snapshot(host)
            ace_plan = _kobra_prepare_ace_print_mapping(params, ace_snapshot, used_tools=gcode_plan["used_tools"])
            if not self._materials_accepted(params, ace_plan):
                return -18
            if cancel_fn and cancel_fn():
                return -18
            stage = "upload"
            _kobra_update(update_fn, 1, 0, _t("Uploading G-code…"))
            _kobra_upload_gcode_stream(host, filename, source_factory, gcode_plan, update_fn, cancel_fn)
            if cancel_fn and cancel_fn():
                return -18
            stage = "mapping"
            _kobra_update(update_fn, 2, 0, _t("Matching tools with ACE slots…"))
            _kobra_apply_ace_print_mapping(host, ace_plan)
            _kobra_store_queued_job(host, filename, ace_plan)
            if cancel_fn and cancel_fn():
                _kobra_forget_queued_job(filename)
                return -18
            stage = "start"
            _kobra_require_idle(host)
            _kobra_update(update_fn, 3, 0, _t("Starting the print…"))
            _kobra_start_print(host, filename, getattr(params, "task_bed_leveling", False),
                               getattr(params, "task_record_timelapse", False))
            _kobra_update(update_fn, 6, 100, "3")
            return KOBRA_OK
        except Exception as exc:
            _kobra_forget_queued_job(filename)
            if cancel_fn and cancel_fn():
                return -18  # the user cancelled; that is not an error to report
            _kobra_log("Starting the print failed (%s): %s" % (stage, exc))
            code = -4020 if stage == "upload" else -4030
            _kobra_update(update_fn, 7, code, str(exc))
            return code

    def start_local_print_with_record(self, params, update_fn, cancel_fn, wait_fn):
        return self.start_local_print(params, update_fn, cancel_fn)

    def start_print(self, params, update_fn, cancel_fn, wait_fn):
        return self.start_local_print(params, update_fn, cancel_fn)

    def start_sdcard_print(self, params, update_fn, cancel_fn):
        return self._run_job(self._print_stored_job, -4030, params, update_fn, cancel_fn)

    def _print_stored_job(self, host, params, update_fn, cancel_fn):
        name = _kobra_output_filename(params)
        try:
            if cancel_fn and cancel_fn():
                return -18
            _kobra_require_idle(host)
            manifest = _kobra_get_queued_job(host, name)
            _kobra_update(update_fn, 0, 0, _t("Checking the ACE mapping saved with the file…"))
            _kobra_validate_queued_job(host, manifest)
            _kobra_require_lan_mode(host)
            if cancel_fn and cancel_fn():
                return -18
            _kobra_require_idle(host)
            _kobra_start_print(host, name, getattr(params, "task_bed_leveling", False),
                               getattr(params, "task_record_timelapse", False))
            _kobra_update(update_fn, 6, 100, "3")
            return KOBRA_OK
        except Exception as exc:
            _kobra_update(update_fn, 7, -4030, str(exc))
            return -4030


def _kobra_temp_root():
    """OrcaSlicer 2.5.5's sliced-job directory, computed without tempfile.gettempdir()'s write probe."""
    if os.name == "nt":
        names, fallback = ("TMP", "TEMP", "USERPROFILE"), "C:\\Windows\\Temp"
    else:
        names, fallback = ("TMPDIR", "TEMP", "TMP"), "/tmp"
    base = next((os.environ[name] for name in names if os.environ.get(name)), fallback)
    base = base.rstrip("/\\") or base[:1] or os.sep
    return base if os.name == "nt" else os.path.join(base, "orcaslicer_%d" % os.getuid())


def _kobra_user_profile_dirs():
    """Return the active Orca user-profile root(s), without reading GUI state at import time.

    Installed Anycubic product presets are often synced into <datadir>/user/<uuid>/filament.
    The agent may need the preset JSON (Preset.file) to find a preset's parent. The plugin must declare this read-only tree permission during discovery.
    """
    candidates = []
    for system_dir in _kobra_opc_system_dirs():
        candidates.append(os.path.join(os.path.dirname(system_dir), "user"))
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            candidates.append(os.path.join(appdata, "OrcaSlicer", "user"))
    else:
        xdg = os.environ.get("XDG_CONFIG_HOME", "").strip() or os.path.join(os.path.expanduser("~"), ".config")
        candidates.append(os.path.join(xdg, "OrcaSlicer", "user"))
    out, seen = [], set()
    for path in candidates:
        if not path:
            continue
        # Do not stat/list the directory before the fs_read grant is requested.
        # Orca validates and canonicalizes the permission target when the package loads.
        path = os.path.normcase(os.path.normpath(os.path.abspath(path)))
        key = path.casefold()
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def _kobra_job_read_grants():
    root = _kobra_temp_root()
    out = []
    for path in (os.path.realpath(root), root):
        grant = path.rstrip("/\\") + "/*"
        if grant not in out:
            out.append(grant)
    # The native AMS integration needs the installed Anycubic vendor cache to resolve
    # exact filament_id values. Limit this permission to files inside Orca's system dir.
    for directory in _kobra_opc_system_dirs():
        # Include the directory wildcard so the audited read also permits listing it;
        # the parser itself opens only files whose name identifies the Anycubic vendor.
        grant = directory.rstrip("/\\") + "/*"
        if grant not in out:
            out.append(grant)
    # Cloud-synced Anycubic Kobra S1 presets live under user/<uuid>/filament rather
    # than system/. Their parent is stored in the preset JSON and may not be exposed
    # as a property by Orca's Python Preset binding. Read-only access lets the plugin look up
    # the parent of a selected preset. No writes are requested.
    for directory in _kobra_user_profile_dirs():
        grant = directory.rstrip("/\\") + "/*"
        if grant not in out:
            out.append(grant)
    return out


@orca.plugin
class KobraS1Plugin(orca.base):
    def register_capabilities(self):
        try:
            # Keep package registration independent of the live GUI model: OrcaSlicer
            # discovers packages on a loader thread. Network access is requested later
            # from the native printer-agent callback, and local preset/cache reads can be approved
            # by the audit hook when the user opens the profile catalogue.
            orca.request_permissions(
                threading=True,
                fs_read=_kobra_job_read_grants(),
            )
        except Exception as _exc:
            _kobra_log("Some permissions will be requested on first use: %s" % _exc)
        orca.register_capability(KobraS1Agent)


# Polish texts for _t(); the English ones are in the code.
KOBRA_POLISH = {
    "K = %s was measured for the factory preset %s, which is not changed. Save your own copy with a name ending in “%s” and "
    "enter K there: Pressure Advance.":
        "K = %s zmierzono dla fabrycznego profilu %s, którego wtyczka nie zmienia. Zapisz własną kopię z nazwą kończącą się na "
        "„%s” i wpisz w niej K: Pressure Advance.",
    "Filament %d in the project is %s, but slot %d holds %s (%s).":
        "Filament %d w projekcie to %s, a w slocie %d jest %s (%s).",
    "The temperatures may be wrong for it. Print anyway?":
        "Temperatury mogą być dla niego nieodpowiednie. Drukować mimo to?",
    "The print is paused at %d%%, layer %d of %d.":
        "Druk jest wstrzymany na %d%%, warstwa %d z %d.",
    "Slot %d is empty, so the filament has probably run out.":
        "Slot %d jest pusty, więc prawdopodobnie skończył się filament.",
    "The printer gave no error code. It was not paused from Orca, but on the printer's screen, in Mainsail or by the printer "
    "itself; look at the print before resuming.":
        "Drukarka nie podała kodu błędu. Pauza nie pochodzi z Orki, tylko z ekranu drukarki, z Mainsail albo od samej "
        "drukarki; przed wznowieniem obejrzyj wydruk.",
    "The printer is still busy with another task. Try again in a moment.":
        "Drukarka wykonuje jeszcze inne zadanie. Spróbuj ponownie za chwilę.",
    "The printer is shutting down.":
        "Drukarka się wyłącza.",
    "The nozzle's pressure sensor failed while homing Z. Clean the nozzle and the bed.":
        "Czujnik nacisku dyszy zawiódł przy bazowaniu osi Z. Wyczyść dyszę i stół.",
    "Homing failed. Check that nothing blocks the toolhead or the bed.":
        "Bazowanie nie powiodło się. Sprawdź, czy nic nie blokuje głowicy ani stołu.",
    "Extrusion error.":
        "Błąd wytłaczania.",
    "Bed levelling failed. Clean the nozzle and the plate, then try again.":
        "Poziomowanie stołu nie powiodło się. Wyczyść dyszę i płytę, potem spróbuj ponownie.",
    "The levelling sensor triggered too early.":
        "Czujnik poziomowania zadziałał za wcześnie.",
    "The levelling sensor is not calibrated.":
        "Czujnik poziomowania nie jest skalibrowany.",
    "The levelling sensor did not trigger.":
        "Czujnik poziomowania nie zadziałał.",
    "The levelling sensor may be damaged.":
        "Czujnik poziomowania może być uszkodzony.",
    "Nozzle temperature sensor error. Turn the printer off and check the sensor's cable.":
        "Błąd czujnika temperatury dyszy. Wyłącz drukarkę i sprawdź przewód czujnika.",
    "Bed temperature sensor error. Turn the printer off and check the sensor's cable.":
        "Błąd czujnika temperatury stołu. Wyłącz drukarkę i sprawdź przewód czujnika.",
    "The print record does not exist.":
        "Zapis wydruku nie istnieje.",
    "The G-code file does not exist on the printer.":
        "Pliku G-code nie ma na drukarce.",
    "The nozzle does not heat up correctly. Check the hotend and its cables.":
        "Dysza nie nagrzewa się prawidłowo. Sprawdź hotend i jego przewody.",
    "The bed does not heat up correctly.":
        "Stół nie nagrzewa się prawidłowo.",
    "Home the axes first.":
        "Najpierw wykonaj bazowanie osi.",
    "The move would leave the print area.":
        "Ruch wyszedłby poza obszar druku.",
    "Home the X and Y axes first.":
        "Najpierw wykonaj bazowanie osi X i Y.",
    "Invalid ACE slot number.":
        "Nieprawidłowy numer slotu ACE.",
    "Invalid ACE number.":
        "Nieprawidłowy numer ACE.",
    "The ACE was not found. Check its cable.":
        "Nie znaleziono ACE. Sprawdź jego przewód.",
    "The printer detects unknown filament in the toolhead. Unload it; if there is none, check the toolhead's filament sensor.":
        "Drukarka wykrywa w głowicy nieznany filament. Wyładuj go; jeśli go tam nie ma, sprawdź czujnik filamentu w głowicy.",
    "Invalid drying temperature.":
        "Nieprawidłowa temperatura suszenia.",
    "Invalid drying time.":
        "Nieprawidłowy czas suszenia.",
    "Invalid ACE fan speed.":
        "Nieprawidłowa prędkość wentylatora ACE.",
    "Invalid filament type for the ACE.":
        "Nieprawidłowy rodzaj filamentu dla ACE.",
    "The ACE did not answer in time.":
        "ACE nie odpowiedział na czas.",
    "This spool's data cannot be edited.":
        "Danych tej szpuli nie można zmienić.",
    "Feeding the filament took too long. Check the spool and the tube from the ACE to the toolhead.":
        "Podawanie filamentu trwało za długo. Sprawdź szpulę i rurkę z ACE do głowicy.",
    "Retracting the filament took too long. Check the spool and the tube from the ACE to the toolhead.":
        "Wycofywanie filamentu trwało za długo. Sprawdź szpulę i rurkę z ACE do głowicy.",
    "The ACE was not ready in time.":
        "ACE nie był gotowy na czas.",
    "The ACE did not finish its task in time.":
        "ACE nie skończył zadania na czas.",
    "No communication with the ACE. Check its cable.":
        "Brak komunikacji z ACE. Sprawdź jego przewód.",
    "Heat the nozzle first.":
        "Najpierw nagrzej dyszę.",
    "There is no filament in the toolhead.":
        "W głowicy nie ma filamentu.",
    "The ACE slot is empty.":
        "Slot ACE jest pusty.",
    "The filament is stuck. Check the nozzle, the extruder and the spool.":
        "Filament utknął. Sprawdź dyszę, ekstruder i szpulę.",
    "The filament is tangled. Check the spool and the tube from the ACE to the toolhead.":
        "Filament się zaplątał. Sprawdź szpulę i rurkę z ACE do głowicy.",
    "The filament has run out.":
        "Filament się skończył.",
    "The ACE's feeder gear is stuck.":
        "Zębatka podająca w ACE się zablokowała.",
    "The ACE is disconnected. Check its cable.":
        "ACE jest odłączony. Sprawdź jego przewód.",
    "The ACE does not hold enough filaments for this print.":
        "W ACE brakuje filamentów potrzebnych do tego wydruku.",
    "Motor wiring error. Turn the printer off and check the motor cables.":
        "Błąd podłączenia silnika. Wyłącz drukarkę i sprawdź przewody silników.",
    "Printer error at %s. %s":
        "Błąd drukarki o %s. %s",
    "start a print":
        "uruchomić wydruku",
    "homing":
        "bazowanie",
    "loading filament":
        "ładowanie filamentu",
    "unloading filament":
        "wyładowanie filamentu",
    "calibrating":
        "kalibrację",
    "tag code":
        "kod tagu",
    "OrcaSlicer did not provide a sliced file. Slice the project first.":
        "OrcaSlicer nie udostępnił pliku po cięciu. Najpierw potnij projekt.",
    "Only .gcode files and sliced .3mf projects are supported. BGCODE files are not.":
        "Obsługiwane są wyłącznie .gcode oraz pocięte projekty .3mf. Pliki BGCODE nie są obsługiwane.",
    "G-code uploaded":
        "G-code wysłany",
    "No printer address was given.":
        "Nie podano adresu drukarki.",
    "Rinkhals' Moonraker does not answer at this address.":
        "Pod wskazanym adresem nie odpowiada Moonraker Rinkhals.",
    "the name in the ACE says %s but the material says %s — check the spool and choose a preset yourself":
        "nazwa w ACE mówi %s, a materiał %s — sprawdź szpulę i wybierz profil ręcznie",
    "OrcaSlicer did not save the choice.":
        "OrcaSlicer nie zapisał przypisania.",
    "unknown material — choose a preset yourself":
        "nieznany materiał — wybierz profil ręcznie",
    "material and variant matched":
        "dopasowano materiał i odmianę",
    "several presets match equally well — choose one yourself":
        "kilka profili pasuje jednakowo — wybierz ręcznie",
    "no matching preset for: %s — choose one yourself":
        "brak pasującego profilu dla: %s — wybierz ręcznie",
    "Print finished: %s. Print time: %s":
        "Druk zakończony: %s. Czas druku: %s",
    " Look for the timelapse on the printer's screen; you can export it to a USB stick from there.":
        " Film poklatkowy szukaj na ekranie drukarki; stamtąd wyeksportujesz go na pendrive.",
    "The Kobra S1 agent is not active; turn on OrcaSlicer's printer agents and choose the Kobra S1 on the Device tab.":
        "Agent Kobra S1 nie jest aktywny; włącz agentów drukarek OrcaSlicer i wybierz Kobra S1 w Urządzeniu.",
    "OrcaSlicer has not provided its UI queue. Open the Device tab and try again.":
        "OrcaSlicer nie udostępnił kolejki wątku UI. Otwórz zakładkę Urządzenie i spróbuj ponownie.",
    "OrcaSlicer did not answer when its presets were read. Try again.":
        "OrcaSlicer nie odpowiedział na odczyt profili. Spróbuj ponownie.",
    "The G-code is over the 400 MB limit.":
        "G-code przekracza limit 400 MB.",
    "The G-code file is empty.":
        "Plik G-code jest pusty.",
    "The selected G-code looks like a binary file. Turn off BGCODE and export plain G-code.":
        "Wybrany G-code wygląda na plik binarny. Wyłącz zapis BGCODE i eksportuj zwykły G-code.",
    "Upload cancelled.":
        "Wysyłanie anulowane.",
    "Upload cancelled before the print started.":
        "Wysyłanie anulowane przed rozpoczęciem wydruku.",
    "The G-code uses a tool number outside the ACE range (T0–T31).":
        "G-code używa indeksu narzędzia poza zakresem ACE (T0–T31).",
    "There is already filament in the toolhead. Unload it with the unload button on the Device tab and print again. "
    "Rinkhals has no way to tell for certain which slot the loaded filament came from.":
        "W głowicy jest już załadowany filament. Wyładuj go przyciskiem rozładowania w zakładce Urządzenie i ponów "
        "druk. Rinkhals nie udostępnia API pozwalającego bezpiecznie potwierdzić numer fizycznie załadowanej bramki.",
    "The tool-to-slot map in Rinkhals is invalid. Initialise it in Tool Mapping before printing.":
        "Mapa T→G w Rinkhals jest nieprawidłowa. Zainicjalizuj ją w Tool Mapping przed drukiem.",
    "Rinkhals needs LAN Mode turned on in the printer to start a print.":
        "Rinkhals wymaga włączonego LAN Mode w drukarce, aby rozpocząć wydruk.",
    "This file was not sent and mapped by Kobra S1 ACE Pro Integration in this OrcaSlicer session. Send it again "
    "from OrcaSlicer.":
        "Ten plik nie został wysłany i zmapowany przez Kobra S1 ACE Pro Integration w tej sesji OrcaSlicera. Wyślij "
        "go ponownie z OrcaSlicera.",
    "This file's mapping has expired. Send it again from OrcaSlicer to refresh the ACE map.":
        "Mapowanie tego pliku wygasło. Wyślij go ponownie z OrcaSlicera, aby odświeżyć mapę ACE.",
    "There is filament in the toolhead. Unload it before starting a file from the printer's storage.":
        "W głowicy jest załadowany filament. Wyładuj go przed uruchomieniem pliku z pamięci drukarki.",
    "The tool-to-slot map has changed since the file was sent. Send the file again from OrcaSlicer.":
        "Mapa T→bramki ACE zmieniła się od wysłania pliku. Wyślij plik ponownie z OrcaSlicera.",
    "The selected ACE slot does not match the mapping saved with the file. Send the file again from OrcaSlicer.":
        "Wybrana bramka ACE nie odpowiada mapowaniu zapisanemu z plikiem. Wyślij plik ponownie z OrcaSlicera.",
    "Calibration started. It takes several minutes, up to about twenty; the printer will move and heat up.":
        "Kalibracja rozpoczęta. Potrwa kilka–kilkanaście minut; drukarka będzie się poruszać i grzać.",
    "Please wait, the printer is still busy: %s.":
        "Poczekaj, drukarka jeszcze wykonuje: %s.",
    "sending a print":
        "wysyłanie wydruku",
    "The printer's answer is over the 8 MB limit.":
        "Odpowiedź drukarki przekracza limit 8 MB.",
    "tag code %s matches several presets":
        "kod tagu %s pasuje do kilku profili",
    "tag code %s matches no preset":
        "kod tagu %s nie pasuje do żadnego profilu",
    "tag code %s points to %s, but the material on the tag is %s":
        "kod tagu %s wskazuje %s, a materiał na tagu to %s",
    "remembered choice":
        "zapamiętane przypisanie",
    ", filament used: %.1f m.":
        ", zużyty filament: %.1f m.",
    "The project has %d filaments but needs %d. Add the missing ones on the Prepare tab and sync again.":
        "Projekt ma %d filamentów, a potrzeba %d. Dodaj brakujące w zakładce Przygotowanie i synchronizuj ponownie.",
    "The selected G-code is missing from the 3MF archive.":
        "Brak wybranego G-code w archiwum 3MF.",
    "The G-code has a line longer than 1 MB; this unusual file was rejected.":
        "G-code zawiera linię dłuższą niż 1 MB; odrzucono nietypowy plik.",
    "Uploading G-code…":
        "Wysyłanie G-code…",
    "Moonraker's answer to the upload is too large.":
        "Odpowiedź Moonrakera po uploadzie jest zbyt duża.",
    "The G-code has no tool changes, but the project uses several materials, so the right ACE slot cannot be "
    "determined safely. Slice the project again with the correct filament assignment.":
        "G-code nie zawiera poleceń zmiany narzędzia, ale projekt ma kilka aktywnych materiałów. Nie da się "
        "bezpiecznie ustalić bramki ACE. Ponownie potnij projekt z prawidłowym mapowaniem narzędzi.",
    "The G-code selects no tool and the print dialog did not pass exactly one ACE slot. Choose a single slot in the "
    "print dialog and send again.":
        "G-code nie wybiera narzędzia, a okno drukowania nie przekazało jednego, jednoznacznego slotu ACE. Wybierz "
        "pojedynczy slot w oknie drukowania i ponów wysyłanie.",
    "Rinkhals has no complete ACE tool map (%d entries, T%d is needed). Open Fluidd/Mainsail → Tool Mapping, "
    "initialise the ACE map and print again.":
        "Rinkhals nie udostępnia kompletnej mapy narzędzi ACE (%d wpisów, potrzebny T%d). Otwórz Fluidd/Mainsail → "
        "Tool Mapping, zainicjalizuj mapę ACE i ponów druk.",
    "Rinkhals did not confirm the selected ACE slot. The print was not started.":
        "Rinkhals nie potwierdził wybranego slotu ACE. Druk nie został uruchomiony.",
    "Cannot %s while the printer's state is %s. It must be idle (standby/complete/cancelled/error).":
        "Nie można %s, gdy stan drukarki to %s. Wymagany stan bezczynności (standby/complete/cancelled/error).",
    "The print started, but Rinkhals did not accept Orca's bed levelling choice. Rinkhals' own setting is used; the "
    "patched kobra.py is needed.":
        "Druk ruszył, ale Rinkhals nie przyjął poziomowania z Orki. Działa ustawienie z Rinkhals; potrzebny jest "
        "poprawiony plik kobra.py.",
    "The print started, but the printer did not confirm that it is recording a timelapse.":
        "Druk ruszył, ale drukarka nie potwierdziła nagrywania filmu poklatkowego.",
    "The plugin is not in use because the printer preset has a different agent (%s). Choose: Printer settings → "
    "Basic information → Advanced → Printer Agent → “%s” and save the preset.":
        "Wtyczka nie jest używana, bo w profilu drukarki wybrano innego agenta (%s). Wybierz: Ustawienia drukarki → "
        "Podstawowe informacje → Zaawansowane → Agent drukarki → „%s” i zapisz profil.",
    "The printer did not change the auto refill setting.":
        "Drukarka nie zmieniła ustawienia automatycznego uzupełniania.",
    "Auto refill is on, but the ACE does not hold two spools with the same preset and colour right now.":
        "Automatyczne uzupełnianie jest włączone, ale w ACE nie ma teraz dwóch szpul o tym samym profilu i kolorze.",
    "start drying":
        "uruchomić suszenia",
    "The ACE did not confirm that drying started. Check the printer's screen.":
        "ACE nie potwierdziło rozpoczęcia suszenia. Sprawdź stan na ekranie drukarki.",
    "The ACE did not confirm that drying stopped. Check the printer's screen.":
        "ACE nie potwierdziło zatrzymania suszenia. Sprawdź stan na ekranie drukarki.",
    "Calibration finished: %s.":
        "Kalibracja zakończona: %s.",
    "No printer address. Connect the Kobra S1 agent to Rinkhals on the Device tab.":
        "Brak adresu drukarki. Połącz agenta Kobra S1 z Rinkhals w zakładce Urządzenie.",
    "send and map a file":
        "wysłać i mapować plik",
    "Preparing G-code…":
        "Przygotowywanie G-code…",
    "Uploading G-code to the Kobra S1…":
        "Wysyłanie G-code do Kobra S1…",
    "Matching tools with ACE slots…":
        "Synchronizacja narzędzi T z bramkami ACE…",
    "change the ACE mapping":
        "zmienić mapowanie ACE",
    "Preparing the print…":
        "Przygotowywanie wydruku…",
    "Starting the print…":
        "Uruchamianie wydruku…",
    "Checking the ACE mapping saved with the file…":
        "Weryfikacja mapowania ACE zapisanego z plikiem…",
    "unnamed":
        "bez nazwy",
    "The filament in slot %d is running out. %s":
        "Kończy się filament w slocie %d. %s",
    "%s reports a drying error.":
        "%s zgłasza błąd suszenia.",
    "No preset":
        "Brak profilu",
    "Local network access to %s was denied. The plugin needs to reach Moonraker on port 7125.":
        "Odmówiono dostępu do sieci lokalnej dla %s. Wtyczka potrzebuje dostępu Moonraker na porcie 7125.",
    "The selected 3MF file is a damaged ZIP archive: %s":
        "Wybrany plik 3MF jest uszkodzonym archiwum ZIP: %s",
    "Internal error: wrong G-code stream length (%d/%d bytes).":
        "Wewnętrzny błąd długości strumienia G-code (%d/%d bajtów).",
    "Moonraker rejected the upload (HTTP %s): %s":
        "Moonraker odrzucił wysyłanie pliku (HTTP %s): %s",
    "Orca passed no ACE mapping for tool T%d. Open the print dialog and assign a slot.":
        "Orca nie przekazała mapowania ACE dla narzędzia T%d. Otwórz okno drukowania i przypisz slot.",
    "Tool T%d has no ACE slot assigned (tray=%s).":
        "Narzędzie T%d nie ma przypisanego fizycznego slotu ACE (tray=%s).",
    "Tool T%d points to ACE slot %d, which is empty or does not exist.":
        "Narzędzie T%d wskazuje pusty lub nieistniejący slot ACE %d.",
    "The ACE slot for tool T%d could not be determined.":
        "Nie udało się ustalić fizycznej bramki ACE dla narzędzia T%d.",
    "Filament was loaded into the toolhead while the ACE map was being set. The print was not started.":
        "W głowicy pojawił się załadowany filament podczas konfiguracji mapy ACE. Druk nie został uruchomiony.",
    "Rinkhals did not confirm the new tool-to-slot map. The print was not started.":
        "Rinkhals nie potwierdził nowej mapy narzędzi T→bramki ACE. Druk nie został uruchomiony.",
    "The printer is still holding the previous print job (code 10101, a known firmware bug after a stopped print). "
    "Turn the printer off and on, then send the print again.":
        "Drukarka nadal trzyma poprzednie zadanie druku (kod 10101, znany błąd jej oprogramowania po zatrzymaniu "
        "druku). Wyłącz i włącz drukarkę, a potem wyślij wydruk jeszcze raz.",
    "Tool T%s now points to ACE slot %s, which is empty or unavailable. Refill the slot and send the file again.":
        "Narzędzie T%s wskazuje teraz pustą albo niedostępną bramkę ACE %s. Wyślij plik ponownie po uzupełnieniu "
        "slotu.",
    "The printer did not change the print speed (still %d%%).":
        "Drukarka nie zmieniła prędkości druku (nadal %d%%).",
    "The drying time must be between 1 and 24 hours.":
        "Czas suszenia musi wynosić od 1 do 24 godzin.",
    "The printer did not save the vibration calibration result.":
        "Drukarka nie zapisała wyniku kalibracji drgań.",
    "vibration X %s Hz, Y %s Hz":
        "drgania X %s Hz, Y %s Hz",
    "The printer did not save a new bed mesh. Check the console in Mainsail.":
        "Drukarka nie zapisała nowej siatki stołu. Sprawdź konsolę w Mainsail.",
    "bed unevenness %.2f mm":
        "nierówność stołu %.2f mm",
    "The filament is unloaded, but the nozzle may still be heating. Set its temperature to 0.":
        "Filament jest wyładowany, ale dysza może nadal grzać. Ustaw jej temperaturę na 0.",
    "Rinkhals did not confirm that slot %d is selected. Nothing was loaded.":
        "Rinkhals nie potwierdził wyboru slotu %d. Nic nie załadowano.",
    "The filament from slot %d is already in the toolhead. Unload it first.":
        "Filament ze slotu %d jest już w głowicy. Najpierw go wyładuj.",
    "The printer did not confirm that slot %d was loaded. %s":
        "Drukarka nie potwierdziła załadowania slotu %d. %s",
    "moving":
        "ruch",
    "Moonraker returned invalid JSON: %s":
        "Moonraker zwrócił nieprawidłowy JSON: %s",
    "Drying finished: %d°C, %s.":
        "Suszenie zakończone: %d°C, %s.",
    "The 3MF project holds no unambiguous G-code for the selected plate. Slice the project again and check that the "
    "G-code is saved in the 3MF.":
        "W projekcie 3MF nie znaleziono jednoznacznego G-code dla wybranej płyty. Potnij projekt ponownie i sprawdź, "
        "czy zapisano G-code w 3MF.",
    "unknown":
        "nieznany",
    "default":
        "domyślny",
    "The printer %s: %s":
        "Drukarka %s: %s",
    "Remembered: “%s” → %s":
        "Zapamiętano: „%s” → %s",
    "The remembered choice for “%s” was removed.":
        "Usunięto przypisanie dla „%s”.",
    "The choice for “%s” was not saved: %s":
        "Nie zapamiętano wyboru dla „%s”: %s",
    "The ACE Pro dries at %d°C at most. Set a lower temperature.":
        "ACE Pro suszy najwyżej w %d°C. Ustaw niższą temperaturę.",
    "Movement, calibration and the ACE only work while nothing is printing (state: %s).":
        "Ruch, kalibracja i ACE działają tylko przy zatrzymanym wydruku (stan: %s).",
    "Print stopped. The printer is still retracting the filament, which can take up to 2 minutes.":
        "Wydruk zatrzymany. Drukarka cofa jeszcze filament, może to potrwać do 2 minut.",
    "Calibration was not started because the printer's saved settings cannot be read (%s).":
        "Nie rozpoczęto kalibracji, bo nie można odczytać zapisanych ustawień drukarki (%s).",
    "Rinkhals says: ":
        "Komunikat Rinkhals: ",
    "Auto refill is on.":
        "Automatyczne uzupełnianie jest włączone.",
    "Auto refill is off; get a new spool ready.":
        "Automatyczne uzupełnianie jest wyłączone; przygotuj nową szpulę.",
    "Already set: %s. ":
        "Wcześniej ustawiono: %s. ",
    "Slot %d was not set (%s). %sThe slots after it were not changed.":
        "Slot %d nie został ustawiony (%s). %sKolejnych slotów nie zmieniano.",
    "The current preset was kept — %s. Choose the filament in the project or with the pencil next to the spool on "
    "the Device tab; the choice will be remembered.":
        "Zostawiono dotychczasowy profil — %s. Wybierz filament w projekcie lub ołówkiem przy szpuli w Urządzeniu; "
        "wybór zostanie zapamiętany.",
    "The project's filaments are in a different order than the ACE slots. Choose the preset for the unrecognised "
    "spool with the pencil on the Device tab.":
        "Filamenty w projekcie mają inną kolejność niż w ACE. Profil dla nierozpoznanej szpuli wybierz ołówkiem w "
        "Urządzeniu.",
    "no answer from the printer (%s)":
        "brak odpowiedzi drukarki (%s)",
    "The command was not carried out: %s":
        "Polecenie nie zostało wykonane: %s",
    "The Anycubic preset library could not be read (an OrcaSlicer update may have changed it). Syncing will not pick "
    "presets.":
        "Nie odczytano biblioteki profili Anycubic (mogła się zmienić po aktualizacji OrcaSlicera). Synchronizacja "
        "nie dobierze profili.",
    "paused the print":
        "wstrzymała druk",
    "reports an error":
        "zgłasza błąd",
    "The presets were not set after the sync: %s":
        "Nie ustawiono profili po synchronizacji: %s",
    "ACE unit %s was not found.":
        "Nie znaleziono jednostki ACE %s.",
    "The printer did not confirm that the filament was unloaded. %s":
        "Drukarka nie potwierdziła wyładowania filamentu. %s",
    "The ACE always reads RFID tags by itself; this setting cannot be changed from Orca.":
        "ACE zawsze samo odczytuje tagi RFID; tego ustawienia nie da się zmienić z Orki.",
    "The K value comes from the filament preset. Change it in the preset's settings: Pressure Advance.":
        "Wartość K pochodzi z profilu filamentu. Zmień ją w ustawieniach profilu: Pressure Advance.",
    "The calibration result was not saved: K must be between 0 and %s.":
        "Wynik kalibracji nie został zapisany: K musi być między 0 a %s.",
    "Calibration result: K = %s. It is not clear which HS preset it belongs to; enter it yourself in the filament's "
    "settings: Pressure Advance.":
        "Wynik kalibracji: K = %s. Nie wiadomo, do którego profilu HS należy; wpisz go samodzielnie w ustawieniach "
        "filamentu: Pressure Advance.",
    "this preset is not in the project's filament list":
        "tego profilu nie ma na liście filamentów projektu",
    "K = %s was not entered in the preset %s (%s). Enter it yourself in the filament's settings: Pressure Advance.":
        "Nie wpisano K = %s do profilu %s (%s). Wpisz je samodzielnie w ustawieniach filamentu: Pressure Advance.",
    "K = %s is entered in the preset %s. Save the preset to keep it.":
        "K = %s wpisano do profilu %s. Zapisz profil, aby je zachować.",
    "There is no spool in this ACE slot.":
        "W tym slocie ACE nie ma szpuli.",
    "The chosen filament has no unambiguous preset. Choose a preset in the project's filament list after "
    "syncing.":
        "Wybrany filament nie ma jednoznacznego profilu. Wybierz profil na liście filamentów w projekcie po "
        "synchronizacji.",
}
