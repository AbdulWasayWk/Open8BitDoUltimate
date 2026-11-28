"""Minimal .NET metadata reader + IL disassembler (ECMA-335), no dependencies but pefile."""
import sys, struct, pefile, re

def cu(b, p):  # compressed unsigned
    x = b[p]
    if x & 0x80 == 0: return x, p + 1
    if x & 0xC0 == 0x80: return ((x & 0x3F) << 8) | b[p+1], p + 2
    return ((x & 0x1F) << 24) | (b[p+1] << 16) | (b[p+2] << 8) | b[p+3], p + 4

TABLES = {
 0x00:('Module','2 s g g g'), 0x01:('TypeRef','c:RS s s'), 0x02:('TypeDef','4 s s c:TDOR t:04 t:06'),
 0x03:('FieldPtr','t:04'), 0x04:('Field','2 s b'), 0x05:('MethodPtr','t:06'),
 0x06:('MethodDef','4 2 2 s b t:08'), 0x07:('ParamPtr','t:08'), 0x08:('Param','2 2 s'),
 0x09:('InterfaceImpl','t:02 c:TDOR'), 0x0A:('MemberRef','c:MRP s b'), 0x0B:('Constant','1 1 c:HC b'),
 0x0C:('CustomAttribute','c:HCA c:CAT b'), 0x0D:('FieldMarshal','c:HFM b'), 0x0E:('DeclSecurity','2 c:HDS b'),
 0x0F:('ClassLayout','2 4 t:02'), 0x10:('FieldLayout','4 t:04'), 0x11:('StandAloneSig','b'),
 0x12:('EventMap','t:02 t:14'), 0x13:('EventPtr','t:14'), 0x14:('Event','2 s c:TDOR'),
 0x15:('PropertyMap','t:02 t:17'), 0x16:('PropertyPtr','t:17'), 0x17:('Property','2 s b'),
 0x18:('MethodSemantics','2 t:06 c:HS'), 0x19:('MethodImpl','t:02 c:MDOR c:MDOR'), 0x1A:('ModuleRef','s'),
 0x1B:('TypeSpec','b'), 0x1C:('ImplMap','2 c:MF s t:1A'), 0x1D:('FieldRVA','4 t:04'),
 0x1E:('EncLog','4 4'), 0x1F:('EncMap','4'), 0x20:('Assembly','4 2 2 2 2 4 b s s'),
 0x21:('AssemblyProcessor','4'), 0x22:('AssemblyOS','4 4 4'), 0x23:('AssemblyRef','2 2 2 2 4 b s s b'),
 0x24:('AssemblyRefProcessor','4 t:23'), 0x25:('AssemblyRefOS','4 4 4 t:23'), 0x26:('File','4 s b'),
 0x27:('ExportedType','4 4 s s c:IMPL'), 0x28:('ManifestResource','4 4 s c:IMPL'), 0x29:('NestedClass','t:02 t:02'),
 0x2A:('GenericParam','2 2 c:TOMD s'), 0x2B:('MethodSpec','c:MDOR b'), 0x2C:('GenericParamConstraint','t:2A c:TDOR'),
}
CODED = {
 'TDOR':(2,[0x02,0x01,0x1B]), 'HC':(2,[0x04,0x08,0x17]),
 'HCA':(5,[0x06,0x04,0x01,0x02,0x08,0x09,0x0A,0x00,0x0E,0x17,0x14,0x11,0x1A,0x1B,0x20,0x23,0x26,0x27,0x28,0x2A,0x2C,0x2B]),
 'HFM':(1,[0x04,0x08]), 'HDS':(2,[0x02,0x06,0x20]), 'MRP':(3,[0x02,0x01,0x1A,0x06,0x1B]), 'HS':(1,[0x14,0x17]),
 'MDOR':(1,[0x06,0x0A]), 'MF':(1,[0x04,0x06]), 'IMPL':(2,[0x26,0x23,0x27]), 'CAT':(3,[None,None,0x06,0x0A,None]),
 'RS':(2,[0x00,0x1A,0x23,0x01]), 'TOMD':(1,[0x02,0x06]),
}

