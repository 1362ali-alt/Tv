#!/usr/bin/env python3
"""FULL unmodified DAD decompile of every class in every classes*.dex.

Usage: python3 analysis/full_decompile.py <apk> <outdir> [prefix]

One .java per class, exactly as the DAD decompiler emits it (a one-line
provenance header is the only addition); per-class failures are logged to
_FAILS.tsv instead of aborting the run. No hand edits, ever - this is the
"without any modification" half of the APK source bundle.
"""
import os
import sys
import time
import zipfile

try:
    from androguard.core.analysis.analysis import Analysis
except ImportError:                      # androguard 4.x layout
    from androguard.core.analysis import Analysis
from androguard.core.dex import DEX
from androguard.decompiler.decompiler import DecompilerDAD

if len(sys.argv) < 3:
    print("usage: full_decompile.py <apk> <outdir> [prefix]")
    sys.exit(2)
apk, out = sys.argv[1], sys.argv[2]
prefix = sys.argv[3] if len(sys.argv) > 3 else ""
os.makedirs(out, exist_ok=True)
z = zipfile.ZipFile(apk)
names = sorted(n for n in z.namelist()
               if n.startswith("classes") and n.endswith(".dex"))
t0 = time.time()
ok = fail = 0
fails = []
for n in names:
    d = DEX(z.read(n))
    vmx = Analysis()
    vmx.add(d)
    vmx.create_xref()
    d.set_decompiler(DecompilerDAD(d, vmx))
    print("loaded", n, "%.1fs" % (time.time() - t0), flush=True)
    for c in d.get_classes():
        name = c.get_name()[1:-1].replace('/', '.')
        if prefix and not name.startswith(prefix):
            continue
        path = os.path.join(out, name + ".java")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            src = c.get_source()
            with open(path, "w", encoding="utf-8") as f:
                f.write("// class %s from %s (DAD decompiler, as-generated)\n"
                        % (name, n))
                f.write(src or "")
            ok += 1
        except Exception as e:
            fail += 1
            fails.append("%s\t%r" % (name, e))
        if (ok + fail) % 200 == 0:
            print("progress ok=%d fail=%d %.1fs"
                  % (ok, fail, time.time() - t0), flush=True)
with open(os.path.join(out, "_FAILS.tsv"), "w", encoding="utf-8") as f:
    f.write("\n".join(fails))
print("TOTAL ok=%d fail=%d %.1fs" % (ok, fail, time.time() - t0))
