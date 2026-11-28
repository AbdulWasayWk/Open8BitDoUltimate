# 8BitDo Ultimate 2 Wireless: configuration protocol

Derived from the official **8BitDo Ultimate Software V2 1.38** (Windows): the C# front end (.NET single-file bundle,
`AdvanceSuper.*`) and its native `8BitDoAdvance.dll` (32-bit debug build). Tools in `tools/re/`. Items marked
**(hw)** were confirmed on the user's hardware; everything else comes from the official code.

## Devices

| USB ID | What | Interfaces |
|---|---|---|
| `2dc8:310b` | controller on USB **or** the receiver with the controller linked, X-input mode | X-input + vendor HID |
| `2dc8:6012` | the controller's own ID (`PID_Ultimate2`) | vendor HID |
| `2dc8:6013` | the 2.4 GHz receiver with no controller linked (`PID_Ultimate2RR`) **(hw)** | vendor HID only |

Vendor HID interface: usage page `0xFFA0` (as 6012/6013) or **`0xFF7A`** (as 310b, interface 2), usage 1; input
report `0x02` (63 bytes), output report `0x81` (63 bytes) **(hw: report descriptors)**. Everything below is on that
interface. Bluetooth / Switch mode isn't configurable. The 310b also has interface 0 (X-input, xpad) and interface 1
(keyboard, mouse, consumer HID).