class Meta:
    def __init__(self, path):
        self.pe = pe = pefile.PE(path, fast_load=True)
        self.data = data = bytes(pe.__data__)
        clr = pe.OPTIONAL_HEADER.DATA_DIRECTORY[14]
        off = pe.get_offset_from_rva(clr.VirtualAddress)
        cb, maj, mnr, md_rva, md_size, flags, entry, res_rva, res_size = struct.unpack_from('<IHHIIIIII', data, off)
        self.res_off = pe.get_offset_from_rva(res_rva) if res_rva else None
        mo = pe.get_offset_from_rva(md_rva)
        vlen = struct.unpack_from('<I', data, mo + 12)[0]
        p = mo + 16 + vlen
        _, nstreams = struct.unpack_from('<HH', data, p); p += 4
        self.streams = {}
        for _ in range(nstreams):
            so, ss = struct.unpack_from('<II', data, p); p += 8
            e = data.index(b'\0', p); name = data[p:e].decode(); p = (e + 4) & ~3
            self.streams[name] = (mo + so, ss)
        self.strings_off = self.streams['#Strings'][0]
        self.blob_off = self.streams['#Blob'][0]
        self.us_off = self.streams['#US'][0] if '#US' in self.streams else None
        self._tables()

    def _tables(self):
        d = self.data
        p = self.streams.get('#~', self.streams.get('#-'))[0]
        hs = d[p + 6]; valid = struct.unpack_from('<Q', d, p + 8)[0]; p += 24
        self.rows = {}
        for t in range(64):
            if valid >> t & 1:
                self.rows[t] = struct.unpack_from('<I', d, p)[0]; p += 4
        if hs & 0x20: p += 4
        ssz = 4 if hs & 1 else 2; gsz = 4 if hs & 2 else 2; bsz = 4 if hs & 4 else 2
        def tsz(t): return 4 if self.rows.get(t, 0) >= 0x10000 else 2
        def csz(c):
            bits, tl = CODED[c]
            m = max(self.rows.get(t, 0) for t in tl if t is not None)
            return 2 if m < (1 << (16 - bits)) else 4
        self.t = {}
        for tid in range(0x2D):
            n = self.rows.get(tid, 0)
            name, schema = TABLES[tid]
            cols = []
            for c in schema.split():
                if c in '124': cols.append(('i', int(c)))
                elif c == 's': cols.append(('s', ssz))
                elif c == 'g': cols.append(('g', gsz))
                elif c == 'b': cols.append(('b', bsz))
                elif c.startswith('t:'): cols.append(('t', tsz(int(c[2:], 16)), int(c[2:], 16)))
                elif c.startswith('c:'): cols.append(('c', csz(c[2:]), c[2:]))
            rows = []
            for _ in range(n):
                r = []
                for col in cols:
                    sz = col[1]
                    v = int.from_bytes(d[p:p+sz], 'little'); p += sz
                    if col[0] == 's': v = self.string(v)
                    elif col[0] == 'c':
                        bits, tl = CODED[col[2]]
                        v = (tl[v & ((1 << bits) - 1)], v >> bits)
                    r.append(v)
                rows.append(r)
            self.t[tid] = rows

    def string(self, i):
        d = self.data; o = self.strings_off + i
        return d[o:d.index(b'\0', o)].decode('utf-8', 'replace')
    def blob(self, i):
        n, p = cu(self.data, self.blob_off + i)
        return self.data[p:p+n]
    def us(self, i):
        n, p = cu(self.data, self.us_off + i)
        return self.data[p:p+n-1 if n else p].decode('utf-16le', 'replace')

    # ---- naming ----
    def build(self):
        T = self.t
        self.nested = {r[0]: r[1] for r in T[0x29]}
        self.typedef_name = {}
        for i, r in enumerate(T[0x02], 1):
            self.typedef_name[i] = (r[2] + '.' if r[2] else '') + r[1]
        for i in range(1, len(T[0x02]) + 1):
            n = self.typedef_name[i]; j = i; parts = [n]
            while j in self.nested:
                j = self.nested[j]; parts.insert(0, self.typedef_name[j])
            self.typedef_name[i] = '/'.join(parts) if len(parts) > 1 else n
        # ownership: method -> type, field -> type
        self.method_owner = {}; self.field_owner = {}
        td = T[0x02]
        for i, r in enumerate(td, 1):
            mstart = r[5]; mend = td[i][5] if i < len(td) else len(T[0x06]) + 1
            for m in range(mstart, mend): self.method_owner[m] = i
            fstart = r[4]; fend = td[i][4] if i < len(td) else len(T[0x04]) + 1
            for f in range(fstart, fend): self.field_owner[f] = i
        self.pinvoke = {}
        for r in T[0x1C]:
            tbl, idx = r[1]
            self.pinvoke[(tbl, idx)] = (r[2], T[0x1A][r[3]-1][0])

    def typeref_name(self, i):
        r = self.t[0x01][i-1]
        ns = r[2]; n = r[1]
        scope = r[0]
        if scope[0] == 0x01:
            return self.typeref_name(scope[1]) + '/' + n
        return (ns + '.' if ns else '') + n
    def tdor(self, tbl, idx):
        if tbl == 0x02: return self.typedef_name[idx]
        if tbl == 0x01: return self.typeref_name(idx)
        if tbl == 0x1B: return self.sig_type(self.blob(self.t[0x1B][idx-1][0]), 0)[0]
        return '?'
    def sig_type(self, b, p):
        e = b[p]; p += 1
        simple = {1:'void',2:'bool',3:'char',4:'sbyte',5:'byte',6:'short',7:'ushort',8:'int',9:'uint',10:'long',
                  11:'ulong',12:'float',13:'double',14:'string',0x16:'typedref',0x18:'nint',0x19:'nuint',0x1c:'object'}
        if e in simple: return simple[e], p
        if e in (0x11, 0x12):
            v, p = cu(b, p); tl = [0x02, 0x01, 0x1B]
            return self.tdor(tl[v & 3], v >> 2), p
        if e == 0x0f: t, p = self.sig_type(b, p); return t + '*', p
        if e == 0x10: t, p = self.sig_type(b, p); return 'ref ' + t, p
        if e == 0x1d: t, p = self.sig_type(b, p); return t + '[]', p
        if e in (0x13, 0x1e): v, p = cu(b, p); return ('!' if e == 0x13 else '!!') + str(v), p
        if e == 0x15:
            t, p = self.sig_type(b, p); n, p = cu(b, p); args = []
            for _ in range(n): a, p = self.sig_type(b, p); args.append(a)
            return f"{t}<{','.join(args)}>", p
        if e == 0x14:
            t, p = self.sig_type(b, p); rank, p = cu(b, p); ns, p = cu(b, p)
            for _ in range(ns): _, p = cu(b, p)
            nl, p = cu(b, p)
            for _ in range(nl): _, p = cu(b, p)
            return t + '[' + ','*(rank-1) + ']', p
        if e in (0x1f, 0x20): _, p = cu(b, p); return self.sig_type(b, p)
        if e == 0x45: return self.sig_type(b, p)
        if e == 0x1b: return 'fnptr', len(b)
        return f'?{e:x}', p
    def method_sig(self, b):
        p = 0; cc = b[p]; p += 1
        if cc & 0x10: _, p = cu(b, p)
        n, p = cu(b, p)
        ret, p = self.sig_type(b, p); params = []
        for _ in range(n):
            if p < len(b) and b[p] == 0x41: p += 1
            t, p = self.sig_type(b, p); params.append(t)
        return ret, params
    def field_type(self, b):
        return self.sig_type(b, 1)[0]
    def methoddef_name(self, i, full=True):
        r = self.t[0x06][i-1]
        own = self.typedef_name.get(self.method_owner.get(i), '?')
        return f"{own}::{r[3]}" if full else r[3]
    def field_name(self, i):
        r = self.t[0x04][i-1]
        return f"{self.typedef_name.get(self.field_owner.get(i), '?')}::{r[1]}"
    def memberref_name(self, i):
        r = self.t[0x0A][i-1]
        tbl, idx = r[0]
        if tbl == 0x06: own = self.methoddef_name(idx)
        elif tbl == 0x1A: own = self.t[0x1A][idx-1][0]
        else: own = self.tdor(tbl, idx)
        return f"{own}::{r[1]}"
    def token(self, tok):
        tbl = tok >> 24; idx = tok & 0xFFFFFF
        try:
            if tbl == 0x06: return self.methoddef_name(idx)
            if tbl == 0x0A: return self.memberref_name(idx)
            if tbl == 0x04: return self.field_name(idx)
            if tbl in (0x01, 0x02, 0x1B): return self.tdor(tbl, idx)
            if tbl == 0x70: return repr(self.us(idx))
            if tbl == 0x2B:
                r = self.t[0x2B][idx-1]; tl, ix = r[0]
                return (self.methoddef_name(ix) if tl == 0x06 else self.memberref_name(ix)) + '<>'
            if tbl == 0x11: return 'sig'
        except Exception as e:
            return f'tok{tok:08x}!{e}'
        return f'tok{tok:08x}'

