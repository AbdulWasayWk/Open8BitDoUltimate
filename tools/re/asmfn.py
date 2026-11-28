"""Print one function from the objdump listing of 8BitDoAdvance.dll, annotated.
usage: asmfn.py <dll> <adv.asm> <export-name|0xaddr> [...]"""
import sys, re, bisect, pefile, pickle, os

dll, asm = sys.argv[1], sys.argv[2]
cache = asm + '.pkl'
if os.path.exists(cache):
    addrs, lines, idx, exports, iat, rdata_lo, rdata_hi, data = pickle.load(open(cache, 'rb'))
else:
    pe = pefile.PE(dll); base = pe.OPTIONAL_HEADER.ImageBase
    exports = {base + e.address: (e.name or b'').decode() for e in pe.DIRECTORY_ENTRY_EXPORT.symbols}
    iat = {}
    for imp in pe.DIRECTORY_ENTRY_IMPORT:
        for f in imp.imports:
            iat[f.address] = imp.dll.decode() + '!' + (f.name.decode() if f.name else str(f.ordinal))
    data = bytes(pe.__data__)
    rd = [s for s in pe.sections if s.Name.startswith(b'.rdata') or s.Name.startswith(b'.data')]
    rdata_lo = min(base + s.VirtualAddress for s in rd); rdata_hi = max(base + s.VirtualAddress + s.Misc_VirtualSize for s in rd)
    secmap = [(base + s.VirtualAddress, base + s.VirtualAddress + s.SizeOfRawData, s.PointerToRawData) for s in rd]
    data = (data, secmap)
    addrs = []; lines = []
    for ln in open(asm):
        m = re.match(r'([0-9a-f]{8}):\t(.*)', ln)
        if m: addrs.append(int(m.group(1), 16)); lines.append(m.group(2).rstrip())
    idx = {a: i for i, a in enumerate(addrs)}
    pickle.dump((addrs, lines, idx, exports, iat, rdata_lo, rdata_hi, data), open(cache, 'wb'))
blob, secmap = data
names = {v.lstrip('_').split('@')[0]: k for k, v in exports.items()}

def readstr(va):
    for lo, hi, raw in secmap:
        if lo <= va < hi:
            o = raw + va - lo; e = blob.find(b'\0', o, o + 300)
            s = blob[o:e]
            if len(s) >= 3 and all(32 <= c < 127 or c in (9, 10, 13) for c in s): return repr(s.decode())
            # utf-16?
            e2 = o
            while e2 < o + 400 and blob[e2:e2+2] != b'\0\0': e2 += 2
            w = blob[o:e2]
            try:
                t = w.decode('utf-16le')
                if len(t) >= 2 and all(32 <= ord(c) < 0xffff for c in t): return 'L' + repr(t)
            except Exception: pass
    return None

def thunk(a):
    seen = 0
    while a in idx and seen < 5:
        l = lines[idx[a]]
        m = re.match(r'jmp\s+0x([0-9a-f]+)$', l)
        if not m: break
        a = int(m.group(1), 16); seen += 1
    return a
rev = {}
for k, v in exports.items(): rev[thunk(k)] = v

def label(a):
    t = thunk(a)
    return rev.get(t) or rev.get(a) or f'sub_{t:x}'

def dump(a):
    a = thunk(a); i = idx[a]
    print(f'==== {label(a)} @ {a:x}')
    n = 0; maxj = 0
    while i < len(lines):
        l = lines[i]; ad = addrs[i]
        note = ''
        m = re.search(r'call\s+0x([0-9a-f]+)', l)
        if m: note = label(int(m.group(1), 16))
        m = re.search(r'ds:0x([0-9a-f]+)', l)
        if m and int(m.group(1), 16) in iat: note = iat[int(m.group(1), 16)]
        for m in re.finditer(r'0x(10[0-9a-f]{6})', l):
            v = int(m.group(1), 16)
            if rdata_lo <= v < rdata_hi and not note:
                s = readstr(v)
                if s: note = s
        if not (re.search(r'rep stos|0xcccccccc|^nop', l) or note == 'sub_10a29e10' or note == 'sub_10a2a020' or 'cmp    ebp,esp' in l or 'cmp    esi,esp' in l or l == 'mov    esi,esp'):
            print(f'{ad:x}: {l}' + (f'    ; {note}' if note else ''))
        mj = re.match(r'j\w+\s+0x([0-9a-f]+)$', l)
        if mj and not l.startswith('jmp    0x103') :
            maxj = max(maxj, int(mj.group(1), 16))
        if l.startswith('ret') and ad >= maxj:
            break
        i += 1; n += 1
        if n > 6000: break

for x in sys.argv[3:]:
    if x.startswith('0x'): dump(int(x, 16))
    else: dump(names[x])
