#!/usr/bin/env bash
# Reproduce the FULL unmodified APK source bundle from an APK file.
# usage: bash analysis/rebuild_apk_source.sh /path/to.apk [outzip]
# Needs: pip install androguard==4.1.4   (python3 on PATH)
set -e
[ -n "$1" ] || { echo "usage: rebuild_apk_source.sh <apk> [outzip]"; exit 2; }
APK="$(readlink -f "$1")"
[ -f "$APK" ] || { echo "no such apk: $APK"; exit 2; }
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUTABS="$(pwd)/${2:-PARDIK-APK-FULL-SOURCE-$(date +%Y%m%d-%H%M).zip}"
WORK="$(mktemp -d)"; STAGE="$WORK/PARDIK-APK-SOURCE"
mkdir -p "$STAGE/raw" "$STAGE/java_all" "$STAGE/res_xml"
# 1) raw APK contents, byte-for-byte, plus a provenance stamp
python3 - "$APK" "$STAGE/raw" <<'PY'
import sys, zipfile, hashlib
apk, dst = sys.argv[1], sys.argv[2]
b = open(apk, "rb").read()
zipfile.ZipFile(apk).extractall(dst)
open(dst + "/_PROVENANCE.txt", "w").write(
    "sha256 %s\nbytes %d\n" % (hashlib.sha256(b).hexdigest(), len(b)))
print("raw extract ok:", len(b), "bytes")
PY
# 2) every class of every dex, DAD-decompiled, as-generated
python3 "$ROOT/analysis/full_decompile.py" "$APK" "$STAGE/java_all"
# 3) every binary Android XML decoded to text
python3 "$ROOT/analysis/full_res_decode.py" "$APK" "$STAGE/res_xml"
# 4) the surviving field extracts + reports, for cross-reference
cp "$ROOT/analysis/REVERSE_ENGINEERING_REPORT.md" \
   "$ROOT/analysis/HANDOFF_REPORT.md" "$STAGE/" 2>/dev/null || true
cp -r "$ROOT/analysis/out" "$STAGE/analysis_out" 2>/dev/null || true
cp -r "$ROOT/analysis/res_decoded_v2" "$STAGE/res_decoded_v2" 2>/dev/null || true
cd "$WORK" && zip -qr "$OUTABS" PARDIK-APK-SOURCE
rm -rf "$WORK"
echo "wrote $OUTABS"; ls -la "$OUTABS"