OP1 = {}
def _op(code, name, arg=None): OP1[code] = (name, arg)
for c, n in [(0,'nop'),(1,'break'),(2,'ldarg.0'),(3,'ldarg.1'),(4,'ldarg.2'),(5,'ldarg.3'),(6,'ldloc.0'),(7,'ldloc.1'),
             (8,'ldloc.2'),(9,'ldloc.3'),(10,'stloc.0'),(11,'stloc.1'),(12,'stloc.2'),(13,'stloc.3'),(0x14,'ldnull'),
             (0x15,'ldc.i4.m1'),(0x25,'dup'),(0x26,'pop'),(0x2A,'ret'),(0x7A,'throw'),(0x8E,'ldlen'),(0xDC,'endfinally'),
             (0x76,'conv.r.un'),(0xC3,'ckfinite')]: _op(c, n)
for i in range(9): _op(0x16 + i, f'ldc.i4.{i}')
for c, n in [(0x0E,'ldarg.s'),(0x0F,'ldarga.s'),(0x10,'starg.s'),(0x11,'ldloc.s'),(0x12,'ldloca.s'),(0x13,'stloc.s')]: _op(c, n, 'u1')
_op(0x1F,'ldc.i4.s','i1'); _op(0x20,'ldc.i4','i4'); _op(0x21,'ldc.i8','i8'); _op(0x22,'ldc.r4','r4'); _op(0x23,'ldc.r8','r8')
for c, n in [(0x27,'jmp'),(0x28,'call'),(0x29,'calli'),(0x6F,'callvirt'),(0x70,'cpobj'),(0x71,'ldobj'),(0x72,'ldstr'),
             (0x73,'newobj'),(0x74,'castclass'),(0x75,'isinst'),(0x79,'unbox'),(0x7B,'ldfld'),(0x7C,'ldflda'),(0x7D,'stfld'),
             (0x7E,'ldsfld'),(0x7F,'ldsflda'),(0x80,'stsfld'),(0x81,'stobj'),(0x8C,'box'),(0x8D,'newarr'),(0x8F,'ldelema'),
             (0xA3,'ldelem'),(0xA4,'stelem'),(0xA5,'unbox.any'),(0xC2,'refanyval'),(0xC6,'mkrefany'),(0xD0,'ldtoken')]: _op(c, n, 'tok')
