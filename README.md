# Open8BitDo

An open-source Linux app for the **8BitDo Ultimate 2 Wireless** controller (all editions, made for the
**Wuchang: Fallen Feathers edition**): everything 8BitDo's Windows-only *Ultimate Software V2* does for this
controller, without the Windows app. Settings are stored in the controller, so they work everywhere afterwards:
any PC, console mode, no software running.

![Buttons page](docs/screenshots/buttons.png)

## What it can do

- **Button mapping** for each of the three on-controller profiles, including the four extra buttons (L4, R4 and the
  two back paddles), the ☆ button's turbo / auto-turbo, and disabling buttons. A picture of the controller shows
  what's changed.
- **Sticks**: dead zone and range per stick, invert X/Y, swap the sticks, swap D-pad and left stick.
- **Triggers**: start/end points, swap LT and RT.
- **Vibration**: strength of each motor, with a test button.
- **Lighting** (the RGB rings around the sticks): Dynamic and Hotwheel effects with colour, background and speed,
  **Custom** colour for each of the 24 LEDs, or off.
- **Motion (gyro)**: turn tilt into left- or right-stick movement, switched on by a button you choose (hold or
  toggle), with sensitivity and dead zone.
- **Macros**: four per profile, on almost any button; steps of buttons and stick directions with their own timing,
  played once, N times or while held. A table editor plus a text form (`a+lb 120; - 50; ls-up+rt 200`).
- **Profiles**: names, copy one to another, factory reset, delete; **backups** to a file (and automatically before the first
  change in each session).
- **Firmware updates** for the controller (on the cable or through the receiver) and for the 2.4 GHz receiver,
  from 8BitDo's own update server, or from a `.dat` file.
- A command line (`open8bitdo`) for all of it.

![Lighting page](docs/screenshots/lighting.png)

Works on the **USB cable** or through the **2.4 GHz receiver**, in X-input or D-input mode (each mode keeps its own
settings, like on Windows).

**Left out from the official app** (bloat): its usage statistics, error reports with your IP address, PC fingerprint,
"activity" pop-ups and self-updater. The only network traffic is the firmware list and firmware file, and only when
you open the Firmware page or update.

> Not affiliated with 8BitDo. Built by reading the official app's code (see `docs/PROTOCOL.md`); tested on one
> Ultimate 2 Wireless (Wuchang edition) and its receiver on CachyOS / KDE Plasma 6.

## Install

**Arch / CachyOS, system-wide** (recommended; `makepkg -si` installs the dependencies, builds the latest version from
GitHub and installs the app, the command, the device access rule and the app-menu entry):

```bash
sudo pacman -S --needed git base-devel
git clone https://github.com/AbdulWasayWk/Open8BitDoUltimate.git
cd Open8BitDoUltimate/packaging && makepkg -si
```

**For your user only, from a checkout** (puts `open8bitdo` and `open8bitdo-gui` in `~/.local/bin` and adds the
app-menu entry, running the code in the checkout):

```bash
sudo pacman -S --needed git python-hidapi pyside6
git clone https://github.com/AbdulWasayWk/Open8BitDoUltimate.git
cd Open8BitDoUltimate && tools/install-user.sh
```

**Device access**: if Steam is installed (its `steam-devices` udev rules), you're set. Otherwise add the rule once:

```bash
sudo install -Dm644 packaging/70-open8bitdo.rules /etc/udev/rules.d/70-open8bitdo.rules
sudo udevadm control --reload && sudo udevadm trigger
```

Then replug the controller or receiver.

## Use

Open **Open8BitDo** from the app menu (or run `open8bitdo-gui`). Plug the controller in with its cable, or plug in the
receiver and turn the controller on. Pick the profile to edit at the top, change things, and press **Save to
controller** (Ctrl+S). The lighting mode switches right away; everything else waits for Save.

Command line examples (profiles are 1–3):

```bash
open8bitdo info                         # what's connected, firmware, active profile
open8bitdo show                         # every setting of every profile (--macros for the steps)
open8bitdo map 1 pl a                   # left back paddle = A in profile 1
open8bitdo map 1 star auto_turbo
open8bitdo sticks 1 --left-deadzone 8 --right-range 120
open8bitdo triggers 1 --lt-start 10 --rt-end 90
open8bitdo option 1 swap_triggers on
open8bitdo vibration 1 3 3              # 0..5 per motor
open8bitdo gyro 2 right --key rt --toggle --sensitivity 7
open8bitdo lighting custom --leds ff2000  # one colour for all 24 LEDs, or 24 comma-separated
open8bitdo lighting hotwheel --color 8000ff --speed 10
open8bitdo macro set 1 1 pl "b 60; - 40; b 60" --name "double dodge"
open8bitdo delete 2 --yes              # remove profile 2 from the controller
open8bitdo backup my-setup.json && open8bitdo restore my-setup.json
open8bitdo firmware check               # installed vs latest (controller); add "receiver" for the receiver
open8bitdo firmware update receiver --yes
```

## Firmware updates

The Firmware page (or `open8bitdo firmware update [controller|receiver]`) downloads the latest version from 8BitDo's
server, checks it (product ID, size and the image's own CRC) and installs it exactly the way the official app does.
The controller and receiver write the new firmware to a spare area and only switch to it at the very end, so an
interrupted update leaves the old firmware running: run it again. Keep the controller charged and near the receiver.

## Safety

- Before the first change in a session, what was on the controller is saved to `~/.local/state/open8bitdo/backups/`.
- Only the bytes you changed are written, followed by the controller's own save command, like the official app.
- Settings the app doesn't know about are kept exactly as they were.
- Firmware files are verified before anything is sent.

## Uninstall

Package: `sudo pacman -Rns open8bitdo-git`. User install: `tools/install-user.sh --remove`. Your settings stay on the
controller either way.

## License

GPL-3.0-or-later. The reverse-engineering notes are in `docs/PROTOCOL.md`; the tools used are in `tools/re/`. The
official app and firmware files are 8BitDo's and aren't included.
