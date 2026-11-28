import sys, pefile
pe = pefile.PE(sys.argv[1], fast_load=True); base = pe.OPTIONAL_HEADER.ImageBase
va = int(sys.argv[2], 16); n = int(sys.argv[3])
off = pe.get_offset_from_rva(va - base)
d = pe.__data__[off:off+n]
for i in range(0, n, 16): print(f'{va+i:x}: ' + d[i:i+16].hex(' '))