br = ['br','brfalse','brtrue','beq','bge','bgt','ble','blt','bne.un','bge.un','bgt.un','ble.un','blt.un']
for i, n in enumerate(br): _op(0x2B + i, n + '.s', 'br1'); _op(0x38 + i, n, 'br4')
_op(0x45, 'switch', 'sw'); _op(0xDD, 'leave', 'br4'); _op(0xDE, 'leave.s', 'br1')
for i, n in enumerate('ldind.i1 ldind.u1 ldind.i2 ldind.u2 ldind.i4 ldind.u4 ldind.i8 ldind.i ldind.r4 ldind.r8 ldind.ref stind.ref stind.i1 stind.i2 stind.i4 stind.i8 stind.r4 stind.r8 add sub mul div div.un rem rem.un and or xor shl shr shr.un neg not conv.i1 conv.i2 conv.i4 conv.i8 conv.r4 conv.r8 conv.u4 conv.u8'.split()): _op(0x46 + i, n)
for i, n in enumerate('conv.ovf.i1.un conv.ovf.i2.un conv.ovf.i4.un conv.ovf.i8.un conv.ovf.u1.un conv.ovf.u2.un conv.ovf.u4.un conv.ovf.u8.un conv.ovf.i.un conv.ovf.u.un'.split()): _op(0x82 + i, n)
for i, n in enumerate('ldelem.i1 ldelem.u1 ldelem.i2 ldelem.u2 ldelem.i4 ldelem.u4 ldelem.i8 ldelem.i ldelem.r4 ldelem.r8 ldelem.ref stelem.i stelem.i1 stelem.i2 stelem.i4 stelem.i8 stelem.r4 stelem.r8 stelem.ref'.split()): _op(0x90 + i, n)
for i, n in enumerate('conv.ovf.i1 conv.ovf.u1 conv.ovf.i2 conv.ovf.u2 conv.ovf.i4 conv.ovf.u4 conv.ovf.i8 conv.ovf.u8'.split()): _op(0xB3 + i, n)
for i, n in enumerate('conv.u2 conv.u1 conv.i conv.ovf.i conv.ovf.u add.ovf add.ovf.un mul.ovf mul.ovf.un sub.ovf sub.ovf.un'.split()): _op(0xD1 + i, n)
_op(0xDF, 'stind.i'); _op(0xE0, 'conv.u')
OP2 = {0:('arglist',None),1:('ceq',None),2:('cgt',None),3:('cgt.un',None),4:('clt',None),5:('clt.un',None),6:('ldftn','tok'),
       7:('ldvirtftn','tok'),9:('ldarg','u2'),10:('ldarga','u2'),11:('starg','u2'),12:('ldloc','u2'),13:('ldloca','u2'),14:('stloc','u2'),
       15:('localloc',None),17:('endfilter',None),18:('unaligned.','u1'),19:('volatile.',None),20:('tail.',None),21:('initobj','tok'),
       22:('constrained.','tok'),23:('cpblk',None),24:('initblk',None),25:('no.','u1'),26:('rethrow',None),28:('sizeof','tok'),
       29:('refanytype',None),30:('readonly.',None)}

