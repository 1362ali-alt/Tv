#!/usr/bin/env python3
"""Complete, as-generated extraction of one PARDIK APK.

Everything written here is exactly what the tools emitted - no hand edits,
no clean-up, no renaming. Output under <outdir>:

  _PROVENANCE.txt   apk sha256, byte size, and the per-entry name/size/crc table
  raw/              every entry of the APK, byte for byte
  manifest.txt      package, versions, sdks, permissions, components, signer cert
  res_xml/          every binary Android XML (manifest + res/**) decoded to text
  arsc/             resources.arsc dump: public.xml, id_to_name.json, idmap.json,
                    strings_by_locale.json, summary.json, res_files.json
  java_all/         DAD decompilation of EVERY class in EVERY classes*.dex,
                    one file per class, named <fully.qualified.Class>.java
  _FAILS.tsv        anything a tool could not process (class / xml / resource)

Re-runs skip .java files that already exist, so an interrupted extraction can
be resumed with the same command.

usage: python3 analysis/extract_apk_full.py <apk> <outdir>
       [--prefix com.dexin.wanchuan]   only classes under these prefixes
       [--timeout 20]                  seconds allowed per class (DAD never
                                       terminates on some machine-generated
                                       parser classes; they are recorded in
                                       _FAILS.tsv instead of hanging the run)
       [--skip-raw] [--skip-java] [--force]
"""
import gc
import hashlib
import json
import os
import re
import signal
import sys
import time
import zipfile

from loguru import logger as _lg

_lg.remove()

from androguard.core.apk import APK  # noqa: E402
from androguard.core.axml import AXMLPrinter  # noqa: E402
from androguard.core.dex import DEX  # noqa: E402

try:
    from androguard.core.analysis.analysis import Analysis
except Exception:  # androguard moved this module across releases
    from androguard.core.analysis import Analysis  # type: ignore
from androguard.decompiler.decompiler import DecompilerDAD  # noqa: E402


def log(msg):
    print("[%7.1fs] %s" % (time.time() - T0, msg), flush=True)


T0 = time.time()
argv = sys.argv[1:]
flags = set(a for a in argv if a.startswith("--"))
args = []
skip_next = False
for a in argv:
    if skip_next:
        skip_next = False
        continue
    if a.startswith("--"):
        skip_next = a in ("--prefix", "--timeout")
        continue
    args.append(a)
if len(args) < 2:
    print(__doc__)
    sys.exit(2)
APK_PATH, OUT = args[0], args[1]
PREFIX = ""
if "--prefix" in flags:
    PREFIX = argv[argv.index("--prefix") + 1]
CLS_TIMEOUT = float(argv[argv.index("--timeout") + 1]) if "--timeout" in flags else 20.0
SKIP_RAW = "--skip-raw" in flags
SKIP_JAVA = "--skip-java" in flags
FORCE = "--force" in flags

fails = []


class _DecompileTimeout(Exception):
    pass


def _alarm(signum, frame):
    raise _DecompileTimeout()


signal.signal(signal.SIGALRM, _alarm)


def note_fail(kind, name, err):
    fails.append((kind, name, repr(err)))


def open_fails():
    with open(os.path.join(OUT, "_FAILS.tsv"), "w", encoding="utf-8") as f:
        f.write("kind\tname\terror\n")
        for k, n, e in fails:
            f.write("%s\t%s\t%s\n" % (k, n, e))


os.makedirs(OUT, exist_ok=True)
data = open(APK_PATH, "rb").read()
z = zipfile.ZipFile(APK_PATH)

# ---------------------------------------------------------------- provenance
with open(os.path.join(OUT, "_PROVENANCE.txt"), "w", encoding="utf-8") as f:
    f.write("apk_path %s\n" % APK_PATH)
    f.write("apk_sha256 %s\n" % hashlib.sha256(data).hexdigest())
    f.write("apk_bytes %d\n" % len(data))
    f.write("extracted_at %s\n" % time.strftime("%Y-%m-%dT%H:%M:%S"))
    f.write("tool androguard %s\n" % __import__("androguard").__version__)
    f.write("\nentries %d\n" % len(z.infolist()))
    f.write("name\tsize\tcrc32\tdate\n")
    for i in z.infolist():
        f.write("%s\t%d\t%08x\t%s\n" % (i.filename, i.file_size, i.CRC,
                                         "%04d-%02d-%02d %02d:%02d:%02d" % i.date_time))
log("provenance written (%d entries)" % len(z.infolist()))

# ------------------------------------------------------------------ raw dump
if not SKIP_RAW:
    raw = os.path.join(OUT, "raw")
    os.makedirs(raw, exist_ok=True)
    for i in z.infolist():
        dst = os.path.join(raw, i.filename.replace("/", os.sep))
        if os.path.exists(dst) and not FORCE:
            continue
        os.makedirs(os.path.dirname(dst) or raw, exist_ok=True)
        with open(dst, "wb") as f:
            f.write(z.read(i.filename))
    log("raw apk contents extracted to raw/")

