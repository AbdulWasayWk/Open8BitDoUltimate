# Open8BitDo (Open8BitDoUltimate): project source of truth

> Single source of truth for goals, decisions, status and findings. **Update it as work progresses.** Wire-level
> detail lives in `docs/PROTOCOL.md`; summarise it here.

## Goal

Linux replacement for 8BitDo's Windows-only **Ultimate Software V2** for the user's **8BitDo Ultimate 2 Wireless
(Wuchang: Fallen Feathers edition)** (user request 2026-11-28): firmware updates, button remapping "and any other
features it might have", RGB lighting; drop the bloat; don't break anything. The user has never used the official
app; full autonomy. Sibling projects (same playbook): OpenGK6X, OpenNollie in `/media/Storage/Coding Projects/`.

## Environment facts

- Host: CachyOS, KDE Plasma 6, Python 3.14, `python-hidapi` 0.14 (`hid.device()` API), PySide6 6.12, no venv.
  Tools: `objdump`, `7z`, `wine` (unused). No dotnet/ILSpy/Ghidra: own tools in `tools/re/`.
- **Receiver: USB `2dc8:6013`** "Ultimate 2", one HID interface (usage page 0xFFA0, report 0x02
  in / 0x81 out), `/dev/hidraw2` at the time. Firmware **1.04** (identify reply, 2026-11-28). The controller was off,
  so nothing behind it yet. Access: Steam's `60-steam-input.rules` grants uaccess to all `2dc8` hidraw nodes.