def disasm(m, rva):
    d = m.data; o = m.pe.get_offset_from_rva(rva)
    h = d[o]
    if h & 3 == 2: size = h >> 2; code = o + 1
    else:
        fl, ms, size, lv = struct.unpack_from('<HHII', d, o); code = o + (fl >> 12) * 4
    out = []; p = code; end = code + size
    while p < end:
        off = p - code
        b = d[p]; p += 1
        if b == 0xFE: name, arg = OP2.get(d[p], (f'fe{d[p]:02x}', None)); p += 1
        else: name, arg = OP1.get(b, (f'op{b:02x}', None))
        s = ''
        if arg == 'u1': s = str(d[p]); p += 1
        elif arg == 'i1': s = str(struct.unpack_from('<b', d, p)[0]); p += 1
        elif arg == 'u2': s = str(struct.unpack_from('<H', d, p)[0]); p += 2
        elif arg == 'i4':
            v = struct.unpack_from('<i', d, p)[0]; p += 4; s = f'{v} (0x{v & 0xffffffff:x})'
        elif arg == 'i8': s = str(struct.unpack_from('<q', d, p)[0]); p += 8
        elif arg == 'r4': s = str(struct.unpack_from('<f', d, p)[0]); p += 4
        elif arg == 'r8': s = str(struct.unpack_from('<d', d, p)[0]); p += 8
        elif arg == 'tok':
            t = struct.unpack_from('<I', d, p)[0]; p += 4; s = m.token(t)
        elif arg == 'br1':
            v = struct.unpack_from('<b', d, p)[0]; p += 1; s = f'IL_{p - code + v:04x}'
        elif arg == 'br4':
            v = struct.unpack_from('<i', d, p)[0]; p += 4; s = f'IL_{p - code + v:04x}'
        elif arg == 'sw':
            n = struct.unpack_from('<I', d, p)[0]; p += 4
            tg = struct.unpack_from(f'<{n}i', d, p); p += 4 * n
            s = '(' + ', '.join(f'IL_{p - code + t:04x}' for t in tg) + ')'
        out.append(f'  IL_{off:04x}: {name} {s}'.rstrip())
    return out

