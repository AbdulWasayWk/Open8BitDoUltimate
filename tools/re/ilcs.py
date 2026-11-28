"""IL -> readable pseudo-C# (expression-stack reconstruction, gotos instead of structured flow)."""
import sys, struct, re
sys.path.insert(0, __import__('os').path.dirname(__file__))
from ildasm import Meta, OP1, OP2, cu

def short(n):
    # shorten 'A.B.C::M' -> 'C.M'; keep generics roughly
    n = re.sub(r'\b(?:[A-Za-z_][\w`]*\.)+([A-Za-z_<][\w`<>]*)', r'\1', n)
    return n.replace('::', '.')

class Dec:
    def __init__(self, path):
        self.m = m = Meta(path); m.build()
        self.sigcache = {}
    def callinfo(self, tok):
        m = self.m; tbl = tok >> 24; idx = tok & 0xFFFFFF
        if tbl == 0x2B:
            tl, ix = m.t[0x2B][idx-1][0]; tbl = tl; idx = ix
        if tbl == 0x06: b = m.blob(m.t[0x06][idx-1][4]); name = m.methoddef_name(idx)
        elif tbl == 0x0A: b = m.blob(m.t[0x0A][idx-1][2]); name = m.memberref_name(idx)
        else: return (False, 0, False, m.token(tok))
        hasthis = bool(b[0] & 0x20)
        p = 1
        if b[0] & 0x10: _, p = cu(b, p)
        n, p = cu(b, p)
        isvoid = b[p] == 0x01
        return hasthis, n, isvoid, name

    def method(self, mi):
        m = self.m; mr = m.t[0x06][mi-1]
        if not mr[0]: return []
        d = m.data; o = m.pe.get_offset_from_rva(mr[0]); h = d[o]
        eh = []
        if h & 3 == 2: size = h >> 2; code = o + 1; nloc = 0
        else:
            fl, ms, size, lv = struct.unpack_from('<HHII', d, o); code = o + (fl >> 12) * 4
            if fl & 8:
                p = (code + size + 3) & ~3
                while True:
                    kind = d[p]
                    if kind & 0x40:
                        n = (struct.unpack_from('<I', d, p)[0] >> 8); cnt = (n - 4) // 24; q = p + 4
                        for _ in range(cnt):
                            f, to, tl, ho, hl, ct = struct.unpack_from('<IIIIII', d, q); q += 24
                            eh.append((f, to, tl, ho, hl, ct))
                        p += n
                    else:
                        n = d[p+1]; cnt = (n - 4) // 12; q = p + 4
                        for _ in range(cnt):
                            f, to, tl, ho, hl, ct = struct.unpack_from('<HHBHBI', d, q); q += 12
                            eh.append((f, to, tl, ho, hl, ct))
                        p += n
                    if not kind & 0x80: break
        static = bool(mr[2] & 0x10)
        T = m.t
        pstart = mr[5]; pend = T[0x06][mi][5] if mi < len(T[0x06]) else len(T[0x08]) + 1
        pnames = {}
        for pp in range(pstart, pend):
            if T[0x08][pp-1][1] > 0: pnames[T[0x08][pp-1][1]] = T[0x08][pp-1][2]
        def arg(i):
            if not static:
                if i == 0: return 'this'
                i -= 1
            return pnames.get(i + 1, f'arg{i}')
        # first pass: instructions + targets
        ins = []; p = code; end = code + size; targets = set()
        while p < end:
            off = p - code; b = d[p]; p += 1
            if b == 0xFE: name, a = OP2.get(d[p], (f'fe{d[p]:02x}', None)); p += 1
            else: name, a = OP1.get(b, (f'op{b:02x}', None))
            v = None
            if a == 'u1': v = d[p]; p += 1
            elif a == 'i1': v = struct.unpack_from('<b', d, p)[0]; p += 1
            elif a == 'u2': v = struct.unpack_from('<H', d, p)[0]; p += 2
            elif a == 'i4': v = struct.unpack_from('<i', d, p)[0]; p += 4
            elif a == 'i8': v = struct.unpack_from('<q', d, p)[0]; p += 8
            elif a == 'r4': v = struct.unpack_from('<f', d, p)[0]; p += 4
            elif a == 'r8': v = struct.unpack_from('<d', d, p)[0]; p += 8
            elif a == 'tok': v = struct.unpack_from('<I', d, p)[0]; p += 4
            elif a == 'br1': v = p + 1 - code + struct.unpack_from('<b', d, p)[0]; p += 1; targets.add(v)
            elif a == 'br4': v = p + 4 - code + struct.unpack_from('<i', d, p)[0]; p += 4; targets.add(v)
            elif a == 'sw':
                n = struct.unpack_from('<I', d, p)[0]; p += 4
                tg = struct.unpack_from(f'<{n}i', d, p); p += 4 * n
                v = [p - code + t for t in tg]; targets.update(v)
            ins.append((off, name, v))
        handlers = {}
        for f, to, tl, ho, hl, ct in eh:
            targets.add(ho); targets.add(to)
            kind = {0: 'catch', 1: 'filter', 2: 'finally', 4: 'fault'}.get(f, '?')
            handlers.setdefault(to, []).append(f'try {{ // until IL_{to+tl:04x}')
            handlers.setdefault(ho, []).append(f'}} {kind}' + (f' ({short(m.token(ct))} ex)' if f == 0 else '') + f' {{ // until IL_{ho+hl:04x}')
        catch_starts = {ho for f, to, tl, ho, hl, ct in eh if f in (0, 1)}
        out = []; st = []; tmp = [0]
        def emit(s): out.append('    ' + s)
        def pop():
            return st.pop() if st else '<?>'
        def spill():
            # values left on the stack at a label (ternaries): name them
            for k in range(len(st)):
                if not st[k].startswith('$s'):
                    emit(f'$s{k} = {st[k]};'); st[k] = f'$s{k}'
        binop = {'add':'+','sub':'-','mul':'*','div':'/','div.un':'/','rem':'%','rem.un':'%','and':'&','or':'|','xor':'^',
                 'shl':'<<','shr':'>>','shr.un':'>>>','ceq':'==','cgt':'>','cgt.un':'>','clt':'<','clt.un':'<',
                 'add.ovf':'+','add.ovf.un':'+','mul.ovf':'*','mul.ovf.un':'*','sub.ovf':'-','sub.ovf.un':'-'}
        cmpbr = {'beq':'==','bge':'>=','bgt':'>','ble':'<=','blt':'<','bne.un':'!=','bge.un':'>=','bgt.un':'>','ble.un':'<=','blt.un':'<'}
        for off, name, v in ins:
            if off in handlers:
                spill()
                for hs in handlers[off]: out.append('  ' + hs)
            if off in targets:
                spill()
                out.append(f'  IL_{off:04x}:')
            if off in catch_starts: st.append('ex')
            n = name
            if n.startswith('ldarg.') and n[6:].isdigit(): st.append(arg(int(n[6:])))
            elif n in ('ldarg.s', 'ldarg'): st.append(arg(v))
            elif n in ('ldarga.s', 'ldarga'): st.append('&' + arg(v))
            elif n in ('starg.s', 'starg'): emit(f'{arg(v)} = {pop()};')
            elif n.startswith('ldloc.') and n[6:].isdigit(): st.append(f'V{n[6:]}')
            elif n in ('ldloc.s', 'ldloc'): st.append(f'V{v}')
            elif n in ('ldloca.s', 'ldloca'): st.append(f'&V{v}')
            elif n.startswith('stloc.') and n[6:].isdigit(): emit(f'V{n[6:]} = {pop()};')
            elif n in ('stloc.s', 'stloc'): emit(f'V{v} = {pop()};')
            elif n == 'ldnull': st.append('null')
            elif n == 'ldc.i4.m1': st.append('-1')
            elif n.startswith('ldc.i4.') and n[7:].isdigit(): st.append(n[7:])
            elif n in ('ldc.i4.s', 'ldc.i4', 'ldc.i8'):
                st.append(str(v) if -256 < v < 256 else f'0x{v & 0xffffffffffffffff:x}' if v >= 0 else str(v))
            elif n in ('ldc.r4', 'ldc.r8'): st.append(repr(v))
            elif n == 'ldstr': st.append(m.token(v))
            elif n == 'dup':
                x = pop()
                if re.fullmatch(r'[\w$.&]+', x): st += [x, x]
                else:
                    t = f'$t{tmp[0]}'; tmp[0] += 1; emit(f'{t} = {x};'); st += [t, t]
            elif n == 'pop': emit(f'{pop()};')
            elif n in binop: b2 = pop(); a2 = pop(); st.append(f'({a2} {binop[n]} {b2})')
            elif n == 'neg': st.append(f'-{pop()}')
            elif n == 'not': st.append(f'~{pop()}')
            elif n.startswith('conv.'):
                t = n.split('.')[-1] if not n.endswith('.un') else n.split('.')[-2]
                st.append(f'({t}){pop()}')
            elif n in ('call', 'callvirt', 'newobj', 'jmp'):
                hasthis, np_, isvoid, mname = self.callinfo(v)
                args = [pop() for _ in range(np_)][::-1]
                sm = short(mname)
                if n == 'newobj':
                    st.append(f'new {sm.rsplit(".", 1)[0]}({", ".join(args)})'); continue
                obj = pop() if hasthis else None
                meth = sm.rsplit('.', 1)[-1]; owner = sm.rsplit('.', 1)[0] if '.' in sm else ''
                base = obj if obj is not None else owner
                if meth.startswith('get_') and not args: expr = f'{base}.{meth[4:]}'
                elif meth.startswith('set_') and len(args) == 1 and isvoid:
                    emit(f'{base}.{meth[4:]} = {args[0]};'); continue
                elif meth == 'get_Item' and len(args) == 1: expr = f'{base}[{args[0]}]'
                elif meth == 'set_Item' and len(args) == 2: emit(f'{base}[{args[0]}] = {args[1]};'); continue
                elif meth.startswith('add_') and len(args) == 1: emit(f'{base}.{meth[4:]} += {args[0]};'); continue
                else: expr = f'{base}.{meth}({", ".join(args)})'
                if isvoid: emit(expr + ';')
                else: st.append(expr)
            elif n == 'calli': emit(f'calli(...);')
            elif n == 'ret':
                emit(f'return {pop()};' if st else 'return;')
            elif n in ('br', 'br.s', 'leave', 'leave.s'):
                spill(); emit(f'goto IL_{v:04x};'); st.clear()
            elif n in ('brtrue', 'brtrue.s', 'brfalse', 'brfalse.s'):
                c = pop(); spill()
                emit(f'if ({"!" if "false" in n else ""}{c}) goto IL_{v:04x};')
            elif n.rstrip('.s') in cmpbr or n[:-2] in cmpbr:
                key = n[:-2] if n.endswith('.s') else n
                b2 = pop(); a2 = pop(); spill()
                emit(f'if ({a2} {cmpbr[key]} {b2}) goto IL_{v:04x};')
            elif n == 'switch':
                c = pop(); spill(); emit(f'switch ({c}) {{ ' + ', '.join(f'{i}: goto IL_{t:04x}' for i, t in enumerate(v)) + ' }')
            elif n in ('ldfld', 'ldflda'):
                o2 = pop(); f = short(m.token(v)).rsplit('.', 1)[-1]
                st.append(('&' if n == 'ldflda' else '') + f'{o2}.{f}')
            elif n == 'stfld':
                val = pop(); o2 = pop(); f = short(m.token(v)).rsplit('.', 1)[-1]; emit(f'{o2}.{f} = {val};')
            elif n in ('ldsfld', 'ldsflda'): st.append(('&' if n == 'ldsflda' else '') + short(m.token(v)))
            elif n == 'stsfld': emit(f'{short(m.token(v))} = {pop()};')
            elif n == 'newarr': c = pop(); st.append(f'new {short(m.token(v))}[{c}]')
            elif n == 'ldlen': st.append(f'{pop()}.Length')
            elif n.startswith('ldelem'):
                i = pop(); a2 = pop(); st.append(('&' if n == 'ldelema' else '') + f'{a2}[{i}]')
            elif n.startswith('stelem'):
                val = pop(); i = pop(); a2 = pop(); emit(f'{a2}[{i}] = {val};')
            elif n in ('box',): pass
            elif n in ('unbox.any', 'castclass', 'unbox'): st.append(f'({short(m.token(v))}){pop()}')
            elif n == 'isinst': st.append(f'({pop()} as {short(m.token(v))})')
            elif n == 'ldtoken': st.append(f'token({short(m.token(v))})')
            elif n in ('ldftn',): st.append(f'&{short(m.token(v))}')
            elif n in ('ldvirtftn',): pop(); st.append(f'&{short(m.token(v))}')
            elif n == 'initobj': emit(f'*{pop()} = default({short(m.token(v))});')
            elif n in ('ldobj',) or n.startswith('ldind'): st.append(f'*{pop()}')
            elif n in ('stobj',) or n.startswith('stind'): val = pop(); a2 = pop(); emit(f'*{a2} = {val};')
            elif n == 'throw': emit(f'throw {pop()};'); st.clear()
            elif n == 'rethrow': emit('throw;')
            elif n in ('endfinally', 'endfilter'): emit(n + ';'); st.clear()
            elif n in ('nop', 'volatile.', 'readonly.', 'tail.', 'constrained.', 'unaligned.', 'no.'): pass
            elif n == 'sizeof': st.append(f'sizeof({short(m.token(v))})')
            elif n == 'localloc': st.append(f'stackalloc({pop()})')
            elif n == 'cpblk': pop(); pop(); pop(); emit('cpblk;')
            elif n == 'initblk': pop(); pop(); pop(); emit('initblk;')
            else: emit(f'/* {n} {v} */')
        return out

