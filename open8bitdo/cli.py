"""open8bitdo: command line for the 8BitDo Ultimate 2 Wireless controller."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import buttons, config as cfgmod, firmware, macros, protocol as p, session
from .device import DeviceError

SIDES = {"left": 0, "right": 1}


def color(text: str) -> int:
    t = text.strip().lstrip("#")
    if len(t) != 6:
        raise argparse.ArgumentTypeError(f"colour {text!r}: use RRGGBB")
    return int(t, 16)


def show_slot(cfg: cfgmod.Config, s: int, snap: session.Snapshot | None = None):
    if not cfg.slot_used(s):
        print(f"Profile {s + 1}: not created yet (it's made with the default values the first time you change "
              f"something in it)")
        return
    print(f"Profile {s + 1}{' (active)' if cfg.current_slot == s else ''}: {cfg.name(s) or '(no name)'}")
    defaults = buttons.default_mapping(cfg.gamepad_mode)
    table = cfg.mapping(s)
    changed = [f"{b.key}→{buttons.target_of(table[b.index], b.key)}" for b in buttons.BUTTONS
               if table[b.index] != defaults[b.index]]
    print("  buttons:   " + (", ".join(changed) if changed else "factory layout"))
    for side, name in ((0, "left"), (1, "right")):
        dz, rng = cfg.stick_range(s, side)
        print(f"  {name} stick: dead zone {dz}/128, range {rng}/128")
    for side, name in ((0, "LT"), (1, "RT")):
        a, b = cfg.trigger_range(s, side)
        print(f"  {name}: {a * 100 // 255}%–{b * 100 // 255}%")
    feats = [k for k in cfgmod.FEATURES if cfg.feature(s, k)]
    print("  options:   " + (", ".join(feats) if feats else "none"))
    lv = cfg.rumble_levels(s)
    print(f"  vibration: left {lv[0]}/5, right {lv[1]}/5; trigger vibration range L {cfg.trigger_rumble_range(s, 0)}"
          f" R {cfg.trigger_rumble_range(s, 1)}")
    g = cfg.gyro(s)
    if g["enabled"] and g["stick"]:
        key = buttons.macro_key_of(g["key"]) or hex(g["key"])
        print(f"  gyro:      → {'right' if g['stick'] == 1 else 'left'} stick, "
              f"{'hold' if g['activation'] == 1 else 'press'} {key}, sensitivity {g['sensitivity']}, "
              f"dead-zone compensation {g['dead_compensation']}")
    else:
        print("  gyro:      off")
    dc, dbg = cfg.dynamic(s)
    hc, hbg, hs = cfg.hotwheel(s)
    print(f"  lighting:  dynamic #{dc:06x}/#{dbg:06x}, hotwheel #{hc:06x}/#{hbg:06x} speed {hs}, "
          f"custom {' '.join(f'{c:06x}' for c in cfg.leds(s)[:4])}…")
    for i in range(cfgmod.MACROS_PER_SLOT):
        h = cfg.macro(s, i)
        if h.trigger and h.max_steps:
            steps = (snap.macros.get((s, i)) if snap else None)
            extra = f": {macros.to_text(steps).replace(chr(10), '; ')}" if steps else ""
            print(f"  macro {i + 1}:   on {h.trigger}, {h.max_steps} steps, repeat {h.cycles}"
                  f"{', ' + h.name if h.name else ''}{extra}")


def cmd_info(args):
    with session.connect() as dev:
        st = dev.status
        print(st.describe())
        if st.can_configure:
            snap = session.read(dev)
            cfg = snap.config
            if cfg.current_slot >= 3:
                active = "none (built-in layout)"
            elif not cfg.slot_used(cfg.current_slot):
                active = f"profile {cfg.current_slot + 1}, which is empty (press the Profile button to change)"
            else:
                active = f"profile {cfg.current_slot + 1}"
            print(f"active: {active}; lighting: "
                  f"{cfgmod.THEMES.get(snap.theme, 'off' if snap.theme == 6 else snap.theme)}")
            dev.end()


def cmd_show(args):
    with session.connect() as dev:
        snap = session.read(dev, with_macros=args.macros)
        dev.end()
        slots = [session.slot_arg(args.profile)] if args.profile else range(3)
        print(dev.status.describe())
        for s in slots:
            show_slot(snap.config, s, snap)


def modify(args, fn, slot: int | None = None):
    """Read, change a copy (creating the profile first if it's new), write the difference."""
    with session.connect() as dev:
        snap = session.read(dev)
        cfg = snap.config.copy()
        if slot is not None and session.ensure_slot(cfg, slot, dev.status.edition):
            print(f"creating profile {slot + 1} with the default values")
        fn(cfg)
        if not cfg.changed_ranges(snap.config):
            print("nothing to change")
        else:
            session.apply(dev, snap, cfg)
            print("saved to the controller")
        dev.end()


def cmd_map(args):
    s = session.slot_arg(args.profile)

    def fn(cfg):
        if args.reset:
            cfg.reset_mapping(s)
            return
        if not args.button or not args.target:
            raise SystemExit("usage: open8bitdo map PROFILE BUTTON TARGET  (or --reset)")
        cfg.set_button(s, args.button, args.target)
    modify(args, fn, s)


def cmd_sticks(args):
    s = session.slot_arg(args.profile)

    def fn(cfg):
        for side, name in SIDES.items():
            dz, rng = cfg.stick_range(s, side)
            dz = getattr(args, f"{name}_deadzone") if getattr(args, f"{name}_deadzone") is not None else dz
            rng = getattr(args, f"{name}_range") if getattr(args, f"{name}_range") is not None else rng
            cfg.set_stick_range(s, side, dz, rng)
    modify(args, fn, s)


def cmd_triggers(args):
    s = session.slot_arg(args.profile)

    def pct(v):
        return round(v * 255 / 100)

    def fn(cfg):
        for side, name in ((0, "lt"), (1, "rt")):
            a, b = cfg.trigger_range(s, side)
            if getattr(args, f"{name}_start") is not None:
                a = pct(getattr(args, f"{name}_start"))
            if getattr(args, f"{name}_end") is not None:
                b = pct(getattr(args, f"{name}_end"))
            cfg.set_trigger_range(s, side, a, b)
    modify(args, fn, s)


def cmd_option(args):
    s = session.slot_arg(args.profile)
    if args.name not in cfgmod.FEATURES:
        raise SystemExit("options: " + ", ".join(cfgmod.FEATURES))
    modify(args, lambda cfg: cfg.set_feature(s, args.name, args.state == "on"), s)


def cmd_vibration(args):
    s = session.slot_arg(args.profile)

    def fn(cfg):
        cfg.set_rumble_levels(s, args.left, args.right)
        if args.trigger_range:
            a, b = (int(x) for x in args.trigger_range.split("-"))
            cfg.set_trigger_rumble_range(s, 0, a, b)
            cfg.set_trigger_rumble_range(s, 1, a, b)
    modify(args, fn, s)


def cmd_gyro(args):
    s = session.slot_arg(args.profile)
    stick = {"off": 0, "right": 1, "left": 2}[args.stick]
    key = buttons.MACRO_BITS[args.key] if args.key else buttons.MACRO_BITS["rt" if stick == 1 else "lt"]
    modify(args, lambda cfg: cfg.set_gyro(s, stick, key, 2 if args.toggle else 1, args.sensitivity, args.dead), s)


def cmd_lighting(args):
    modes = {"dynamic": 2, "hotwheel": 3, "custom": 4, "off": None}
    with session.connect() as dev:
        snap = session.read(dev)
        cfg = snap.config.copy()
        s = session.slot_arg(args.profile) if args.profile else (cfg.current_slot if cfg.current_slot < 3 else 0)
        if (args.color is not None or args.bg is not None or args.speed is not None or args.leds) \
                and session.ensure_slot(cfg, s, dev.status.edition):
            print(f"creating profile {s + 1} with the default values")
        if args.mode == "dynamic" and (args.color is not None or args.bg is not None):
            c, bg = cfg.dynamic(s)
            cfg.set_dynamic(s, args.color if args.color is not None else c, args.bg if args.bg is not None else bg)
        if args.mode == "hotwheel" and (args.color is not None or args.bg is not None or args.speed is not None):
            c, bg, sp = cfg.hotwheel(s)
            cfg.set_hotwheel(s, args.color if args.color is not None else c,
                             args.bg if args.bg is not None else bg, args.speed if args.speed is not None else sp)
        if args.mode == "custom" and args.leds:
            cols = [color(x) for x in args.leds.split(",")]
            if len(cols) == 1:
                cols *= cfgmod.LED_COUNT
            if len(cols) != cfgmod.LED_COUNT:
                raise SystemExit("give 1 or 24 colours (12 around the left stick, then 12 around the right)")
            cfg.set_leds(s, cols)
        if cfg.changed_ranges(snap.config):
            session.apply(dev, snap, cfg)
        value = modes[args.mode]
        if value is None:
            value = cfgmod.edition_off_theme(dev.status.edition)
        dev.set_theme(value)
        print(f"lighting: {args.mode}")
        dev.end()


def cmd_name(args):
    s = session.slot_arg(args.profile)
    modify(args, lambda cfg: cfg.set_name(s, args.text), s)


def cmd_copy(args):
    a, b = session.slot_arg(args.src), session.slot_arg(args.dst)

    def fn(cfg):
        if not cfg.slot_used(a):
            raise SystemExit(f"profile {a + 1} hasn't been created yet; nothing to copy")
        cfg.copy_slot(a, b)
    modify(args, fn)


def cmd_reset(args):
    s = session.slot_arg(args.profile)
    if not args.yes:
        raise SystemExit(f"this resets every setting of profile {s + 1} to factory values; add --yes")
    modify(args, lambda cfg: cfg.reset_slot(s), s)


def cmd_delete(args):
    s = session.slot_arg(args.profile)
    if not args.yes:
        raise SystemExit(f"this deletes profile {s + 1} from the controller (settings and macros); add --yes")

    def fn(cfg):
        if not cfg.slot_used(s):
            raise SystemExit(f"profile {s + 1} doesn't exist")
        cfg.clear_slot(s)
    modify(args, fn)


def cmd_macro(args):
    with session.connect() as dev:
        snap = session.read(dev, with_macros=True)
        if args.action == "list":
            for s in range(3):
                for i in range(cfgmod.MACROS_PER_SLOT):
                    h = snap.config.macro(s, i)
                    if h.trigger and h.max_steps:
                        print(f"profile {s + 1} macro {i + 1}: on {h.trigger}, repeat {h.cycles}"
                              f"{', ' + h.name if h.name else ''}")
                        print("   " + macros.to_text(snap.macros.get((s, i), [])).replace("\n", "\n   "))
        else:
            s = session.slot_arg(args.profile)
            i = int(args.index) - 1
            if not 0 <= i < 4:
                raise SystemExit("macro index is 1..4")
            if args.action == "clear":
                session.set_macro(dev, snap, s, i, 0, [])
                print("macro cleared")
            else:
                if args.trigger not in buttons.MACRO_TRIGGERS:
                    raise SystemExit("trigger buttons: " + ", ".join(buttons.MACRO_TRIGGERS))
                steps = macros.from_text(Path(args.steps[1:]).read_text() if args.steps.startswith("@")
                                         else args.steps)
                session.set_macro(dev, snap, s, i, buttons.MACRO_BITS[args.trigger], steps, args.name or "",
                                  args.repeat, 0)
                print(f"macro saved ({len(steps)} steps on {args.trigger})")
        dev.end()


def cmd_backup(args):
    with session.connect() as dev:
        snap = session.read(dev, with_macros=True)
        dev.end()
        path = session.save_backup(snap, Path(args.file) if args.file else None)
        print(f"saved {path}")


def cmd_restore(args):
    backup = session.load_backup(Path(args.file))
    with session.connect() as dev:
        snap = session.read(dev)
        session.restore(dev, snap, backup)
        dev.end()
        print("restored")


def _target_pid(name: str) -> int:
    return p.PID_RECEIVER if name == "receiver" else p.PID_CONTROLLER


def cmd_firmware(args):
    if args.action == "list":
        for pid in (p.PID_CONTROLLER, p.PID_RECEIVER):
            print(f"{firmware.TARGET_NAMES[pid]}:")
            for r in firmware.releases(pid, beta=args.beta):
                print(f"  {r.version}  {r.date}{'  (beta)' if r.beta else ''}  {r.notes.splitlines()[0] if r.notes else ''}")
        return
    with session.connect() as dev:
        st = dev.status
        pid = _target_pid(args.target)
        cur = dev.current_version(pid)
        print(st.describe())
        if args.file:
            fw = firmware.parse(Path(args.file).read_bytes())
        else:
            rels = firmware.releases(pid, beta=args.beta)
            if not rels:
                raise SystemExit("the server has no firmware for this device")
            rel = rels[0] if not args.version else next((r for r in rels if r.version == args.version), None)
            if rel is None:
                raise SystemExit(f"no version {args.version} (available: {', '.join(r.version for r in rels)})")
            print(f"latest {firmware.TARGET_NAMES[pid]} firmware: {rel.version} ({rel.date})")
            if rel.notes:
                print("  " + rel.notes.replace("\n", "\n  "))
            if args.action == "check":
                cv = "unknown" if cur is None else f"{cur // 100}.{cur % 100:02d}"
                print(f"installed: {cv}")
                return
            fw = firmware.download(rel)
        if fw.pid != pid:
            raise SystemExit(f"that file is {fw.target} firmware, not {firmware.TARGET_NAMES[pid]} firmware")
        up = dev.updater(pid)
        if args.action == "verify":
            res = up.compare(fw)
            print(f"{sum(res)}/{len(res)} blocks of the update area already match {fw.version_str}")
            return
        if not args.yes:
            raise SystemExit(f"ready to install {fw.target} firmware {fw.version_str}. Keep the controller "
                             f"charged/plugged in and don't unplug anything; then run again with --yes")

        def prog(pr):
            print(f"\r{pr.stage:7s} {pr.percent:3d}% {pr.message:30s}", end="", flush=True)
        up.update(fw, prog)
        print(f"\ndone: {fw.target} firmware {fw.version_str} installed; the device restarts")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="open8bitdo", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="what's connected").set_defaults(fn=cmd_info)
    sp = sub.add_parser("show", help="print the settings")
    sp.add_argument("profile", nargs="?")
    sp.add_argument("--macros", action="store_true", help="also read the macros' steps")
    sp.set_defaults(fn=cmd_show)

    sp = sub.add_parser("map", help="remap a button: map PROFILE BUTTON TARGET")
    sp.add_argument("profile")
    sp.add_argument("button", nargs="?", choices=list(buttons.BY_KEY))
    sp.add_argument("target", nargs="?", help="one of: " + ", ".join(buttons.STAR_TARGETS))
    sp.add_argument("--reset", action="store_true", help="factory layout for this profile")
    sp.set_defaults(fn=cmd_map)

    sp = sub.add_parser("sticks", help="dead zones and ranges (0..128)")
    sp.add_argument("profile")
    for n in SIDES:
        sp.add_argument(f"--{n}-deadzone", type=int)
        sp.add_argument(f"--{n}-range", type=int)
    sp.set_defaults(fn=cmd_sticks)

    sp = sub.add_parser("triggers", help="trigger start/end points in percent")
    sp.add_argument("profile")
    for n in ("lt", "rt"):
        sp.add_argument(f"--{n}-start", type=int)
        sp.add_argument(f"--{n}-end", type=int)
    sp.set_defaults(fn=cmd_triggers)

    sp = sub.add_parser("option", help="stick/trigger options: option PROFILE NAME on|off")
    sp.add_argument("profile")
    sp.add_argument("name", help=", ".join(cfgmod.FEATURES))
    sp.add_argument("state", choices=["on", "off"])
    sp.set_defaults(fn=cmd_option)

    sp = sub.add_parser("vibration", help="motor strength 0..5: vibration PROFILE LEFT RIGHT")
    sp.add_argument("profile")
    sp.add_argument("left", type=int)
    sp.add_argument("right", type=int)
    sp.add_argument("--trigger-range", help="trigger vibration input range, e.g. 1-100")
    sp.set_defaults(fn=cmd_vibration)

    sp = sub.add_parser("gyro", help="motion controls: gyro PROFILE off|left|right")
    sp.add_argument("profile")
    sp.add_argument("stick", choices=["off", "left", "right"])
    sp.add_argument("--key", choices=buttons.GYRO_KEYS, help="button that switches the gyro on (default LT/RT)")
    sp.add_argument("--toggle", action="store_true", help="press to toggle (default: hold)")
    sp.add_argument("--sensitivity", type=int, default=5)
    sp.add_argument("--dead", type=int, default=40, help="dead-zone compensation 0..100")
    sp.set_defaults(fn=cmd_gyro)

    sp = sub.add_parser("lighting", help="stick ring lighting: lighting dynamic|hotwheel|custom|off")
    sp.add_argument("mode", choices=["dynamic", "hotwheel", "custom", "off"])
    sp.add_argument("--profile")
    sp.add_argument("--color", type=color)
    sp.add_argument("--bg", type=color, help="background colour")
    sp.add_argument("--speed", type=int, help="hotwheel speed")
    sp.add_argument("--leds", help="custom: one colour or 24 comma-separated RRGGBB")
    sp.set_defaults(fn=cmd_lighting)

    sp = sub.add_parser("name", help="profile name")
    sp.add_argument("profile")
    sp.add_argument("text")
    sp.set_defaults(fn=cmd_name)
    sp = sub.add_parser("copy", help="copy a profile: copy SRC DST")
    sp.add_argument("src")
    sp.add_argument("dst")
    sp.set_defaults(fn=cmd_copy)
    sp = sub.add_parser("reset", help="factory values for a profile")
    sp.add_argument("profile")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(fn=cmd_reset)

    sp = sub.add_parser("delete", help="delete a profile from the controller")
    sp.add_argument("profile")
    sp.add_argument("--yes", action="store_true")
    sp.set_defaults(fn=cmd_delete)

    sp = sub.add_parser("macro", help="macro list | macro set P N TRIGGER STEPS | macro clear P N")
    sp.add_argument("action", choices=["list", "set", "clear"])
    sp.add_argument("profile", nargs="?")
    sp.add_argument("index", nargs="?")
    sp.add_argument("trigger", nargs="?")
    sp.add_argument("steps", nargs="?", help="'a+lb 120; - 50; ls-up 200' or @file")
    sp.add_argument("--name")
    sp.add_argument("--repeat", type=int, default=1)
    sp.set_defaults(fn=cmd_macro)

    sp = sub.add_parser("backup", help="save everything to a file")
    sp.add_argument("file", nargs="?")
    sp.set_defaults(fn=cmd_backup)
    sp = sub.add_parser("restore", help="write a backup back")
    sp.add_argument("file")
    sp.set_defaults(fn=cmd_restore)

    sp = sub.add_parser("firmware", help="firmware list | check | verify | update")
    sp.add_argument("action", choices=["list", "check", "verify", "update"])
    sp.add_argument("target", nargs="?", default="controller", choices=["controller", "receiver"])
    sp.add_argument("--file", help="a .dat firmware file instead of downloading")
    sp.add_argument("--version", help="a specific version from the server")
    sp.add_argument("--beta", action="store_true", help="include beta releases")
    sp.add_argument("--yes", action="store_true", help="really install")
    sp.set_defaults(fn=cmd_firmware)
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except (DeviceError, firmware.FirmwareError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