def dump(path, out, filt=None):
    m = Meta(path); m.build(); T = m.t
    fm = {}
    for r in T[0x0D]:
        if r[0][0] == 0x04: fm[r[0][1]] = m.blob(r[1])
    consts = {}
    for r in T[0x0B]:
        consts[r[2]] = (r[0], m.blob(r[3]))
    layout = {r[2]: (r[0], r[1]) for r in T[0x0F]}
    with open(out, 'w') as f:
        td = T[0x02]
        for i, r in enumerate(td, 1):
            tname = m.typedef_name[i]
            if filt and not re.search(filt, tname): continue
            ext = m.tdor(*r[3]) if r[3][1] else ''
            f.write(f"\n.class {tname} flags=0x{r[0]:x} extends {ext} {('layout pack=%d size=%d' % layout[i]) if i in layout else ''}\n")
            fstart = r[4]; fend = td[i][4] if i < len(td) else len(T[0x04]) + 1
            for fi in range(fstart, fend):
                fr = T[0x04][fi-1]
                extra = ''
                if fi in fm: extra += ' marshal=' + fm[fi].hex()
                if (0x04, fi) in consts:
                    ty, v = consts[(0x04, fi)]; extra += f' = {v.hex()}(t{ty:x})'
                    if ty == 0x0e: extra += ' ' + repr(v.decode('utf-16le', 'replace'))
                    elif ty in (2,4,5,6,7,8,9): extra += f' [{int.from_bytes(v, "little", signed=ty in (4,6,8))}]'
                f.write(f"  .field {'static ' if fr[0] & 0x10 else ''}{m.field_type(m.blob(fr[2]))} {fr[1]}{extra}\n")
            mstart = r[5]; mend = td[i][5] if i < len(td) else len(T[0x06]) + 1
            for mi in range(mstart, mend):
                mr = T[0x06][mi-1]
                try: ret, params = m.method_sig(m.blob(mr[4]))
                except Exception: ret, params = '?', []
                pi = m.pinvoke.get((0x06, mi))
                pnames = []
                pstart = mr[5]; pend = T[0x06][mi][5] if mi < len(T[0x06]) else len(T[0x08]) + 1
                for pp in range(pstart, pend):
                    if T[0x08][pp-1][1] > 0: pnames.append(T[0x08][pp-1][2])
                ps = ', '.join(f"{t} {pnames[k] if k < len(pnames) else ''}".strip() for k, t in enumerate(params))
                f.write(f"\n  .method {'static ' if mr[2] & 0x10 else ''}{ret} {mr[3]}({ps})" + (f"  // pinvoke {pi[1]}!{pi[0]}" if pi else '') + '\n')
                if mr[0]:
                    try: f.write('\n'.join(disasm(m, mr[0])) + '\n')
                    except Exception as e: f.write(f'  !! {e}\n')
    return m

if __name__ == '__main__':
    dump(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
