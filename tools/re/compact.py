"""Filter asmfn.py output: drop debug-runtime/log boilerplate, keep format strings."""
import sys, re
L = sys.stdin.read().split('\n')
out = []
i = 0
noise = re.compile(r'sub_10a29fb0|sub_10a2a550|ds:0x10c4d380|xor    e[ac]x,ebp$|DWORD PTR \[ebp-0x4\],eax$|mov    ecx,0x10c740[7f][07]|^\w+: (push|pop)    e(bx|si|di)$|lea    edx,ds:0x10')
while i < len(L):
    l = L[i]
    if 'sub_103f5690' in l:
        # remove log tail: lea ecx before, push eax/call 66b0/add esp after; and file/name pushes before
        while out and re.search(r"lea    ecx,\[ebp-0x|0x10b62080|ds:0x10c4c17|add    e[a-d]x,0x[0-9a-f]+$|push   e[a-d]x$|mov    e[a-d]x,DWORD PTR ds:0x10c4c17", out[-1]):
            out.pop()
        j = i + 1
        while j < len(L) and re.search(r'push   eax$|sub_103f66b0|add    esp,0x', L[j]): j += 1
        out.append('      LOG')
        i = j; continue
    if not noise.search(l): out.append(l)
    i += 1
print('\n'.join(out))
