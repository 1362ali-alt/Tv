#!/usr/bin/env python3
"""Decode every binary Android XML of an APK to readable text, as-generated.

Usage: python3 analysis/full_res_decode.py <apk> <outdir>

Android ships AndroidManifest.xml and res/**/*.xml in a binary format; this
dumps each one's decoded XML tree verbatim. resources.arsc id/name maps are
NOT re-derived here - they already ship verbatim in res_decoded_v2/
(idmap.json, named.json) from the original field run.
"""
import os
import sys

from androguard.core.axml import AXMLPrinter

if len(sys.argv) < 3:
    print("usage: full_res_decode.py <apk> <outdir>")
    sys.exit(2)
apk, out = sys.argv[1], sys.argv[2]
import zipfile

z = zipfile.ZipFile(apk)
ok = fail = 0
for n in z.namelist():
    if not n.endswith(".xml"):
        continue
    try:
        p = AXMLPrinter(z.read(n))
        if not p.is_valid():
            fail += 1
            continue
        txt = p.get_xml()
        if isinstance(txt, bytes):
            txt = txt.decode("utf-8", "replace")
    except Exception:
        fail += 1
        continue
    dst = os.path.join(out, n.replace("/", os.sep))
    os.makedirs(os.path.dirname(dst) or out, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write(txt)
    ok += 1
print("xml decoded ok=%d fail=%d" % (ok, fail))
