# Reverse-engineering tools

How the official *8BitDo Ultimate Software V2* (1.38, Windows) was read. None of them run vendor code.

| Script | What it does |
|---|---|
| `netbundle_extract.py EXE OUTDIR` | unpacks the .NET single-file bundle (`8BitDo Ultimate Software V2.exe` → managed DLLs) |
| `ildasm.py DLL OUT [class-regex]` | ECMA-335 metadata reader + IL disassembler (structs, P/Invokes, marshalling sizes) |
| `ilcs.py DLL OUT [class-regex]` | the same, rendered as rough C# (expression stack rebuilt, gotos kept) |
| `fieldrva.py DLL NAME…` | dumps static array initialisers (the app's fixed command packets) |
| `asmfn.py DLL ASM NAME\|0xADDR…` | prints one function from `objdump -d -M intel 8BitDoAdvance.dll`, following ILT thunks and annotating exports, imports and strings |
| `compact.py` | filter for `asmfn.py`: drops the debug-build boilerplate and log calls |
| `peek.py DLL VA N` | hex dump at a virtual address |

Typical session (vendor files in `vendor-app/`, outputs in a scratch dir):

```bash
python3 -I tools/re/netbundle_extract.py "vendor-app/.../8BitDo Ultimate Software V2.exe" /tmp/bundle
python3 -I tools/re/ilcs.py "/tmp/bundle/8BitDo Ultimate Software V2.dll" /tmp/main.cs
objdump -d -M intel --no-show-raw-insn -j .text vendor-app/.../8BitDoAdvance.dll > /tmp/adv.asm
python3 -I tools/re/asmfn.py vendor-app/.../8BitDoAdvance.dll /tmp/adv.asm readUltimate2 | python3 -I tools/re/compact.py
```
