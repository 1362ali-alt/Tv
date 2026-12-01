#!/usr/bin/env python3
"""Pack an extracted APK tree into a distributable zip, with a size guard.

usage:
  python3 analysis/pack_apk_source.py <tree> <outzip> [options]
    --only   raw,res_xml,arsc,java_all   pack just these top-level subtrees
    --exclude java_all                    pack everything except these
    --top    FOLDERNAME                   top-level folder inside the zip
                                           (default: outzip basename)
    --add    SRC=DSTPATH                   extra file to add (repeatable)
    --max-mb 95                            refuse to write a bigger archive

Drive and GitHub both cap a single uploaded file at 100 MB, so an extraction
that is larger than that has to be split; --only/--exclude are how the caller
does it. Prints one JSON object with name, sha256, size and entry count.
"""
import hashlib
import json
import os
import sys
import zipfile

argv = sys.argv[1:]
pos = [a for a in argv if not a.startswith("--")]
if len(pos) < 2:
    print(__doc__)
    sys.exit(2)
tree, outzip = pos[0], pos[1]


def opt(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


only = opt("--only", "").split(",") if "--only" in argv else None
exclude = (opt("--exclude", "").split(",") if "--exclude" in argv else [])
top = opt("--top") or os.path.basename(outzip).replace(".zip", "")
max_mb = float(opt("--max-mb", "95"))
adds = []
i = 0
while i < len(argv):
    if argv[i] == "--add":
        src, dst = argv[i + 1].split("=", 1)
        adds.append((src, dst))
        i += 2
    else:
        i += 1

os.makedirs(os.path.dirname(os.path.abspath(outzip)) or ".", exist_ok=True)
n = 0
with zipfile.ZipFile(outzip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
    for src, dst in adds:
        if not os.path.exists(src):
            print("warning: --add source missing: %s" % src, file=sys.stderr)
            continue
        if os.path.isfile(src):
            z.write(src, os.path.join(top, dst))
            n += 1
        else:
            for dirpath, _dirs, files in os.walk(src):
                for fn in sorted(files):
                    p = os.path.join(dirpath, fn)
                    z.write(p, os.path.join(top, dst, os.path.relpath(p, src)))
                    n += 1
    entries = sorted(os.listdir(tree))
    for e in entries:
        if only is not None and e not in only:
            continue
        if e in exclude:
            continue
        full = os.path.join(tree, e)
        if os.path.isfile(full):
            z.write(full, os.path.join(top, e))
            n += 1
            continue
        for dirpath, _dirs, files in os.walk(full):
            for fn in sorted(files):
                p = os.path.join(dirpath, fn)
                z.write(p, os.path.join(top, os.path.relpath(p, tree)))
                n += 1
size = os.path.getsize(outzip)
h = hashlib.sha256(open(outzip, "rb").read()).hexdigest()
res = {"name": os.path.basename(outzip), "sha256": h, "size": size, "entries": n,
       "over_limit": size > max_mb * 1024 * 1024}
print(json.dumps(res), flush=True)
if res["over_limit"]:
    print("WARNING: %s is %.1f MB, above the %.0f MB single-file upload limit"
          % (res["name"], size / 1048576.0, max_mb), file=sys.stderr, flush=True)
    sys.exit(3)