- Vendor app: `vendor-app/8BitDo_Ultimate_Software_V2_Windows_V1.38.zip` (from the user, gitignored). Official
  firmware files (from 8BitDo's server) in `vendor-app/firmware/`: controller `u2_1.10.dat`, receiver
  `u2rr_1.04.dat`, `u2rr_1.06.dat`.
- Git: public repo **github.com/AbdulWasayWk/Open8BitDoUltimate** (`origin`, SSH; branch `master`),
  GPL-3.0-or-later. The user asked to create and push it (2026-11-28); keep pushing finished work.

## The official app (what was read)

`8BitDo Ultimate Software V2.exe` = .NET 6 WPF single-file bundle (`AdvanceSuper.*`, 104 MB main DLL, mostly images)
+ native `8BitDoAdvance.dll` (MFC, x86, **debug build** with log strings, so readable). The Ultimate 2 is
`Ultimate2_4Advance2` / `Ultimate2_4Advance2UI` (C#) over native `readUltimate2` / `writeUltimate2*` / `ReadMacro` /
`WriteMacro` / `EraseMacro` / `writeUltimate2theme` / `JPUpdateProcessGamepad`. Other files: `RTKHIDKit.dll`, `dfu4.exe`,
`DriverLibrary.dll` (mice), `data/Autoupdate.exe` (self-updater): not used for this controller.

Bloat not ported: `HttpTool.ErrorReturnThread` (error reports with local IP + region), `StatisticsFirmware`,
`firmware/Activity`, `sFingerPrint` PC fingerprint, activity pop-ups, self-updater, beta toggle hidden in settings.

## Protocol summary

`docs/PROTOCOL.md`. 64-byte reports `81 ch cmd sub len|crc total offset data`; ch 0x04 config, 0x05 update,
0x06 update through the receiver. Config = one 1592-byte image (3 slots: mapping, sticks, triggers, features,
vibration, gyro, lighting, macro headers, names) read with cmd 2 / written with cmd 1 + save (6/0x123). Macros' steps
in 4 KiB regions (0x102/0x103/0x104). Lighting mode cmd 0x40/0x41. Platform select 0x14, report state 0x07,
vibration test 0x08. Firmware: C1, per 4 KiB block C3 CRC → 04 erase + 03 write, verify C3, C4 finish, 07 reset.

## Architecture

```
open8bitdo/
  protocol.py   packets, CRC, reply parsing (pure)          firmware.py  server API, .dat checks, Updater
  config.py     1592-byte image accessors (byte-exact)      device.py    hidapi transport, identify, read/write
  buttons.py    button tables, mapping + macro bit layouts  session.py   backups, apply diff, restore (CLI + GUI)
  macros.py     10-byte steps, text form                    simulator.py fake controller/receiver for tests
  cli.py        `open8bitdo …`                              gui/         PySide6 app (state.py = device thread)
tests/          unittest: golden packets, image layout, macros, firmware procedure + device ops vs the simulator
packaging/      PKGBUILD, 70-open8bitdo.rules, desktop file    tools/  install-user.sh, re/ (RE tools)
```

## Decisions

- Mirror the official packets byte for byte, including the 0xCC filler in read requests (debug-build artefact).
- Write only changed byte ranges of the image, then one save (the official app writes single fields + save).
- Keep unknown bytes/flags untouched; expose only the options the official app shows for the Ultimate 2.
- Backup of the device image before the first write per session (`~/.local/state/open8bitdo/backups/`).
- GUI edits a buffer; "Save to controller" writes. Lighting mode applies immediately (as the official app does).
- Firmware: verify PID, size and the Telink CRC before sending; same procedure/retries as the official app.
- The platform select (cmd 0x14) is sent with the controller's current mode before reading (official order).

## Definition of done

- [x] RE: config image, mapping, sticks/triggers/features, vibration (+ test), gyro, lighting, macros, names,
      identification, firmware server + file format + update procedure
- [x] Core library + 53 unit tests + scripted GUI smoke test (simulator) (packets vs official builders, layout vs native writers, update flow vs simulator)
- [x] CLI for every feature; GUI (Buttons, Sticks & triggers, Vibration, Lighting, Motion, Macros, Profiles & backup,
      Firmware); checked offscreen against the simulator and the real receiver
- [x] Read-only hardware checks on the receiver: identify, version, PID query, firmware CRC reads (C3) all answer as
      expected (2026-11-28)
- [x] Packaging: PKGBUILD, udev rule, desktop file, icon, install-user.sh, README, PROTOCOL.md; PKGBUILD verified
      from a fresh GitHub clone (makepkg: 52 tests, package contents) 2026-11-28
- [x] Controller picture redrawn after the real Ultimate 2 (user request 2026-11-28: "6 buttons on the front"):
      View, Home, Menu, square button, ★, Profile + LEDs; back view with LT/RT, L4/R4, PL/PR; edition colours.
      Home/★ not remappable (as in the official app, whose Ultimate 2 hotspots are the other 20 buttons)
- [x] Read-only on the controller through the receiver: identify, mode, controller info, full image, lighting mode,
      macros; GUI and CLI against the real controller (2026-11-28, after the pad keep-alive fix)
- [x] First writes (user's OK, 2026-11-28): vibration test acked, lighting mode 3→2→3 read back, profile 1 created
      (official template, 527 bytes, read back identical, slots 2/3 untouched) with L4 → A; user switched to it with
      the Profile button (active slot 3 → 0) and L4 arrived as BTN_SOUTH on the pad
- [ ] Still to try on hardware: a macro, the gyro, custom LED colours (+ LED order), sticks/triggers/vibration levels
- [ ] On the cable (USB): same checks
- [x] Firmware update on hardware: **receiver 1.04 → 1.06** (user's go-ahead, 2026-11-28), standalone mode (6013),
      4.2 s, 921/921 packets, no retries; reboots as 1.06; controller links again (310b) and is configurable
- [x] **Controller firmware 1.08 → 1.10 through the receiver** (channel 0x06, user's go-ahead, 2026-11-28): 37 s,
      3306/3306 packets, no retries; controller reboots and relinks by itself; settings image unchanged
- [x] GitHub repo created and pushed (user's request, 2026-11-28)

## Open questions (verify on hardware)

- A/B, X/Y naming: new profiles use the official `getKeys` layout (identity in X-input; Switch swaps A/B, X/Y). The
  `clearMapping` B,A,Y,X table looks like a leftover and isn't used. Still confirm by pressing a remapped button.
- LED order in the custom ring editor (assumed clockwise from the top, left ring then right).
- Battery: controller-info byte 18 read 100 → 99 → 100 (after docking): the battery percentage; not shown in the
  app yet.
- Through the receiver, firmware C3 for the controller uses channel 0x06: untested.

## Findings log
- 2026-12-03: **Installed as the Arch package `open8bitdo-git`** (r5.g5422f4f, user request), replacing the user install:
  code changes in this checkout reach the installed app only after a rebuild + reinstall. Backups checksummed
  before/after: identical; nothing written to the controller. (source: install session)
- 2026-11-28: **Bug fixed: RT and Home bits were swapped in `MAP_BITS`.** User: "On profile 2, pressing RT opens the
  steam overlay". Profile 2 (made in our GUI) held RT = 0x20000, Home = 0x8000. Official `AutoR2AndHome` (called
  before every read) picks `changeKey()` (KEY_R2_MAP 0x8000, KEY_HOME_MAP 0x20000) for every pad except an SN30 Pro+
  with firmware ≤ 3.02 (`originalKey()`, the reverse); I had read it backwards. So 0x20000 = Guide on the Ultimate 2,
  and mapping and macro bits are the same for every shared button. Test added. Profiles created before this fix carry
  the swap and need RT/Home rewritten. With the user's OK the user's profile 2 was repaired the same evening (entries
  7/13 → 0x8000/0x20000; 4 bytes changed at 0x15d/0x175, read back, other slots untouched). (hw + vendor-app)
<!-- newest first: YYYY-MM-DD: finding (source) -->
- 2026-11-28: Official images (`8BitDo Ultimate Software V2.g.resources`, e.g. `resource/mapping/ultimate2_mapping_mm.png`,
  `back_ultimate2_1_mm.png`) show the front: View · Home · Menu, square-icon button · ★, Profile pill + 3 LEDs; back:
  L4/R4 (yellow on Wuchang) under the triggers, PR/PL paddles, BT/2.4G switch. Official remap hotspots
  (`CustomizePosition.getUltimate2`) = 20 buttons, not Home (13) or ★ (12); the square and Profile buttons aren't in
  the mapping table. Mapping index 12 (★) defaults to 0x10000, or screenshot in Switch mode. (vendor-app)
- 2026-11-28: **Controller flashed 1.08 → 1.10 wirelessly** (receiver 310b, channel 0x06; replies come back on
  channel 0x05): dry run 36 C3 in 1.0 s (update area erased: 0xBFFE, last half-block 0x3F00 = CRC of 0xFF × 0x800);
  flash = C1, 36 × (C3, 04, 03 × ~89), 36 × C3 verify, C4 (0x23800, 0x6E), 07 → 37 s, all status 0. The receiver
  stays enumerated; the controller restarts and relinks; identify then reports 1.10; full settings read unchanged.
  Docking the controller switches it off. Log: `captures/controller-1.08-to-1.10-wireless-flash.log`. (hw)
- 2026-11-28: **Receiver flashed 1.04 → 1.06** with our updater (controller off, receiver as 6013, channel 0x05):
  C1 → reply `02 05 00 00 c1 …`; 10 × (C3, 04 erase, 03 write × ~89); verify 10 × C3; C4 (size 0x9E00, version 0x6A);
  07 reset → reply, re-enumerated 1 s later as 6013 reporting 1.06. All 921 replies status 0, no retries, 4.2 s. After
  activation the update area still holds the 1.06 image (C3 = file CRCs). Log: `captures/receiver-1.04-to-1.06-flash.log`.
  Controller (1.08) links to it and reads/writes as before. (hw)
- 2026-11-28: User asked to undo the test: L4 set back (layout = factory), then profile 1 deleted by restoring its
  bytes from the pre-test backup (0xFF) → image identical to factory except the live header (active slot still 0
  until the Profile button is pressed). "Delete profile" added (CLI `delete`, GUI button) using this factory-blank
  method rather than the official flag-zeroing. (hw)
- 2026-11-28: **Remap verified end to end**: profile 1 written (flag[0] = 0x20200911 + template + L4 → A bit 0x2000),
  Profile button → active slot 0, pressing L4 → `BTN_SOUTH` on xpad. Confirms the mapping table semantics (index 20 =
  L4, value = output bits) and that a profile created our way is accepted by the firmware. Rumble (cmd 8) and theme
  (0x40/0x41) acked and read back; the user didn't watch the first run (re-run 06:56, awaiting their report). (hw)
- 2026-11-28: **Controller on → receiver re-enumerates as `2dc8:310b`** "8BitDo Ultimate 2 Wireless Controller for PC",
  bcdDevice 1.14: if0 X-input (xpad), if1 keyboard+mouse+consumer HID (hidraw2), **if2 vendor HID usage page
  0xFF7A** (not 0xFFA0; report 0x02 in / 0x81 out, 63 bytes; hidraw13). The official FindHid also picks 0xFF7A/usage 1
  on 310b. Fixed `device.find()` (any vendor page ≥ 0xFF00). (hw)
- 2026-11-28: **Controller is factory blank**: the 1592-byte image reads all 0xFF except mode 3 / current slot 3 (=
  no profile, built-in layout); no macros. Controller firmware **1.08**, edition **2 (Wuchang)**, lighting mode 3
  (Hotwheel). Controller-info reply byte 18 = 0x64: probably battery % (unconfirmed). The official app creates
  profiles from `temp_new` (stick dead zone 17, edition colours, gyro off with sensitivity 10…) + `copyFile`
  (flag[slot] set) + full write; implemented as `Config.init_slot`, done only for a slot the user changes. (hw +
  vendor-app)
- 2026-11-28: **Fix: hold the X-input pad open.** With `/dev/input/eventN` of the 310b's X-input interface open
  (read-only, no grab) xpad polls that endpoint (Windows' driver always does) and then everything answers: identify,
  mode (1 = X-input), controller info (fw 1.08, edition 2), version, config reads; the controller stays linked.
  `Device._hold_pad()` does this automatically. (hw)
- 2026-11-28: Sending identify `81 04 00 01` to the 310b vendor interface **while nothing has the pad open** → no
  reply and ~2.5 s later the controller switches itself off (user saw it off), receiver back to 6013. Reproduced 3×;
  open/close of the hidraw without writing doesn't do it (test A); writing does (test B). Autosuspend was off. In 6013
  mode the receiver answers only for itself (identify, version). (hw)
- 2026-11-28: Receiver firmware CRC reads work without the C1 init: `81 05 c3 … 0c 00 crc …` → `02 05 00 00 c3 00
  0c 00 … fe bf 00 f0 0f`; every 4 KiB block = 0xBFFE = CRC of 0xFF × 4096 (last block 0x21FC = 0xFF × 0xE00). The
  OTA area is blank → updates go to a spare bank. (hw)
- 2026-11-28: 8BitDo server: controller (type 94) 1.10 (2026-05-13, macro LT/RT fix) and 1.09; receiver (95) 1.06
  (2025-09-22, SteamOS fix) and 1.04. All three files: Telink image, CRC trailer verified. (server)
- 2026-11-28: Receiver identify: PID 0x6013, firmware 1.04, edition byte 0 on the receiver itself. (hw)
- 2026-11-28: Editions in the app: 2 = MINGMO/Wuchang ("Ultimate 2 Wireless Controller - WUCHANG"), 3 = Star Rail
  Evernight, 4 = Clear Blue; lights-off mode 6 on edition 2, 5 otherwise. (vendor-app)
- 2026-11-28: Debug build: read request data areas are uninitialised 0xCC with a CRC over them; CRC-16/MODBUS
  everywhere; the image's own CRC field is never re-sent on partial writes (firmware can't be checking it). (vendor-app)