**Linux caveat (hw):** the receiver relays configuration only while the host is reading the X-input endpoint
(Windows' driver always does; Linux's xpad only while the pad's input device is open). Without that, the first
configuration request makes it drop the link and the controller switches off. Keep `/dev/input/eventN` of the
X-input interface open (read-only) while talking to it.

The app identifies what's behind a `310b` with the identify command: PID `0x6012` = controller on the cable,
`0x6013` = receiver (then "the controller" means the one linked to it; the receiver forwards configuration).

Editions (byte `edition` below): 0 standard, **2 Wuchang** (明末, "MINGMO" in the code), 3 Honkai: Star Rail –
Evernight, 4 Clear Blue. Only difference for the protocol: the "lights off" mode value (5, or 6 on edition 2).

## Framing

```
out: 81 | ch | cmd:u16 | sub:u16 | len:u16 crc:u16 | total:u32 | offset:u32 | data… | zero-padded to 64
in:  02 | ch | a:u16   | b:u16   | len:u16 crc:u16 | total:u32 | offset:u32 | data…
```

* `ch` = `0x04` configuration, `0x05` firmware update, `0x06` firmware update of the controller *through the
  receiver*. (Some fixed queries use other first bytes, see below.)
* `crc` = CRC-16/MODBUS (init 0xFFFF, reflected poly 0xA001) of the data area. Block reads/writes, macro packets,
  theme and platform packets carry it (zero-length data → 0xFFFF); save / report-state / macro-erase / rumble don't.
* Data: ≤ 45 bytes for config blocks, ≤ 32 for macros, ≤ 46 for firmware.
* **Read requests carry `len` bytes of 0xCC** as data (the official debug build never initialises that buffer) and the
  CRC of them. We send the same.
* Config replies: `a = 4`, `b = cmd`. Update replies: `a = status` (0 OK, 1 failed), `b = cmd` **(hw)**.
* The official reader waits 50 ms per report, 10 reports per request, and retries a request up to 30 times.

## Identification and session

| Request | Reply |
|---|---|
| `81 04 00 01` (identify, cmd 0x0100) | `02 04 04 00 00 01 …`; `[18..19]` firmware ×100, `[20]` beta, `[22..23]` PID **(hw: `68 00 … 13 60` = receiver 1.04)** |
| `81 05 00 21 01` (version) | `02 22 ver:u16 beta edition@[6]` **(hw)** |
| `81 05 08` | `02 05 00 00 08 00 …`, PID at `[18..19]` **(hw)** |
| `81 04 05 01` (mode, cmd 0x0105) | `[18]` = 1 X-input (gamepad mode 3), 0 D-input (mode 1) |
| `81 04 21 01 00 00 06` (cmd 0x0121, via receiver, only when it enumerates as 310b) | `[19..20]` controller firmware ×100, `[21]` beta, `[23]` edition; `[18]` = 0x64 seen (battery %?) **(hw: `64 6c 00 00 00 02` = 1.08, Wuchang)** |
| cmd 0x07 sub 0/1 | live button reports off/on; the app turns them off around every configuration exchange |
| cmd 0x14 sub = gamepad mode | selects which platform's settings the following reads/writes address (sent before reading) |
| cmd 0x08 sub = ms, len = left \| right<<8 | vibration test: run the motors (0..255) for `ms` |

Gamepad modes: 0 Switch, 1 D-input (Android), 2 macOS, 3 X-input (Windows). Each keeps its own settings.

## Configuration image (1592 bytes)

Read: cmd 2, `total` 0x638, `offset`, `len` = min(45, remaining); the reply echoes the request header (len, crc,
total, offset) and carries the data **(hw)**. Write: cmd 1 with
data at `offset` (the reply's `len` says how much was taken), any number of times, then **save**: cmd 6 sub 0x123
(wait up to 3 s for its reply). The official app writes either the whole image or one field (offset/len of that
field) followed by a save; the firmware doesn't check the image's CRC field.

Layout (little-endian, `[3]` = one per profile slot), offsets checked against the native writers:

| Offset | Size | Field |
|---|---|---|
| 0x000 | 3×4 | slot in use (`0x20200911`) |
| 0x00C | 4 | CRC-16 of the image (app computes it, firmware ignores it) |
| 0x010 | 2 | gamepad mode |
| 0x012 | 2 | current (active) slot |
| 0x014 | 3×32 | profile names (UTF-8, 0xFF-filled = empty) |
| 0x074 | 3×12 | vibration: flag, `float` left, `float` right (0, .2, .4, .6, .8, 1.0) |
| 0x098 | 3×8 | sticks: flag, left (dead zone, range), right (dead zone, range), 0..128 |
| 0x0B0 | 3×8 | triggers: flag, LT (start, end), RT (start, end), 0..255 (Switch mode default start 77) |
| 0x0C8 | 3×8 | flag, feature bits (below) |
| 0x0E0 | 3×92 | mapping: flag, 22 × u32 (below) |
| 0x1F4 | 3×216 | macros: flag, count u8, 3 pad, 4 × 52-byte headers (below) |
| 0x47C | 3×8 | trigger-vibration range: flag, (start 1..91, end 9..100) × 2 |
| 0x494 | 3×12 | gyro: flag (`0x20190000` = off), key u32, activation u8 (1 hold, 2 toggle), sensitivity 1..10, dead-zone compensation 0..100, stick (0 off, 1 right, 2 left) |
| 0x4B8 | 3×12 | lighting "dynamic": flag, colour, background (0xRRGGBB) |
| 0x4DC | 3×16 | lighting "hotwheel": flag, colour, background, speed u8 (1..15, default 7) |
| 0x50C | 3×100 | lighting "custom": flag, 24 colours (12 around the left stick, 12 around the right) |

### Mapping table

Index (physical button): 0 A, 1 B, 2 X, 3 Y, 4 LB, 5 RB, 6 LT, 7 RT, 8 L3, 9 R3, 10 View/−, 11 Menu/+, 12 ☆,
13 Home, 14 ↑, 15 ↓, 16 ←, 17 →, 18 PR, 19 PL, 20 L4, 21 R4.

Value = bitmask of outputs: A 0x2000, B 0x1000, X 0x10, Y 0x20, LB 0x400, RB 0x800, LT 0x4000, RT 0x8000,
L3 0x2, R3 0x4, View 0x8, Menu 0x1, Home 0x20000, ☆/share 0x10000, screenshot 0x400000, turbo 0x800000,
auto-turbo 0x1000000, PR 0x2000000, PL 0x4000000, L4 0x200000, R4 0x40000000, ↑ 0x200, ↓ 0x100, ← 0x80, → 0x40;
0 = disabled. RT/Home come from `AutoR2AndHome`: `changeKey` (RT 0x8000, Home 0x20000) on every pad but the old
SN30 Pro+ firmware (`originalKey`, the reverse). Writing RT = 0x20000 on the Ultimate 2 makes RT press Guide.

A new controller's image is **all 0xFF** except mode / current slot (current slot 3 = no profile, built-in layout)
**(hw)**. The app creates a profile from a template (`temp_new`): every section flagged, mapping = `getKeys`
(identity; in Switch mode A↔B, X↔Y and ☆ = screenshot; extra buttons 0), sticks 17..128, triggers 0..255 (77..255 in
Switch mode), vibration 1.0/1.0, trigger-vibration 1..100, gyro off (flag 0x20190000, sensitivity 10, dead-zone 40),
dynamic #260032/#084E50 (edition 3: #340007/#260032, edition 4: #546C80/#003C70), hotwheel #CC6200/#CC0000 speed 7,
custom 24 × #7E3200; then sets `flag[slot]` and writes the image.

The official UI offers per button: A B X Y LB LT L3 RB RT R3 View Menu Home ↑ ↓ ← → disabled; on ☆ also turbo
(= its 0x10000 default) and auto-turbo.

### Feature bits

Shown for the Ultimate 2: 0x1/0x2 invert left X/Y, 0x4/0x8 invert right X/Y, 0x10 swap sticks, 0x80 swap LT/RT,
0x100 swap D-pad and left stick. Defined for other pads: 0x200 trigger mode, 0x400 right stick to triggers,
0x800 motion enhance, 0x1000 dead-zone mode, 0x2000 4-way, 0x4000 sleep, 0x8000 trigger vibration, 0x10000 upward,
0x20000 front, 0x40000 after.

### Macro headers (52 bytes, 4 per slot)

`name[32] · mode u8 · special u8 · steps u16 · region offset u16 (index × 0x1000) · 2 pad · trigger u32 · repeat u32
· interval ms u32`. Repeat: 1 = once, 0xFFFFFFFF = while held, N = N times (≤ 99). Trigger uses the **macro bit
layout**: the same values as the mapping bits; allowed triggers: A B X Y ↑ ↓ ← → PR PL L4 R4
LB LT L3 RB RT R3 View Menu ☆.

### Macro steps

Each macro has a 4 KiB region per (mode, slot): `sub = mode << 8 | slot`.

* Erase: cmd 0x104, `len` 0x1000, `offset` = index × 0x1000 (no CRC); reply within 3 s.
* Write: cmd 0x103, 32-byte chunks at `offset` = index × 0x1000 + pos, `total` = index × 0x1000 + padded length;
  then save (cmd 6 / 0x123).
* Read: cmd 0x102, `offset` = index × 0x1000 + pos, `total` = steps × 10.

Step (10 bytes): `ms u16 · keys u16 · triggers u16 · left stick u16 · right stick u16`. Keys: A 0x2000, B 0x1000,
X 0x10, Y 0x20, LB 0x400, RB 0x800, LT 0x4000, RT 0x8000, L3 2, R3 4, View 8, Menu 1, ↑ 0x200, ↓ 0x100, ← 0x80,
→ 0x40. Sticks: x | y<<8 with 0x00/0x7F/0xFF (centre 0x7F7F). Up to 200 steps, ≤ 60000 ms each.

## Lighting mode

cmd 0x40 sub = mode (2 dynamic, 3 hotwheel, 4 custom, 5 off, 6 off on the Wuchang edition); cmd 0x41 reads it
(`data[0]`). Applies immediately.

## Firmware update

Server (no login, no personal data): `POST https://support.8bitdo.com/restapi/link/v1/client/firmware/select?firmware_type=T&beta=0|1`
(empty JSON body) → `{code: 200, data: [{file_version, fileURL, fileSize, md5, readme_en, …}]}`. T = 94 controller,
95 receiver **(hw: 1.10 / 1.09 and 1.06 / 1.04 listed)**. The "md5" is the MD5 of the file size as decimal text.

File: 28-byte header `version×100 · 0x5000 · image size · PID · checksum · 0 · 0`, then a Telink image (`KNLT` at 8,
code size at 0x18, CRC-32 without final xor in the code's last 4 bytes; verified on all three files).

Procedure (`JPUpdateThread`, PIDs 0x6012/0x6013, channel 0x05, or 0x06 for the controller through the receiver):

1. `C1` (the app's initDevice; reply data carries the PID).
2. For each 4 KiB block: `C3` CRC request (data: offset u32, len u32, 4 × 0xCC) → reply `data[0..1]` = CRC-16 of
   that flash range; if it equals the file's block CRC skip it, else `04` erase (offset in the `offset` field) and
   `03` write in 46-byte chunks (`len` = `total` field = chunk size, `offset` = address).
3. Verify: every block's `C3` must match.
4. `C4` finish: data `size u32, version u32`, `len` = `total` = 8.
5. `07` reset (`len` = `total` = 8, no data).

Each command: up to 3 tries, 100 ms apart, 3 s for the reply; status 1 = failure. **(hw: receiver 1.04 → 1.06,
4.2 s, every reply `02 05 00 00 <cmd> …` with status 0; the reset is answered before the reboot; after activation
the update area keeps the new image. Controller 1.08 → 1.10 through the receiver on channel 0x06: 37 s, replies
arrive with channel byte 0x05, the controller restarts and relinks without the receiver re-enumerating.)** **(hw)** `C3` without `C1` works on
the receiver and returns `0xBFFE` for every block = CRC of erased flash: the update area is blank, so the image goes
to a spare bank and the running firmware is untouched until `C4` + reset (Telink OTA).