# ------------------------------------------------------------------ manifest
try:
    apk = APK(APK_PATH)
    lines = []
    a = lines.append
    a("package            %s" % apk.get_package())
    a("versionName        %s" % apk.get_androidversion_name())
    a("versionCode        %s" % apk.get_androidversion_code())
    a("minSdkVersion      %s" % apk.get_min_sdk_version())
    a("targetSdkVersion   %s" % apk.get_target_sdk_version())
    a("maxSdkVersion      %s" % apk.get_max_sdk_version())
    a("mainActivity       %s" % apk.get_main_activity())
    a("")
    a("permissions (%d)" % len(apk.get_permissions()))
    for p in sorted(apk.get_permissions()):
        a("  %s" % p)
    for kind, getter in (("activities", apk.get_activities), ("services", apk.get_services),
                         ("receivers", apk.get_receivers), ("providers", apk.get_providers)):
        items = list(getter())
        a("")
        a("%s (%d)" % (kind, len(items)))
        for it in sorted(items):
            a("  %s" % it)
    a("")
    a("declared_permissions")
    for d in apk.get_declared_permissions_list() if hasattr(apk, "get_declared_permissions_list") else []:
        a("  %s" % d)
    a("")
    a("signatures")
    for sn in apk.get_signature_names() if hasattr(apk, "get_signature_names") else []:
        a("  file %s" % sn)
        try:
            cert = apk.get_certificate(sn)
            a("    subject   %s" % getattr(cert, "subject", None))
            a("    issuer    %s" % getattr(cert, "issuer", None))
            a("    serial    %s" % getattr(cert, "serial_number", None))
            a("    not_before %s" % getattr(cert, "not_valid_before", None))
            a("    not_after  %s" % getattr(cert, "not_valid_after", None))
            der = None
            enc = None
            try:
                from cryptography.hazmat.primitives.serialization import Encoding
                enc = Encoding.DER
            except Exception:
                pass
            for meth, need_enc in (("public_bytes", True), ("dump", False)):
                f = getattr(cert, meth, None)
                if not callable(f):
                    continue
                try:
                    der = f(enc) if (need_enc and enc is not None) else f()
                except Exception:
                    der = None
                if der:
                    a("    der_via    %s" % meth)
                    break
            if not der:
                raise ValueError("no DER encoding from %s" % type(cert).__name__)
            a("    der_bytes  %d" % len(der))
            a("    der_sha256 %s" % hashlib.sha256(der).hexdigest())
            a("    der_sha1   %s" % hashlib.sha1(der).hexdigest())
        except Exception as e:
            note_fail("cert", sn, e)
            a("    cert_error %r" % (e,))
        try:
            blob = z.read(sn)
            a("    sigfile_sha256 %s" % hashlib.sha256(blob).hexdigest())
        except Exception as e:
            note_fail("sigfile", sn, e)
    a("")
    a("files_in_apk (%d)" % len(z.namelist()))
    for n in sorted(z.namelist()):
        a("  %s" % n)
    with open(os.path.join(OUT, "manifest.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    log("manifest.txt written")
except Exception as e:
    note_fail("manifest", APK_PATH, e)
    log("manifest FAILED %r" % (e,))

# ------------------------------------------------------------ binary res XML
if True:
    n_ok = n_fail = 0
    for name in z.namelist():
        if not name.endswith(".xml"):
            continue
        dst = os.path.join(OUT, "res_xml", name.replace("/", os.sep))
        if os.path.exists(dst) and not FORCE:
            n_ok += 1
            continue
        try:
            p = AXMLPrinter(z.read(name))
            if not p.is_valid():
                raise ValueError("AXMLPrinter reports invalid")
            txt = p.get_xml()
            if isinstance(txt, bytes):
                txt = txt.decode("utf-8", "replace")
            os.makedirs(os.path.dirname(dst) or OUT, exist_ok=True)
            with open(dst, "w", encoding="utf-8") as f:
                f.write(txt)
            n_ok += 1
        except Exception as e:
            n_fail += 1
            note_fail("xml", name, e)
    log("res_xml decoded ok=%d fail=%d" % (n_ok, n_fail))

# ------------------------------------------------------------- resources.arsc
try:
    arsc = apk.get_android_resources()
    adir = os.path.join(OUT, "arsc")
    os.makedirs(adir, exist_ok=True)
    pkgs = list(arsc.get_packages_names())
    id_to_name = {}
    strings = {}
    summary = {"packages": pkgs, "types": {}, "counts": {}}
    for pkg in pkgs:
        try:
            pub = arsc.get_public_resources(pkg)
            if isinstance(pub, bytes):
                pub = pub.decode("utf-8", "replace")
            with open(os.path.join(adir, "public_%s.xml" % re.sub(r"\W+", "_", pkg)), "w",
                      encoding="utf-8") as f:
                f.write(pub)
            for t, n, i in re.findall(
                    r'<public\s+type="([^"]+)"\s+name="([^"]+)"\s+id="(0x[0-9a-fA-F]+)"', pub):
                id_to_name[int(i, 16)] = [t, n]
        except Exception as e:
            note_fail("arsc_public", pkg, e)
        # androguard 4.x: get_id(package, rid) is per-id, so enumerate the ids
        # collected from the public table above and resolve each one.
        types = set()
        for rid, (rtype, nm) in sorted(id_to_name.items()):
            types.add(rtype)
            got = {}
            try:
                for conf, val in arsc.get_resolved_res_configs(rid):
                    cs = str(conf)
                    loc = cs.split("=", 1)[0].strip().strip("'") or "default"
                    got[loc] = val
            except Exception as e:
                note_fail("arsc_resolve", "%s/0x%08x" % (pkg, rid), e)
            if rtype == "string" and got:
                strings[nm] = got
        summary["types"][pkg] = sorted(t for t in types if t)
        summary["counts"][pkg] = {t: sum(1 for v in id_to_name.values() if v[0] == t)
                                  for t in summary["types"][pkg]}
    json.dump({"0x%08x" % k: v for k, v in sorted(id_to_name.items())},
              open(os.path.join(adir, "id_to_name.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    json.dump(id_to_name and {str(k): v for k, v in sorted(id_to_name.items())} or {},
              open(os.path.join(adir, "idmap.json"), "w", encoding="utf-8"),
              ensure_ascii=False)
    json.dump(strings, open(os.path.join(adir, "strings_by_locale.json"), "w",
                            encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(summary, open(os.path.join(adir, "summary.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    json.dump({i.filename: [i.file_size, "%08x" % i.CRC]
               for i in z.infolist() if i.filename.startswith("res/")},
              open(os.path.join(adir, "res_files.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    log("arsc dumped: %d ids, %d string resources, packages=%s"
        % (len(id_to_name), len(strings), pkgs))
except Exception as e:
    note_fail("arsc", APK_PATH, e)
    log("arsc FAILED %r" % (e,))

# ------------------------------------------------------------------ java all
if not SKIP_JAVA:
    jdir = os.path.join(OUT, "java_all")
    os.makedirs(jdir, exist_ok=True)
    dexs = sorted(n for n in z.namelist() if n.startswith("classes") and n.endswith(".dex"))
    tot_ok = tot_fail = tot_skip = 0
    for dn in dexs:
        raw = z.read(dn)
        t1 = time.time()
        d = DEX(raw)
        vmx = Analysis()
        vmx.add(d)
        vmx.create_xref()
        d.set_decompiler(DecompilerDAD(d, vmx))
        classes = list(d.get_classes())
        log("%s loaded: %d classes (%.1fs)" % (dn, len(classes), time.time() - t1))
        ok = fail = skip = 0
        for idx, c in enumerate(classes):
            cname = c.get_name()[1:-1].replace("/", ".")
            if PREFIX and not cname.startswith(PREFIX):
                continue
            dst = os.path.join(jdir, cname + ".java")
            if os.path.exists(dst) and not FORCE:
                skip += 1
                continue
            try:
                signal.setitimer(signal.ITIMER_REAL, CLS_TIMEOUT)
                try:
                    src = c.get_source()
                    ok += 1
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)
            except _DecompileTimeout:
                src = ("// DECOMPILE TIMEOUT: DAD did not terminate within %.0fs "
                       "for this class (machine-generated parsers are a known "
                       "pathological case). The class bytecode is untouched in "
                       "raw/%s.\n" % (CLS_TIMEOUT, dn))
                fail += 1
                note_fail("timeout", "%s (%s)" % (cname, dn),
                          "DAD > %.0fs" % CLS_TIMEOUT)
                log("  TIMEOUT %s (%s)" % (cname, dn))
            except Exception as e:
                src = "// DECOMPILE FAILED: %r\n" % (e,)
                fail += 1
                note_fail("class", "%s (%s)" % (cname, dn), e)
            os.makedirs(os.path.dirname(dst) or jdir, exist_ok=True)
            with open(dst, "w", encoding="utf-8") as f:
                f.write("// %s (%s)\n" % (cname, dn))
                f.write(src)
            if (idx + 1) % 250 == 0:
                log("  %s %d/%d ok=%d fail=%d skip=%d (%.1fs)"
                    % (dn, idx + 1, len(classes), ok, fail, skip, time.time() - t1))
        log("%s done: ok=%d fail=%d skip=%d (%.1fs)" % (dn, ok, fail, skip, time.time() - t1))
        tot_ok += ok
        tot_fail += fail
        tot_skip += skip
        del d, vmx, classes, raw
        gc.collect()
    log("TOTAL java ok=%d fail=%d skip=%d prefix=%r" % (tot_ok, tot_fail, tot_skip, PREFIX))

open_fails()
log("_FAILS.tsv written (%d entries)" % len(fails))
log("EXTRACTION COMPLETE -> %s" % OUT)
