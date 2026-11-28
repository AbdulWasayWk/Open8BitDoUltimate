"""Firmware: 8BitDo's update server, firmware file checks and the update procedure.

Update procedure (official JPUpdateThread → for PIDs 0x6012/0x6013, byte for byte):

    C1 info                                   the app's "initDevice"
    for each 4 KiB block:  C3 CRC == file?  → skip,  else  04 erase + 03 write (46-byte chunks)
    for each 4 KiB block:  C3 CRC == file?  → else fail (nothing is marked valid)
    C4 finish (size, version)                 marks the new image valid
    07 reset

The controller and receiver are Telink chips that update themselves in place: the new image goes to a spare flash
area and only becomes active after C4 + reset, so an interrupted update leaves the old firmware running.

Firmware files (".dat") are a 28-byte header followed by the Telink image:
    version u32 (×100) · flash base u32 · image size u32 · PID u32 · checksum u32 · 0 · 0
"""
from __future__ import annotations

import hashlib
import json
import struct
import time
import urllib.request
import zlib
from collections.abc import Callable
from dataclasses import dataclass

from . import protocol as p

SERVER = "https://support.8bitdo.com/restapi/link/v1/client"
FIRMWARE_TYPES = {p.PID_CONTROLLER: 94, p.PID_RECEIVER: 95}   # official getType(): Ultimate2 94, Ultimate2RR 95
TARGET_NAMES = {p.PID_CONTROLLER: "controller", p.PID_RECEIVER: "receiver"}
HEADER_LEN = 28
BLOCK = 0x1000
USER_AGENT = "open8bitdo"


class FirmwareError(Exception):
    pass


@dataclass
class FirmwareFile:
    version: int        # ×100
    base: int
    size: int
    pid: int
    checksum: int
    image: bytes

    @property
    def version_str(self) -> str:
        return f"{self.version // 100}.{self.version % 100:02d}"

    @property
    def target(self) -> str:
        return TARGET_NAMES.get(self.pid, f"PID {self.pid:#06x}")

    def block_crc(self, offset: int, length: int) -> int:
        return p.crc16(self.image[offset:offset + length])


def telink_crc_ok(image: bytes) -> bool:
    """Telink images store their code size at 0x18 and, in the last 4 bytes of the code, the CRC-32 of everything
    before it (without the final xor)."""
    if len(image) < 0x20 or image[8:12] != b"KNLT":
        return False
    n = struct.unpack_from("<I", image, 0x18)[0]
    if not 0x20 < n <= len(image):
        return False
    stored = struct.unpack_from("<I", image, n - 4)[0]
    return stored == (zlib.crc32(image[:n - 4]) ^ 0xFFFFFFFF)


def parse(data: bytes) -> FirmwareFile:
    """Check a firmware file and split it. Raises FirmwareError for anything that isn't a complete, intact
    Ultimate 2 controller or receiver image."""
    if len(data) < HEADER_LEN + 0x20:
        raise FirmwareError("file too short to be firmware")
    version, base, size, pid, checksum, z1, z2 = struct.unpack_from("<7I", data, 0)
    if pid not in FIRMWARE_TYPES:
        raise FirmwareError(f"not Ultimate 2 firmware (PID {pid:#06x})")
    if len(data) != HEADER_LEN + size:
        raise FirmwareError(f"size mismatch: header says {size} bytes, file has {len(data) - HEADER_LEN}")
    if size % 4 or size > 0x80000:
        raise FirmwareError(f"implausible image size {size}")
    image = bytes(data[HEADER_LEN:])
    if not telink_crc_ok(image):
        raise FirmwareError("image CRC check failed (corrupted or not a Telink image)")
    return FirmwareFile(version, base, size, pid, checksum, image)


# ---- update server ----

@dataclass
class Release:
    version: str
    date: str
    size: int
    url: str
    md5: str
    notes: str
    beta: bool
    name: str


