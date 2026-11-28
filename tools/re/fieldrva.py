"""Dump FieldRVA (static array initializer) data: fieldrva.py <dll> <name-substring>..."""
import sys, struct
sys.path.insert(0, __import__('os').path.dirname(__file__))
from ildasm import Meta
m = Meta(sys.argv[1]); m.build()
cls = {}  # field -> size via ClassLayout of its type
sizes = {r[2]: r[1] for r in m.t[0x0F]}
for rva, fi in m.t[0x1D]:
    name = m.t[0x04][fi-1][1]
    if not any(s in name for s in sys.argv[2:]): continue
    sig = m.blob(m.t[0x04][fi-1][2])
    # field type valuetype -> size from ClassLayout
    from ildasm import cu
    size = None
    if sig[1] == 0x11:
        v, _ = cu(sig, 2)
        if v & 3 == 0: size = sizes.get(v >> 2)
    elif sig[1] in (0x08, 0x09): size = 4
    elif sig[1] in (0x0a, 0x0b): size = 8
    off = m.pe.get_offset_from_rva(rva)
    d = m.data[off:off + (size or 64)]
    print(name, size, d.hex(' '))
