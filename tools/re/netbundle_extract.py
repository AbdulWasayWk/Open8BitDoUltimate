"""Extract files from a .NET single-file app bundle (apphost)."""
import sys, struct, zlib, os, mmap

SIG = bytes.fromhex("8b1202b96a612038727b930214d7a03213f5b9e6efae3318ee3b2dce24b36aae")

def read_str(b, p):
    n = 0; shift = 0
    while True:
        c = b[p]; p += 1
        n |= (c & 0x7f) << shift; shift += 7
        if not c & 0x80: break
    return b[p:p+n].decode('utf-8'), p + n

def main(exe, out):
    with open(exe, 'rb') as f:
        b = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
    i = b.find(SIG)
    assert i > 0, "no bundle signature"
    hdr = struct.unpack_from('<q', b, i - 8)[0]
    p = hdr
    major, minor, count = struct.unpack_from('<IIi', b, p); p += 12
    bid, p = read_str(b, p)
    print(f"bundle v{major}.{minor}, {count} files, id={bid}")
    if major >= 2:
        p += 8*4 + 8
    for _ in range(count):
        off, size = struct.unpack_from('<qq', b, p); p += 16
        csize = 0
        if major >= 6:
            csize = struct.unpack_from('<q', b, p)[0]; p += 8
        typ = b[p]; p += 1
        name, p = read_str(b, p)
        data = b[off:off + (csize or size)]
        if csize:
            data = zlib.decompress(data, -15)
        dst = os.path.join(out, name.replace('\\', '/'))
        os.makedirs(os.path.dirname(dst) or out, exist_ok=True)
        with open(dst, 'wb') as g: g.write(data)
        print(f"{typ} {size:>10} {'C' if csize else ' '} {name}")

main(sys.argv[1], sys.argv[2])
