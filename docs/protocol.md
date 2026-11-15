# Zirconia protocol of the inVENTer Easy Connect e16

What this integration knows about the local protocol of the Easy Connect e16 controller, and how
sure we are. "Verified" means checked against a real controller (firmware: Wi-Fi module 1.3.11,
controller 5.30.10, fans 5.30.9, sensors 5.30.8). Everything else is derived from analysing how
the official app talks to the device and is marked as such.

## How this was obtained

Observing the controller's replies on the local network and on Bluetooth LE, plus analysing the
official Android app for the sole purpose of interoperability with Home Assistant. No code,
images or other assets of the manufacturer are part of this repository; this document describes
data formats in our own words.

The additions from 15 November 2026 began with static analysis of Android app 7.0.1 and
inspection of downloaded firmware containers. They are labelled **app-derived** or **file-checked**,
not controller-verified. Subsequent owner-authorized, read-only controller checks are labelled
separately below; no device writes or firmware uploads were performed. The
[research record](firmware-research.md#source-index) identifies the artifacts and source locations.

## Transport

| | |
|---|---|
| Wi-Fi | TCP **47820**, TLS 1.2 with pre-shared key, cipher `PSK-AES128-CBC-SHA` (0x008C) |
| PSK identity | `zirconia` (fixed) |
| PSK | 8 bytes, **individual per device**; readable over BLE in pairing mode (see below) |
| Port 8883 | MQTT over the same TLS-PSK. Accepts subscriptions but publishes nothing for the e16 (verified); the app uses MQTT only for other product families |
| BLE | Same packets, split into 20-byte frames (see end of document) |

One request, one reply; the controller answers on the same connection. A new TLS connection per
poll works fine. Keep only one connection open at a time.

## Packet

| Offset | Size | Content |
|---:|---:|---|
| 0 | 1 | CRC-8 over bytes 1..length-1 |
| 1 | 1 | Packet length including header (max. 128) |
| 2 | 1 | Number of backtracking entries (0 for direct TCP) |
| 3 | 1 | Packet type |
| 4 | 1 | Operation bits: 1 Update, 2 DataRequest, 4 AcknowledgementRequest, 32 Acknowledge, 64 Response, 128 Encrypted |
| 5 | 1 | Final destination: 0 controller ("master"), 159 Wi-Fi module (ESP32) |
| 6 | 4 | Unix timestamp; the app sends big endian, the controller replies little endian; apparently not evaluated |
| 10 | n | Payload |

**CRC-8** (verified): start 0; for every byte `crc ^= byte`, then 8 times `crc = (crc << 1) & 0xFF;
if crc & 0x80: crc ^= 0x07`. This differs from the textbook CRC-8 (which tests the bit *before*
shifting): `"123456789"` gives `0xAF`, not `0xF4`.

The integration's reads use operation `DataRequest`; replies come back with bit 64 set. Its
settings writes use `Update` without waiting for a reply, then read the state again (verified:
the next request on the same connection returns the new state). Other app operations, including
firmware transfer and PropertySync, have their own response handling described below.

**App-derived:** received packets can end with three-byte backtracking records: source address
`u8`, communication type `u8` (0 RS485, 1 RF868), RSSI `i8`. Their count is at header offset 2;
the app parser subtracts their total size from the payload length. These are return-path
metadata, not a demonstrated way for a TCP client to impersonate a paired sensor. The header's
destination is not a sensor source address. The integration does not send backtracking records.

## DataObjectArray wrapper

Several payloads are wrapped:

| Offset | Size | Content |
|---:|---:|---|
| 0 | 2 | Magic `0x0ABA`, little endian (`BA 0A`) |
| 2 | 1 | Type: 0 Raw, 7 RawWithId (others exist) |
| 3 | 1 | Length of what follows (Raw: record length; RawWithId: 4 + value length) |
| 4 | … | Raw: the record. RawWithId: field id `UInt32LE`, then the value |

### Object values in sensor replies

**App-derived, not controller-verified:** the e16 temperature getters expect wrapper type
1 (`Object`), followed by a 12-byte DataObject. For one float, the wrapper length is 12.

| DataObject offset | Size | Content |
|---:|---:|---|
| 0 | 4 | IEEE754 float32, little endian |
| 4 | 4 | Rest of the generic eight-byte value area; meaning for a float not established |
| 8 | 2 | Magic `0xDADA`, little endian |
| 10 | 1 | Value type: 1 Float |
| 11 | 1 | XOR of DataObject bytes 0–10 |

The inner XOR is separate from the outer packet CRC-8. This describes a parsed **read reply**,
not an accepted sensor-report or temperature-write format.

On a real controller, types 83 and 89 answered with wrapper type 1, length 12 and a plausible
float at offset 0 (see [83 / 89](#83--89-temperature-and-humidity)); the other bytes were not
checked against this layout.

## Packet types used by the integration

| Type | Name | Dest. | Request payload | Reply / purpose | Status |
|---:|---|---:|---|---|---|
| 13 | WifiStatus | 159 | – | IP `u32`, RSSI `i8` @4, client count @5, flags @6 (bit0 connected, bit1 IP, bit2 listening) | verified |
| 48 | Time program | 0 | bare record with CRC-8 (below) | one entry of a profile's time program | verified (read, write, delete) |
| 54 | FirmwareUpdateStatus | 159 | – | list of 10-byte image records (below) | verified |
| 56 | UserOverride | 0 | wrapper(Raw) + 8-byte record | time-limited command (below) | verified |
| 136 | GlobalDataField | 0 | wrapper(RawWithId, id) | system settings (below) | verified (read, filter reset) |
| 140 | DeviceRowField | 0 | wrapper(RawWithId, address × 65536 + field) | settings of a radio device (below) | verified (zone and polarity write) |
| 141 | DeviceViewHeader | 0 | – | row count `u8`, version `u16` | verified |
| 142 | DeviceViewRow | 0 | row index `u8` | one radio device (below) | verified |
| 144 | ZoneRowField | 0 | wrapper(RawWithId, zone_id × 65536 + field) | zone settings (below) | verified (read) |
| 146 | ZoneViewRow | 0 | zone index `u8` (0 = first zone) | zone status (below) | verified |

Other types exist (firmware transfer 52–55, reboot 10, Wi-Fi config 12, …) and are deliberately
not used. Read on a real controller but not used by the integration: 83/89 (temperature and
humidity) and 137 (GlobalData), see below.

### 146 ZoneViewRow (V5)

| Offset | Type | Content |
|---:|---|---|
| 0 | u8 | Zone id (1-based) |
| 1 | 16 bytes UTF-8 | Zone name |
| 17 | u8 | Fan speed 0–4 |
| 18 | u8 | Playback: 0 play, 1 pause, 2 boost, 3 shut off, 4 shut down, 5 override |
| 19 | u32 | Remaining timer in seconds |
| 23 | u8 | Flags: bit0 timer active, bit1 CO₂ sensor, bit2 external sensor, bit3 fan unit, bit4 global command, bit5 has devices |
| 24 | u8 | Ventilation mode: **0 off, 1 ventilation, 2 heat recovery** |
| 25 | u8 | Ventilation profile (table below) |
| 26 | 5 × f32 | Comfort room temperature, comfort outdoor temperature, RH threshold, CO₂ threshold, VOC threshold |
| 46 | f32 | Outdoor temperature |
| 50 | f32 | Outdoor humidity |
| 54 | f32 | Indoor temperature |
| 58 | f32 | Indoor humidity |
| 62 | f32 | CO₂ |
| 66 | f32 | VOC |
| 70 | u32 | System status: 2 time not set, 4 device lost, 8 firmware update failed, 16 battery critical, 32 alarm, 64 filter timeout, 128 service timeout, 256 notifications |
| 74 | 8 bytes | Last UserOverride record received |

Missing sensors report `-inf` or NaN.

Reported by another user from their captures, not checked here (issues #1, #2):
- After a command, playback (offset 18) often still shows the old value for one poll, once for
  about four minutes. Fan speed (17) and the UserOverride record (74) fit the new state at once,
  so the integration derives *on/off* from speed and mode, not from playback.
- When a time-limited command runs out, the record at 74 is not rewritten; only the timer at 19
  drops to 0. The integration shows this as `active: false` on the *last command* sensor.

### Ventilation profiles

| Value | Profile | Note |
|---:|---|---|
| 0 | Default | |
| 1–5 | Bedroom, children's room, bathroom, living room, kitchen | |
| 6 | Holiday | |
| 7–15 | Custom profile 1–9 | user-defined in the app |
| 251 | Winter | |
| 252 | Summer | automatic, needs outdoor sensor |
| 253 | Cellar heat recovery | automatic, switches between ventilation and heat recovery by itself (observed) |
| 254 | Cellar with ventilation | automatic |
| 255 | Not set | |

### 56 UserOverride

Record (8 bytes, inside a Raw wrapper → payload `BA 0A 00 08` + record):

| Offset | Type | Content |
|---:|---|---|
| 0 | u8 | Command |
| 1 | u8 | Fan speed |
| 2 | u8 | Fan mode – **different table than the zone status!** |
| 3 | u8 | Zone id, 255 = all |
| 4 | u32 | Duration in seconds, `0xFFFFFFFF` = unlimited |

| Command | Value | As used by the app |
|---|---:|---|
| Global boost | 1 | speed 4, mode 2, zone 255, 900 s |
| Global pause | 2 | power button "off": duration `0xFFFFFFFF` |
| Zone speed/mode | 5 | speed 1–4, mode 1/2, one zone, 900–28 800 s |
| Cancel | 7 | power button "on": back to the profile |
| (zone boost 3, zone pause 4, zone profile 6, fans off 8/9) | | defined, not used by the app |

| Fan mode in the command | Value |
|---|---:|
| Heat recovery | **1** |
| Ventilation | **2** |
| Pause, flap closed | 3 |
| Pause, flap open | 4 |

Verified: zone 1, speed 2, mode 2, 900 s → status speed 2, playback 5, timer counting down,
mode reported as 1 (= ventilation in the status table). Cancel restored the profile.

Note: Cancel also makes an automatic profile re-evaluate immediately, so the state after
"cancel" can differ from the state before the command.

### Several zones

A controller has up to four zones (ids 1–4, ZoneViewRow index = id − 1). All four indexes answer
even when only one zone is set up: on a single-zone controller, zones 2–4 come back with an empty
name, profile 0, speed 0, only the external-sensor flag, and the outdoor values of the shared
outdoor sensor (verified; after a fan was moved there and back, an unused zone kept the speed and
mode it ran with). Index 4 and higher get no reply. Which zones are in use shows in the device rows:
every radio device carries its zone id (the outdoor sensor 0, verified). The integration treats
zone 1, every zone with a radio device and every zone with a name as in use (a named zone is a
target for moving devices, as in the app).

Reported by a user from a controller with four zones (controller 5.30.11, fans 5.30.10; issue
#22), tested with the client of this integration, not checked here:
- Zone speed/mode (5) with a zone id changes only that zone, including the pause with speed 0 and
  mode 3 or 4. The zone status reports mode 0 for both pause modes; only the record at 74 tells
  them apart.
- Cancel (7) with a zone id ends only that zone and leaves that zone's record at 74 unchanged, so
  the record alone doesn't tell whether a zone command still runs. Cancel with zone 255 ends the
  commands in all zones and writes the cancel record into every zone.
- Global boost (1) and global pause (2) act on all zones, also with durations other than the
  app's (boost 1800 s, pause 900 s). The global boost sets the speed but keeps each zone's mode,
  even when the command carries mode 2.
- After a cancel for all zones, playback of one zone lagged behind for more than 45 s (as in
  #1).

Not verified: a zone pause without end (zone speed/mode with duration `0xFFFFFFFF`), which the
integration sends when a zone's fan is switched off on a controller with several zones, and
writing ZoneRowField for zones other than zone 1. Whether a cancel for one zone ends a global
pause or boost in that zone is not known either; while flag bit 4 (global command) is set, the
integration therefore sends the cancel for all zones.

### 136 GlobalDataField

| Id | Content | Encoding |
|---:|---|---|
| 0 | Filter interval | u8 months, 255 = disabled (app offers 1–6) |
| 1 | Service interval | u8 months, 255 = disabled (app offers 3/6/9/12) |
| 16384 | Filter time left | f32 months |
| 16385 | Service time left | f32 months |
| 32768 | Reset filter timer | write u32 `0x46768482` |
| 32769 | Reset service timer | write u32 `0x83698286` |
| 32–35 | Fan power of speed level 1–4 | u8 %, read: 25 / 35 / 50 / 100 (installer setting) |
| 36 | Reversal interval of the push-pull fans | u16 seconds, read: 70 |
| 37 / 38 | Default profile mode / speed | u8, read: 1 / 1 |

Verified: reading all, and resetting the filter timer (5.98 → 6.0 months, nothing else changed).
The remaining time is updated rarely (unchanged over 20 minutes).

**App-derived names, not controller-verified:** the app's system-settings enum also lists
sensor read intervals at 64 (battery sensor), 65 (mains sensor), 66 (CO₂), 67 (VOC), and send
thresholds at 68 (temperature), 69 (humidity), 70 (CO₂), 71 (VOC). Units, limits and device
support have not been established here. These describe sampling/reporting configuration,
not replacement measurement values.

### 137 GlobalData

The global settings as whole tables. Request payload: one byte, the table (0 general, 1 fans,
2 sensors). The reply is 65 bytes: the table number, then 64 bytes of table data (unused bytes 0).
Its operation byte is 0, not 64. Verified by reading all three tables twice in November 2026; the
general and fan values match the single fields of 136.

| Table | Offset | Type | Read | Content |
|---:|---:|---|---:|---|
| 0 | 0 | u8 | 6 | Filter interval in months (136 field 0) |
| 0 | 1 | u8 | 6 | Service interval in months (136 field 1) |
| 0 | 2 | u16 | 60 | Unknown; heartbeat interval of mains-powered devices in seconds according to the app analysis |
| 0 | 4 | u16 | 3600 | Unknown; heartbeat interval of battery devices in seconds according to the app analysis |
| 1 | 0–3 | u8 × 4 | 25 / 35 / 50 / 100 | Fan power of speed level 1–4 (136 fields 32–35) |
| 1 | 4 | u16 | 70 | Reversal interval (136 field 36) |
| 1 | 6 / 7 | u8 | 1 / 1 | Default profile mode / speed (136 fields 37 / 38) |
| 2 | 0–7 | u16 × 4 | 30 / 5 / 5 / 5 | Unknown; read intervals in seconds of battery T/RH sensors, mains-powered T/RH sensors, CO₂ and VOC sensors according to the app analysis |
| 2 | 8–23 | f32 × 4 | 1.0 / 5.0 / 100.0 / 0.2 | Unknown; limits for temperature, RH, CO₂ and VOC according to the app analysis |

Offsets count from the first byte after the table number.

### 83 / 89 Temperature and humidity

Request without payload. The reply is a wrapper of type 1 with length 12: the value as f32, then
8 bytes not decoded (the last one differed between reads). 83 returns a temperature, 89 a relative
humidity. Verified by reading twice in November 2026 on a controller with one indoor and one
outdoor T/RH sensor: 83 gave 26.2 and 26.3 °C, 89 gave 37.0 and 36.1 %, while the indoor sensor
reported 21.8 °C / 43.7 % and the outdoor sensor 5.2 °C / 88.5 %. Which sensor measures these
values is not known. Types 84 and 90 (external temperature and humidity in the app's list of
packet types) got no reply.

### 144 ZoneRowField

Field id = zone id × 65536 + field. Fields: 0 name (16 bytes), 1 profile (u8), 2 comfort room
temperature, 3 comfort outdoor temperature, 4 RH threshold, 5 CO₂ threshold, 6 VOC threshold
(each f32). Verified by reading: zone 1 field 0 returns the zone name, field 1 the profile. Verified by writing: field 1 (profile 253 → 0 → 253) and field 2 (comfort room temperature 20.0 → 20.5 → 20.0 °C); the zone status reflects the new value immediately, other fields stay unchanged.

### 140 DeviceRowField

Field id = device address × 65536 + field. Field 32 is the polarity of a fan unit (u8, 0 supply,
1 extract, the value at offset 41 of the device row). Like the other writes, it gets no reply;
read the device rows back.

Verified in November 2026 on two installations, with different results:

- One zone with a pair of fan units, one of them on a cable: writing the polarity of one fan unit
  switched the other fan of the pair to the opposite value as well. Both rows showed the new values
  after one second, the app showed them too, and writing it back restored both.
- Two zones with a pair each (#38): every fan unit switches on its own, so both fans of a pair can
  have the same polarity, in heat recovery and in ventilation mode, checked at the fans.

What makes the controller switch the partner along is not known (the fan on a cable is a
guess).

Field 1 is the zone of a device (`u8`, zone id 1–4), used by the action `set_device_zone` to move
a fan unit or indoor sensor to another zone. Verified in November 2026 on a single-zone controller,
moving a fan unit from zone 1 to zone 2 and back:

- The device row shows the new zone after one second; no reply to the write.
- The target zone gets the flags fan unit and has devices (4 → 44) and at once runs at the speed,
  mode and playback of the zone the fan came from (here: speed 3, heat recovery, override).
- After moving back, zone 2 drops to flag 4 again but keeps reporting that speed, mode and
  playback, so an unused zone doesn't always report speed 0. Its name stays empty.

### 142 DeviceViewRow (V5)

| Offset | Type | Content |
|---:|---|---|
| 0 | u8 | Address |
| 1 | u8 | Device type: 1 controller, 2/3 fan unit, 4 indoor T/RH sensor, 5 outdoor T/RH sensor, 6 CO₂ sensor, 8 alarm interface, 12 battery sensor, 21 Wi-Fi module, 27 iV-Twin+ fan unit (reported in #22), … |
| 2 | u8 | Hardware type (1 controller, 2 fan, 3 sensor) |
| 3 | u8 | Zone id (0 for the outdoor sensor, verified) |
| 4 | u32 | Status bits: 1 offline, 2 online, 4 config pending, 8/16/32 firmware update in progress/ready/failed, 64 battery low, 128 battery critical, 1024 device lost, 2048 alarm, 8192 service due soon, 16384 filter due soon, 32768 service expired, 65536 filter expired, 131072 time not set |
| 8 | i8 | Direct radio level in dBm; 126 = wired device, no radio level (verified: a fan unit on a cable reports 126, and the app shows it as wired) |
| 9 | u32 | Firmware version |
| 13 | 16 bytes | Name |
| 29 | f32 | Temperature |
| 33 | f32 | Humidity |
| 37 | u32 | Total runtime, seconds (inferred from a controller replaced half a day earlier: 43 200) |
| 41 | type-dependent | fan units: polarity u8, the direction the fan starts in: 0 supply, 1 extract (verified against the app on two paired fans, which report opposite values; written with DeviceRowField 32); T/RH and battery sensors: battery level f32 (percent inferred, values 62–64 seen); alarm interface: alarm u8 |
| 54 | u8 / u8 / i8 | Repeater flag, repeater address, repeated signal (127 seen when no repeater is in use) |
| 57 | u8 | Unknown, `0xFF` seen on every device |

Row length: 58 bytes for every device type (verified: controller, two fan units, indoor and outdoor
sensor; read in November 2026, after a firmware update). An earlier fan unit capture (`tests/test_client.py`,
made on the firmware listed at the top) was 60 bytes long: the type-dependent block had two more `0xFF` bytes, and the last
four bytes were the same. Read the repeater fields from the end of the row (length − 4), not from
a fixed offset. The integration does not parse them.

**Version numbers** are shown as 8 digits split 2.3.3: `5030010` → 5.30.10.

### 54 FirmwareUpdateStatus (images)

Records of 10 bytes: index `u8`, valid `u8` (1 valid), version `u32`, CRC `u32`. Index 255 is the
running image.

This is the `DataRequest` (2) use of type 54. The app uses the same type with operation `Update`
(1) to obtain a different transfer-status record; see [Firmware transfer](#firmware-transfer).

**Read-only controller check, 15 November 2026:** type 54 with `DataRequest` also answered at
master address 0. It reported controller image 5.30.11 at indices 0 and 255 (CRC `2fa606cb`)
and fan image 5.30.10 at index 2 (CRC `46db29db`). Address 159 reported running ESP32 image
1.3.11 at index 255 (CRC `6c3f48c8`). These CRCs match the downloaded encrypted payloads.
The command returns image metadata, not firmware bytes; the observed staging slots do not
establish boot partition geometry.

### Temperature reads and external measurement inputs

**App-derived:** the actual e16 product path is `IvConnectDeviceManager` → `IvConnectDevice`
→ `ZirconiaDevice`. It selects TCP or BLE and uses `ZoneViewRowV5`. Its internal/external
temperature getters send packet types 83/84 respectively with `DataRequest` and parse the
Object/Float reply described above. Neither a matching measurement setter nor a measurement
field in the known GlobalDataField, ZoneRowField or DeviceRowField definitions was found.
The separate `DummyIvConnectDevice` returns sample values and is not a controller input API.

Zone field 3 (`ExternalComfortTemperature`) is a comfort parameter, distinct from the measured
outdoor temperature in the zone view. Device-view byte offsets are not writable field IDs.
Replacing a value in Home Assistant's state does not change the controller's measurement.

**Other product family:** app 7.0.1 implements virtual input configuration in `EconiqDevice`.
The BMS screen explicitly requires that product class. Its MQTT configuration topics are
`bms/vi<n>/conf` and `bms/vi<n>/conf/wr`; the JSON contains `name`, `zone`, `typ` (0 None,
1 Temperature, 2 RH, 3 CO₂, 4 VOC). A measurement-writing topic or method was not found in
these app paths. This is not evidence of e16 virtual-sensor support.

The shared PropertyID enum names virtual input configuration IDs 109–118 and value IDs 129–138.
These belong to the PropertySync namespace, not the zone/device field namespace. Neither an
e16 handler nor the value encoding, indoor/outdoor mapping or validity period is established.
Absence of an app setter does not rule out an unused firmware handler.

**Further app-derived names:** PropertyIDs 507–538 are `ZirconiaSensorTemp1` through `Temp32`
(ID = 506 + sensor number). The shared PropertyType enum includes `Temperature = 10`, but no
concrete app call establishes that these IDs use that type, their numeric encoding, or whether
the e16 accepts them as inputs. These are leads for firmware investigation, not writable
temperature registers.

### 49 PropertySync

**App-derived, not controller-verified:** the shared serializer encodes:

| Offset | Size | Content |
|---:|---:|---|
| 0 | 2 | Counter `u16LE` |
| 2 | 1 | Number of properties |
| 3 | … | Repeated entries: property ID `u16LE`, type `u8`, data length `u8`, data |

The base class's `setPropertyPersonaliseMachine` sends this container to the master with
`Update | AcknowledgementRequest` and checks for an acknowledgement of the specific
`PersonaliseMachine` property. It is not a generic virtual-sensor setter. A shared container
and a global ID table do not establish which properties the e16 accepts or uses for control.

### 48 Time program

Each ventilation profile 1–15 (table above) has its own time program: table = profile value − 1,
32 entries per table. The payload is **not** wrapped in a DataObjectArray; it is a bare record that
ends with its own CRC-8 (same algorithm as the packet, over the bytes before it). A request without
that byte gets no reply at all.

| Offset | Type | Content |
|---:|---|---|
| 0 | u16 | Table (profile − 1) |
| 2 | u16 | Entry 0–31 |
| 4 | 8 bytes | Entry record (below) – only in replies and writes |
| last | u8 | CRC-8 |

Read: `DATA_REQUEST` with table and entry (5 bytes), the reply carries the full 13-byte record.
Write: `UPDATE` with the 13-byte record; the controller sends **no reply**, so read the entry back.
Delete: write an all-zero record.

Entry record:

| Offset | Type | Content |
|---:|---|---|
| 0 | u32 | Start time in seconds of the day |
| 4 | u8 | Days: bit0 Monday … bit6 Sunday (0 = entry unused) |
| 5 | u8 | Fan mode, same table as UserOverride (1 heat recovery, 2 ventilation, 3 pause flap closed, 4 pause flap open) |
| 6 | u8 | Speed 0–4 |
| 7 | u8 | Type: 1 fan |

Verified on a real controller: all 15 tables read (the built-in profiles 1–6 hold default
programs with 5–13 entries, custom profiles were empty); one entry of an unused custom profile
written, read back and deleted, all other entries unchanged.

> ⚠️ Table **and** entry 65535 address the whole store (checksum over all tables, or one table with
> entry 65535). According to the app analysis, the same record sent as `UPDATE` resets **all** time
> programs – deliberately not tested. The client never sends ids outside 0–14 / 0–31.

## Firmware catalog

The app asks a Firebase function which firmware is current:

```
POST https://europe-west3-volution-group-apps.cloudfunctions.net/getBrandHardwareTypes
{"data": {"brand": "inventer"}}
```

The reply lists `hardwareType` (6 Wi-Fi module, 1 controller, 2 fans, 3 sensors), `version` and
checksums. It needs no authentication. The checksum of the running ESP32 image matched the
catalog entry. Installing firmware (packets 52–55, encrypted images) is left to the official app.

### Firmware download

**App-derived request; download endpoint checked on 15 November 2026:** the app obtains a
temporary URL with:

```text
POST https://europe-west3-volution-group-apps.cloudfunctions.net/downloadFirmwareFile
{"data": {"hardwareType": 6, "version": 1003011}}
```

The URL is at `result.success.signedUrl`. The request takes a hardware type and integer version;
the four inspected downloads required no device identity, personal PSK or authentication.
Do not store temporary signed URLs in the repository. Firmware files and app artifacts remain
outside version control; [the research record](firmware-research.md#inspected-firmware-files)
contains sizes, versions and hashes for identification.

### Firmware container

**App-derived layout, file-checked against the four downloads:** the file has a 256-byte
prefix followed by encrypted image bytes. The app serializes a **64-byte transfer header**,
consisting of 48 persistent bytes and 16 variable bytes; it starts reading image bytes at
**file offset 256**. These are different lengths.

| Offset | Size | Content |
|---:|---:|---|
| 0 | 4 | Container magic `u32LE` |
| 4 | 4 | Integer firmware version `u32LE` |
| 8 | 4 | Decrypted image size `u32LE` |
| 12 | 4 | Decrypted image CRC `u32LE` |
| 16 | 4 | Hardware type `u32LE` |
| 20 | 16 | Encryption IV |
| 36 | 4 | Encrypted image size `u32LE` |
| 40 | 4 | Encrypted image CRC `u32LE` |
| 44 | 4 | Header CRC over bytes 0–43, `u32LE` |
| 48 | 1 | Encryption mode in the transfer header |
| 49 | 1 | Memory bank in the transfer header |
| 50 | 4 | Transfer/resume offset `u32LE` |
| 54 | 10 | Rest of the variable transfer-header area |
| 64 | 192 | Rest of the file prefix |
| 256 | n | Encrypted image bytes |

In all four inspected files, bytes 48–255 are zero. The app sets encryption mode 1 (`AesCbc`),
bank and transfer offset before sending the header. Zero in the file's mode byte therefore
does not imply plaintext. Mode 0 is named `NotEncrypted` in the app; device acceptance of that
mode has not been tested. AES key size and padding contents are not established.

The app's `stm32Crc32` starts at `0xFFFFFFFF`, uses polynomial `0x04C11DB7`, processes each
little-endian 32-bit input word most-significant-bit first, and applies no final XOR. It is
not `zlib.crc32` over the file. The four inspected header/data ranges are word-aligned.
For each file, encrypted size, encrypted-payload CRC and header CRC matched the file and
catalog fields. The decrypted CRC cannot be checked without plaintext.

Container magic values were `0x0C0DE003` (ESP32), `0xC0DE0003` (controller), `0xC0DE0002`
(fans), `0xC0DE0001` (sensors). They are not established CPU identifiers.

### Firmware transfer

**App-derived only; no upload or installation tested during this investigation.**

| Type | Operation | Purpose in the app |
|---:|---|---|
| 52 | Update (1) | Send the 64-byte transfer header |
| 53 | Update (1) | Send an image chunk |
| 54 | DataRequest (2) | Read the image list, as used by the integration |
| 54 | Update (1) | Obtain transfer status, despite the operation name |
| 55 | Update (1) | Apply the prepared update |

The app sends controller/fan/sensor images to master address 0, ESP32 images to address 159.
Preferred staging banks are 1 (controller), 2 (fans), 3 (sensors), subject to available banks;
ESP32/gateway bank selection uses 0. These bank numbers do not establish flash addresses or
the number of bootable partitions.

After sending a header with initial transfer offset 0, the uploader waits for `Recording`,
then sends slices from file offset 256 in chunks of at most 88 image bytes. The type-53 payload is:

| Payload offset | Size | Content |
|---:|---:|---|
| 0 | 3 | Image byte offset `u24LE` |
| 3 | 1 | Number of data bytes |
| 4 | 1–88 | Image data |

The app calls the offset `blockIndex`, but supplies chunk number × 88. Its serializer writes
a `u32LE`, then overwrites its highest byte with the data length. For non-ESP32 targets it
pads a short final chunk with zeros to 88 bytes; for ESP32 it retains the shorter length.
Upload windows contain up to 32 chunks for non-BLE connections and one for BLE. On a transfer
fault, the uploader can resend the header with `nextExpectedIndex` as the resume offset.

The type-54 `Update` reply has at least ten bytes:

| Offset | Size | Content |
|---:|---:|---|
| 0 | 4 | Last received index `u32LE` |
| 4 | 4 | Next expected index `u32LE` |
| 8 | 1 | Last error |
| 9 | 1 | Current state |

The app's state enum is 0 Idle, 1 Recording, 2 Validating, 3 SendingApply, 4 ApplyValidating,
5 ReadyToApply, 6 UpdatePreparing, 7 SendingBinary, 8 Applying, 9 UpdateCompleted, 10 Fault.
It waits for `ReadyToApply` before separately applying the update. Error names cover bad CRC,
internal/external flash access, invalid bank/offset and slave validation; they do not establish
flash geometry or recovery guarantees.

The inspected path reads the downloaded bytes and sends their encrypted slices without
decrypting them in the app. No firmware key was found in that path. This suggests device-side
decryption; it does not establish key storage, key scope, Secure Boot, flash encryption or
whether a modified image would be accepted. The local TLS-PSK is not a demonstrated firmware
or radio key. Exact ESP32 variant and the controller/fan/sensor CPU models remain unknown;
the app's separate STM32WL hardware types 16–18 do not identify the catalog's types 1–3.

## Bluetooth LE onboarding

### Device information reads

**Read-only controller check, 15 November 2026:** standard Device Information Service reads
were possible without requesting pairing or writing a PIN. Characteristic `0x2A27` (hardware
revision) returned `02.00`; `0x2A28` (software revision) returned `1.03.11`; `0x2A26` (firmware
revision) returned `5.30.11`. The full UUIDs have the standard Bluetooth base suffix
`-0000-1000-8000-00805f9b34fb`. No GATT write or notification subscription was used.
The hardware revision string does not identify ESP32 silicon revision, module or flash size.

### Pairing characteristics

| Service / characteristic | UUID |
|---|---|
| Authentication service | `e6834e4b-7b3a-48e6-91e4-f1d005f564d3` |
| Device id | `673de933-963b-4298-bfc1-b0ccdada690a` |
| TLS identity (discovery id, not the PSK identity) | `98faf8a5-1ee6-4b0c-911e-dc37bff5206f` |
| TLS key (the PSK) | `638ff62c-3823-4e0f-8179-1695c46ee8ad` |
| PIN (`u32` LE) | `4cad343a-209a-40b7-b911-4d9b3df569b2` |
| PIN confirmation | `d1ae6b70-ee12-4f6d-b166-d2063dcaffe1` |
| Protocol service | `e6ec2fd8-e888-4eb2-9680-e78ed6ea89e1` |
| Fragment characteristic | `e6ec2fd8-e888-4eb2-9681-e78ed6ea89e1` |

In pairing mode (LED blinking blue) identity and key are readable. **Read them before writing
the PIN** – after the PIN is confirmed the controller returns zeros (verified).

BLE frames are 20 bytes: `(sequence << 4) | count`, CRC-8 over the 17 padded payload bytes,
acknowledge byte, 17 payload bytes. Sequence numbers start at **1**. Replies are read from the
fragment characteristic; every received fragment is acknowledged with a frame `00 00 <seq>` plus
zeros. The integration itself does not use BLE.