def releases(pid: int, beta: bool = False, timeout: float = 20) -> list[Release]:
    """Firmware list from 8BitDo's server (the request the official app makes; nothing about you is sent)."""
    ftype = FIRMWARE_TYPES[pid]
    url = f"{SERVER}/firmware/select?firmware_type={ftype}&beta={1 if beta else 0}"
    req = urllib.request.Request(url, data=b"", method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        msg = json.loads(r.read().decode("utf-8"))
    if msg.get("code") != 200:
        raise FirmwareError(f"server error: {msg.get('message') or msg.get('code')}")
    out = []
    for e in msg.get("data") or []:
        if e.get("firmware_type") != ftype or not e.get("exists", True):
            continue
        out.append(Release(str(e.get("file_version", "")), str(e.get("created_at", "")), int(e.get("fileSize", 0)),
                           str(e.get("fileURL", "")), str(e.get("md5", "")).lower(),
                           str(e.get("readme_en") or e.get("readme") or "").strip(), bool(e.get("beta")),
                           str(e.get("fileName", ""))))
    out.sort(key=lambda r: version_key(r.version), reverse=True)
    return out


def version_key(v: str) -> tuple:
    try:
        return tuple(int(x) for x in v.split("."))
    except ValueError:
        return (0,)


def download(rel: Release, timeout: float = 60) -> FirmwareFile:
    if not rel.url.startswith("https://"):
        raise FirmwareError("refusing a non-HTTPS firmware link")
    req = urllib.request.Request(rel.url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(0x100000)
    if len(data) != rel.size:
        raise FirmwareError(f"download incomplete ({len(data)} of {rel.size} bytes)")
    # the server's "md5" is the MD5 of the file size as text (that's all the official app checks)
    if rel.md5 and hashlib.md5(str(len(data)).encode()).hexdigest() != rel.md5:
        raise FirmwareError("download doesn't match the server's checksum")
    fw = parse(data)
    if fw.version_str != rel.version and version_key(fw.version_str) != version_key(rel.version):
        raise FirmwareError(f"file is version {fw.version_str}, server said {rel.version}")
    return fw


# ---- the update procedure ----

class Link:
    """What the updater needs from a device: send a 64-byte report, receive one (or None on timeout)."""

    def send(self, report: bytes) -> None: ...

    def recv(self, timeout_ms: int) -> bytes | None: ...


@dataclass
class Progress:
    stage: str          # "check", "write", "verify", "finish", "done"
    percent: int
    message: str = ""


class Updater:
    def __init__(self, link: Link, wireless: bool = False, reply_timeout_ms: int = 3000):
        self.link = link
        self.wireless = wireless
        self.reply_timeout_ms = reply_timeout_ms

    def command(self, packet: bytes, cmd: int, attempts: int = 3) -> bytes | None:
        """Send one update command and wait for its reply (official: 3 tries, 100 ms apart, a reply with status 1
        is a definite failure). Returns the reply's data, or None."""
        for _ in range(attempts):
            self.link.send(packet)
            deadline = time.monotonic() + self.reply_timeout_ms / 1000
            while True:
                left = int((deadline - time.monotonic()) * 1000)
                if left <= 0:
                    break
                raw = self.link.recv(left)
                if raw is None:
                    break
                rep = p.parse(raw)
                if not p.is_update_reply(rep, cmd):
                    continue        # a stray report (button state etc.); keep waiting for ours
                if rep.a == 0:
                    return rep.data
                if rep.a == 1:
                    return None
            time.sleep(0.1)
        return None

    def info(self) -> bytes | None:
        return self.command(p.fw_info(self.wireless), p.FW_INFO)

    def device_crc(self, offset: int, length: int) -> int | None:
        data = self.command(p.fw_crc(offset, length, self.wireless), p.FW_CRC)
        if data is None or len(data) < 2:
            return None
        return data[0] | data[1] << 8

    def block_matches(self, fw: FirmwareFile, offset: int, length: int) -> bool:
        crc = self.device_crc(offset, length)
        return crc is not None and crc == fw.block_crc(offset, length)

    def write_block(self, fw: FirmwareFile, offset: int, length: int) -> bool:
        if self.command(p.fw_erase(offset, self.wireless), p.FW_ERASE) is None:
            return False
        pos = 0
        while pos < length:
            n = min(p.FW_CHUNK, length - pos)
            chunk = fw.image[offset + pos:offset + pos + n]
            if self.command(p.fw_write(offset + pos, chunk, self.wireless), p.FW_WRITE) is None:
                return False
            pos += n
        return True

    def blocks(self, fw: FirmwareFile):
        off = 0
        while off < fw.size:
            yield off, min(BLOCK, fw.size - off)
            off += BLOCK

    def compare(self, fw: FirmwareFile, progress: Callable[[Progress], None] | None = None) -> list[bool]:
        """Read-only: which blocks on the device already match the file (needs only CRC reads)."""
        out = []
        total = len(list(self.blocks(fw)))
        for i, (off, n) in enumerate(self.blocks(fw)):
            out.append(self.block_matches(fw, off, n))
            if progress:
                progress(Progress("check", (i + 1) * 100 // total))
        return out

    def update(self, fw: FirmwareFile, progress: Callable[[Progress], None] | None = None,
               cancelled: Callable[[], bool] | None = None) -> None:
        def report(stage, pct, msg=""):
            if progress:
                progress(Progress(stage, pct, msg))

        report("check", 0, "starting")
        if self.info() is None:
            raise FirmwareError("the device didn't answer the update start command")
        blocks = list(self.blocks(fw))
        written = 0
        for i, (off, n) in enumerate(blocks):
            if cancelled and cancelled():
                raise FirmwareError("cancelled (nothing was activated; the old firmware stays)")
            if not self.block_matches(fw, off, n):
                if not self.write_block(fw, off, n):
                    raise FirmwareError(f"writing block {off:#x} failed (the old firmware stays active)")
                written += 1
            report("write", (i + 1) * 100 // len(blocks), f"block {i + 1}/{len(blocks)}")
        for i, (off, n) in enumerate(blocks):
            if not self.block_matches(fw, off, n):
                raise FirmwareError(f"verification failed at block {off:#x} (the old firmware stays active)")
            report("verify", (i + 1) * 100 // len(blocks))
        report("finish", 100, "activating")
        if self.command(p.fw_finish(fw.size, fw.version, self.wireless), p.FW_FINISH) is None:
            raise FirmwareError("the device didn't accept the finished image")
        # the device may reboot before it answers the reset; the official app ignores this reply too
        self.command(p.fw_reset(self.wireless), p.FW_RESET, attempts=1)
        report("done", 100, f"{written} of {len(blocks)} blocks written")
