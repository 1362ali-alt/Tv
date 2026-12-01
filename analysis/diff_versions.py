#!/usr/bin/env python3
"""Class-level and resource-level diff between two extracted APK versions.

Both inputs must be extraction trees produced by extract_apk_full.py.
Writes into <outdir>:
  classes_v1.txt / classes_v2.txt      sorted fully-qualified class names
  classes_added.txt / classes_removed.txt
  classes_changed.txt                  in both, decompiled text differs
  app_classes_changed.txt              same, restricted to --prefix
  app_diff.patch                       unified diff of the changed app classes
  res_xml_added/removed/changed.txt    decoded Android XML diffs
  strings_added/removed/changed.json   resources.arsc string diffs
  summary.json                         counts + sha256 of both APKs

The first line of every generated .java file names the source dex, which is
not part of the code, so it is stripped before hashing.

usage: python3 analysis/diff_versions.py <tree_v1> <tree_v2> <outdir>
       [--prefix com.dexin.wanchuan]
"""
import difflib
import hashlib
import json
import os
import sys

if len(sys.argv) < 4:
    print(__doc__)
    sys.exit(2)
V1, V2, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
PREFIX = ""
if "--prefix" in sys.argv:
    PREFIX = sys.argv[sys.argv.index("--prefix") + 1]
os.makedirs(OUT, exist_ok=True)


def provenance(tree):
    p = os.path.join(tree, "_PROVENANCE.txt")
    if not os.path.exists(p):
        return {}
    d = {}
    for line in open(p, encoding="utf-8"):
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[0] in ("apk_path", "apk_sha256", "apk_bytes"):
            d[parts[0]] = parts[1].strip()
    return d


def java_map(tree):
    """class name -> sha256 of its decompiled body (header line stripped)"""
    root = os.path.join(tree, "java_all")
    m = {}
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if not fn.endswith(".java"):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root)[:-5]
            with open(full, "rb") as f:
                data = f.read()
            nl = data.find(b"\n")
            body = data[nl + 1:] if data.startswith(b"// ") and nl > 0 else data
            m[rel] = hashlib.sha256(body).hexdigest()
    return m


def xml_map(tree):
    root = os.path.join(tree, "res_xml")
    m = {}
    if not os.path.isdir(root):
        return m
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            full = os.path.join(dirpath, fn)
            m[os.path.relpath(full, root)] = hashlib.sha256(
                open(full, "rb").read()).hexdigest()
    return m


def strings_map(tree):
    p = os.path.join(tree, "arsc", "strings_by_locale.json")
    if not os.path.exists(p):
        return {}
    return json.load(open(p, encoding="utf-8"))


def write_list(name, items):
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        f.write("\n".join(sorted(items)) + ("\n" if items else ""))


j1, j2 = java_map(V1), java_map(V2)
x1, x2 = xml_map(V1), xml_map(V2)
s1, s2 = strings_map(V1), strings_map(V2)

added = set(j2) - set(j1)
removed = set(j1) - set(j2)
changed = set(c for c in set(j1) & set(j2) if j1[c] != j2[c])
app_changed = set(c for c in changed if not PREFIX or c.startswith(PREFIX))

write_list("classes_v1.txt", j1)
write_list("classes_v2.txt", j2)
write_list("classes_added.txt", added)
write_list("classes_removed.txt", removed)
write_list("classes_changed.txt", changed)
write_list("app_classes_changed.txt", app_changed)
write_list("res_xml_added.txt", set(x2) - set(x1))
write_list("res_xml_removed.txt", set(x1) - set(x2))
write_list("res_xml_changed.txt",
           set(f for f in set(x1) & set(x2) if x1[f] != x2[f]))

str_added, str_removed, str_changed = {}, {}, {}
for n in sorted(set(s2) - set(s1)):
    str_added[n] = s2[n]
for n in sorted(set(s1) - set(s2)):
    str_removed[n] = s1[n]
for n in sorted(set(s1) & set(s2)):
    if s1[n] != s2[n]:
        str_changed[n] = {"v1": s1[n], "v2": s2[n]}
json.dump(str_added, open(os.path.join(OUT, "strings_added.json"), "w",
                          encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump(str_removed, open(os.path.join(OUT, "strings_removed.json"), "w",
                            encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump(str_changed, open(os.path.join(OUT, "strings_changed.json"), "w",
                            encoding="utf-8"), ensure_ascii=False, indent=1)


def read_body(tree, cls):
    p = os.path.join(tree, "java_all", cls + ".java")
    with open(p, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()
    return lines[1:] if lines and lines[0].startswith("// ") else lines


patch_lines = 0
with open(os.path.join(OUT, "app_diff.patch"), "w", encoding="utf-8") as f:
    for cls in sorted(app_changed):
        a, b = read_body(V1, cls), read_body(V2, cls)
        d = list(difflib.unified_diff(a, b, fromfile="v1/" + cls + ".java",
                                      tofile="v2/" + cls + ".java"))
        f.writelines(d)
        patch_lines += len(d)

summary = {
    "v1": provenance(V1), "v2": provenance(V2),
    "prefix": PREFIX,
    "classes_v1": len(j1), "classes_v2": len(j2),
    "classes_added": len(added), "classes_removed": len(removed),
    "classes_changed": len(changed), "app_classes_changed": len(app_changed),
    "res_xml_v1": len(x1), "res_xml_v2": len(x2),
    "res_xml_added": len(set(x2) - set(x1)),
    "res_xml_removed": len(set(x1) - set(x2)),
    "res_xml_changed": len(set(f for f in set(x1) & set(x2) if x1[f] != x2[f])),
    "strings_v1": len(s1), "strings_v2": len(s2),
    "strings_added": len(str_added), "strings_removed": len(str_removed),
    "strings_changed": len(str_changed),
    "app_diff_patch_lines": patch_lines,
}
json.dump(summary, open(os.path.join(OUT, "summary.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)