def run(path, outpath, filt=None):
    dec = Dec(path); m = dec.m; T = m.t
    fm = {r[0][1]: m.blob(r[1]) for r in T[0x0D] if r[0][0] == 0x04}
    consts = {r[2]: (r[0], m.blob(r[3])) for r in T[0x0B]}
    layout = {r[2]: (r[0], r[1]) for r in T[0x0F]}
    td = T[0x02]
    with open(outpath, 'w') as f:
        for i, r in enumerate(td, 1):
            tname = m.typedef_name[i]
            if filt and not re.search(filt, tname): continue
            ext = m.tdor(*r[3]) if r[3][1] else ''
            f.write(f"\nclass {tname} : {short(ext)} {('/* pack=%d size=%d */' % layout[i]) if i in layout else ''} {{\n")
            fstart = r[4]; fend = td[i][4] if i < len(td) else len(T[0x04]) + 1
            for fi in range(fstart, fend):
                fr = T[0x04][fi-1]; extra = ''
                if fi in fm: extra += f' /*marshal {fm[fi].hex()}*/'
                if (0x04, fi) in consts:
                    ty, val = consts[(0x04, fi)]
                    if ty == 0x0e: extra += ' = ' + repr(val.decode('utf-16le', 'replace'))
                    elif ty in (2,3,4,5,6,7,8,9,10,11): extra += f' = {int.from_bytes(val, "little", signed=ty in (4,6,8,10))}'
                    else: extra += f' = {val.hex()}'
                f.write(f"  {'static ' if fr[0] & 0x10 else ''}{short(m.field_type(m.blob(fr[2])))} {fr[1]}{extra};\n")
            mstart = r[5]; mend = td[i][5] if i < len(td) else len(T[0x06]) + 1
            for mi in range(mstart, mend):
                mr = T[0x06][mi-1]
                try: ret, params = m.method_sig(m.blob(mr[4]))
                except Exception: ret, params = '?', []
                pi = m.pinvoke.get((0x06, mi))
                pstart = mr[5]; pend = T[0x06][mi][5] if mi < len(T[0x06]) else len(T[0x08]) + 1
                pn = {}
                for pp in range(pstart, pend):
                    if T[0x08][pp-1][1] > 0: pn[T[0x08][pp-1][1]] = T[0x08][pp-1][2]
                ps = ', '.join(f"{short(t)} {pn.get(k+1, f'arg{k}')}" for k, t in enumerate(params))
                f.write(f"\n  {'static ' if mr[2] & 0x10 else ''}{short(ret)} {mr[3]}({ps})" + (f"  // [DllImport {pi[1]}!{pi[0]}]" if pi else '') + (' {\n' if mr[0] else ';\n'))
                if mr[0]:
                    try: f.write('\n'.join(dec.method(mi)) + '\n  }\n')
                    except Exception as e: f.write(f'    !! {type(e).__name__}: {e}\n  }}\n')
            f.write('}\n')

if __name__ == '__main__':
    run(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
