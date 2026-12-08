# -*- coding: utf-8 -*-
"""
PARDIK SMART IPTV - Windows 10 backend.
Pure-stdlib Python. No third-party dependencies.

Replicates the network/behaviour contract of the Android app
(com.dexin.wanchuan.iptv3) discovered by reverse engineering:
  * same URL builders          (IptvSP.getAddress/getUrl/getImagePath/getHttpVodPath/getLiveRtspUrl)
  * same defaults              (10.21.0.10 : 8030, RTSP 554, settings password 111999)
  * same JSON keys             (Gson field names)
  * same WebSocket channels    (ws://{ip}:{port}/dx-admin/websocket/{mac}  and  /iptv2/websocket/{room})
Serves a local web UI on 127.0.0.1 and proxies / remuxes streams so a browser
window can play RTSP / HLS / HTTP / UDP sources.
"""
import json
import os
import re
import sys
import time
import uuid
import socket
import struct
import collections
import base64
import hashlib
import threading
import subprocess
# module level: StreamSession.__init__ purges a stale session dir on retry
# (P4, round 46). It used to be imported locally inside the self-heal helper
# only, so the new call site raised NameError at runtime - py_compile cannot
# see that, tools/smoke/test_p4_stale_error.py did.
import shutil
import urllib.parse
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# A Windows console runs an OEM code page (cp720 / cp437 / ...) that cannot
# encode the Persian strings this backend logs; one unguarded print() would
# raise UnicodeEncodeError and silently kill the calling thread (which is how
# a box can freeze on the boot screen with ping_times stuck at 0). Make stdio
# lossy-safe once, at import, and mirror every log line to backend.log so a
# remote install can be diagnosed from a file instead of a screenshot.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="backslashreplace")
    except Exception:
        pass

APP_VERSION_NAME = "2.7.2.06"
# defined HERE, above build_stamp(): the call below runs at import time and
# used to sit ~50 lines ABOVE this assignment - the NameError disappeared
# into the except and /api/config reported an empty build on every machine.
HERE = os.path.dirname(os.path.abspath(__file__))


def build_stamp():
    """commit sha baked into the zip by build_package.sh - the title bar and
    the diagnosis panel quote it, so a single photo proves which build runs."""
    try:
        for base in (os.path.dirname(HERE), HERE):
            p = os.path.join(base, "build_info.json")
            if os.path.exists(p):
                return json.load(open(p, encoding="utf-8")).get("commit") or ""
    except Exception:
        pass
    return ""


BUILD_STAMP = build_stamp()
APP_VERSION_CODE = 20702006

# --------------------------------------------------------------------------- #
# Deployment flavour
#   The APK ("PARDIK SMART IPTV", com.dexin.wanchuan.iptv3) is a *platform*: the
#   vendor ships the same build to hotels and to residential towers and switches
#   features with server flags. Pardik's own deployment for the Ronika Palace
#   residential complex in Kahak is a pure IPTV client - live domestic/satellite
#   channels, VOD, timeshift - so the hotel services (catering, room service,
#   laundry, taxi, wake-up, check-out, folio, hotel intro) are not part of it.
#   IPTV_MODE=residential (default) hides them; IPTV_MODE=hotel keeps the full
#   platform behaviour for parity testing against the APK.
# --------------------------------------------------------------------------- #
# IptvConfig.DEFAULT_SERVER_IP in the APK - a factory/demo address, not necessarily
# the Ronika Palace head-end, so the diagnostics say so explicitly.
DEFAULT_SERVER_HINT = "10.21.0.10:8030"

APP_MODE = (os.environ.get("IPTV_MODE") or "residential").strip().lower()
if APP_MODE not in ("residential", "hotel"):
    APP_MODE = "residential"

BRANDING = {
    "residential": {
        "product": "PARDIK IPTV",
        "title": "PARDIK IPTV",
        "subtitle": "مجتمع مسکونی رونیکا پالاس کوهک",
        "subtitle_en": "Ronika Palace Residential Complex, Kahak",
        "welcome": "ساکنین محترم، خوش آمدید",
        "welcome_en": "Dear residents, welcome",
        "unit_label": "شماره واحد",
        "unit_label_en": "Unit number",
        "welcome_word": "به شبکهٔ تلویزیون اینترنتی مجتمع خوش آمدید؛ کانال‌های زندهٔ داخلی و ماهواره‌ای، آرشیو ویدئو و بازپخش در دسترس شماست.",
        "welcome_word_en": "Welcome to the residential IPTV service: domestic and satellite live channels, the video archive and catch-up TV.",
        "vendor": "شرکت پاردیک",
        "install_name": "PARDIK IPTV - Ronika Palace Kahak",
    },
    "hotel": {
        "product": "PARDIK SMART IPTV",
        "title": "PARDIK SMART IPTV",
        "subtitle": "",                     # taken from Settings.hotelName
        "subtitle_en": "",
        "welcome": "میهمانان عزیز",
        "welcome_en": "Respect guests",
        "unit_label": "شماره اتاق",
        "unit_label_en": "Room number",
        "welcome_word": "به هتل ما خوش آمدید. در خدمت شما هستیم!",
        "welcome_word_en": "Welcome to our hotel. We are at your service!",
        "vendor": "شرکت پاردیک",
        "install_name": "PARDIK SMART IPTV",
    },
}

WEB_DIR = os.path.join(HERE, "web")

# --------------------------------------------------------------------------- #
# Settings store  (mirrors Android SharedPreferences "settings" / IptvSP)
# --------------------------------------------------------------------------- #
DEFAULTS = {
    "server_ip": "10.21.0.10",
    "server_port": 8030,
    "default_server_ip": "10.21.0.10",
    "other_server_ip": "10.21.0.10",
    "password": "111999",
    "need_password": True,
    "iptv_room_number": "",
    # v2.7.2.06: IptvSP switched SharedPreferences -> MMKV and renamed the
    # style key ("select_app_style_flag" -> "app_layout_style", default 0).
    "app_layout_style": 0,
    "select_app_style_flag": 4,          # kept for compatibility
    "use_vlc_paly_live_prg": False,      # v2: hand live playback to VLC
    "autostart": False,                  # v2: BootReceiver equivalent
    "selected_apps": [],                 # v2: SettingAppShowActivity / app.db
    "play_speed": 1.0,                   # v2: txt_play_speed
    "select_language_flag": 1,
    "server_language_flag": 3,
    "server_language_defalut_select_flag": 1,
    "scroll_duration_time": 60000,
    "rtsp_port": 554,
    "app_language": "fa",
    "layout_style": 4,
    "favourites": [],
    "last_channel": None,
    "device_iface": "",
    "device_iface_kind": "unknown",
    # R57 (external review of 8147d18): the ffmpeg input flag +discardcorrupt
    # became a setting so the field can A/B it on the real box. Default true
    # = shipped behaviour since round 46; see ts_input_fflags() for the
    # measured sandbox A/B and why the default did not move.
    "discard_corrupt": True,
}


def portable_root():
    """A portable.flag beside the app means: keep EVERYTHING (settings,
    logs, hls cache) inside this folder - a USB-stick install that never
    touches the profile and needs no installer at all."""
    try:
        base = os.path.dirname(HERE)
        if os.path.exists(os.path.join(base, "portable.flag")):
            return base
    except Exception:
        pass
    return None


def data_dir():
    env = os.environ.get("IPTV_DATA_DIR")
    if env:
        d = env
    elif os.name == "nt":
        pr = portable_root()
        if pr:
            d = os.path.join(pr, "_userdata")
        else:
            base = os.environ.get("APPDATA") or os.path.expanduser("~")
            d = os.path.join(base, "PARDIK-SMART-IPTV")
    else:
        d = os.path.join(HERE, "_userdata")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = HERE
    return d


def mac_is_real(mac):
    """A MAC the platform can key a client record by: six hex octets, and not
    Android's own placeholder for "no adapter could be read"."""
    m = str(mac or "").strip().upper()
    return (bool(re.match(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$", m))
            and m != "02:00:00:00:00:00")


def apply_detected_mac(store, detected):
    """Write the freshly detected MAC into a settings dict, honouring an
    explicit override. Returns the MAC now in use.

    R51-10 (external review, round 51) asked for the MAC to be LOCKED after the
    first successful registration, on the reading that the APK caches it in
    SharedPreferences. Round 51 rejected that as written: the round-41
    decompile recorded in this repository's register read
    IptvUtil.getEthMacAddress() as a fresh read of /sys/class/net/eth0/address,
    17 upper-cased characters, per call. R53 CORRECTS THE RECORD on the same
    reviewer's re-disassembly, which this session could neither confirm nor
    refute from repository artifacts (no apk/dex/smali ships here, and
    analysis/out/ holds no smali for the method): getEthMacAddress has TWO
    overloads - the no-argument one the round-41 note describes, and a
    Context-taking one that first reads SharedPreferences, returns a
    17-character value if present, else reads eth0 and SAVES it - and
    getMacAddress() calls the Context one (method_id 33876, prototype LL,
    invoke-static). On that reading the APK does cache, and the round-41 note
    described only the no-argument overload; the round-51 no-cache sentence
    was an over-generalisation from one overload and is withdrawn here.
    The engineering decision is unchanged and no longer rests on "no cache":
    this port re-detects on every boot and offers device_mac_manual plus both
    the in-use and the detected value in /api/diagnose, DELIBERATELY not
    replicating the APK cache - a MAC cached from a boot where the driver was
    not ready is exactly the wrong-identity failure a lock was meant to
    prevent, and the override covers the operator need without it. Locking
    after the first successful registration stays optional, and declined.

    What is real is the need to override the automatic answer, because R51-9
    shows the pick can name the wrong adapter on a two-NIC box. So detection
    still runs on every start (APK-faithful), what it produced is always kept
    for diagnosis, and one explicit flag - device_mac_manual, set by whoever
    POSTs /api/settings with a MAC they mean - is the only thing that stops a
    later detection overwriting it. No hidden lock; /api/diagnose shows the
    value in use, the value detected, and which strategy named the adapter.
    """
    detected = str(detected or "").strip().upper()
    stored = str(store.get("device_mac") or "").strip().upper()
    store["device_mac_detected"] = detected
    if store.get("device_mac_manual") and mac_is_real(stored):
        if detected and detected != stored:
            try:
                append_log("MAC override active: adapters report %s, settings "
                           "keep %s" % (detected, stored))
            except Exception:
                pass
        return stored
    if mac_is_real(detected):
        store["device_mac"] = detected
        return detected
    if mac_is_real(stored):
        return stored
    store["device_mac"] = "02:00:00:00:00:00"
    return store["device_mac"]


class Settings(object):
    def __init__(self):
        self.path = os.path.join(data_dir(), "settings.json")
        self.d = dict(DEFAULTS)
        self.lock = threading.RLock()
        self.load()
        # IptvUtil.getMacAddress() resolves the identity at run time
        # (eth0 -> wlan0 -> serial -> 02:00:00:00:00:00) and the platform server
        # keys the client record by MAC, so refresh it on every start: a box that
        # was on Wi-Fi yesterday may be cabled today. R51-10 kept that behaviour
        # (the APK re-reads, it does not cache) and added the one thing that was
        # missing: an explicit override survives detection, and what detection
        # saw is recorded beside it. See apply_detected_mac().
        apply_detected_mac(self.d, detect_mac())
        self.d["device_iface"] = NETWORK.get("iface", "")
        self.d["device_iface_kind"] = NETWORK.get("kind", "unknown")
        self.d["device_mac_source"] = NETWORK.get("mac_source", "")
        self.save()

    def load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                user = json.load(f)
            for k, v in user.items():
                self.d[k] = v
        except Exception:
            pass

    def save(self):
        with self.lock:
            try:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.d, f, ensure_ascii=False, indent=1)
                os.replace(tmp, self.path)
            except Exception:
                pass

    def get(self, k, default=None):
        return self.d.get(k, DEFAULTS.get(k, default))

    def set(self, k, v):
        self.d[k] = v
        self.save()

    # --- IptvSP equivalents ---
    def address(self):
        return "http://%s:%s" % (self.get("server_ip"), self.get("server_port"))

    def url(self, ep):
        return self.address() + "/iptv2/" + ep

    def image_path(self, p):
        return self.address() + "/iptv2/manager/" + p

    def http_vod_path(self):
        return self.address() + "/iptv2/vod/"

    def live_rtsp_url(self, number):
        return "rtsp://%s:%s/live/%s.sdp" % (
            self.get("server_ip"), self.get("rtsp_port"), number)

    def ser_address(self):
        return "%s:%s" % (self.get("server_ip"), self.get("server_port"))


def detect_local_ip():
    """The IPv4 this box would use to reach the head-end.

    A UDP connect() transmits nothing - it only asks the routing table which
    source address it would use - so the destination is purely a question, and
    which question is asked decides the answer. External review item آ‑۱ (round
    50) is right that asking about 10.255.255.255 answers "which NIC owns the
    DEFAULT route", while detect_network() takes the MAC from the highest-ranked
    WIRED adapter: on a two-NIC machine the reported ip and the reported
    mac/iface can describe different adapters, and the 2026-11-30 field box was
    exactly that shape (its blind wired adapter was the one whose address got
    reported while multicast flowed elsewhere).

    Asking about the head-end instead answers the question this product cares
    about, and it is strictly additive - the old question is still asked second,
    then the hostname, then the loopback, so the result can improve but never
    regress. Measured in a network namespace with no default route but a route
    to the head-end's subnet (the isolated-IPTV-VLAN shape, src pinned to
    10.99.1.5):

        connect(("10.255.255.255", 1)) -> OSError (no route)   <- today's answer
        connect(("10.21.0.10", 1))     -> 10.99.1.5            <- the useful one
        the shipped function           -> 127.0.1.1 (hostname fallback)

    So on such a box GetRoomInfo/UpdateClient tell the platform ip=127.0.1.1,
    local_subnet() sweeps 127.0.1.1-254 instead of the LAN, and mcast_ifaces()
    loses its first candidate - none of which a technician can spot, because
    every one of them looks like a plausible loopback.

    Two guards are load-bearing and were measured, not assumed. A loopback
    DESTINATION must be skipped: server_ip is 127.0.0.1 both in the smoke
    environment and in the field's mscore config (streamMediaIp 127.0.0.1:8261),
    and connect(("127.0.0.1", 1)) happily returns 127.0.0.1, which would be a
    regression rather than a fix. A loopback RESULT is rejected for the same
    reason. inet_aton is used rather than check_ipaddress() only because the
    latter is defined 700 lines below this function and this one can be reached
    from a background thread.

    This cannot change which interface multicast joins on: udp_bind_url() pins
    only to MULTICAST["iface"], the address the probe PROVED flows, and
    mcast_ifaces() enumerates every IPv4 the machine owns, so this reorders the
    first candidate at most and the probe still decides.
    """
    st = globals().get("SETTINGS")
    try:
        head = str(st.get("server_ip") or "").strip() if st else ""
    except Exception:
        head = ""
    for dest in (head, "10.255.255.255"):
        if not dest or dest.startswith("127."):
            continue
        try:
            socket.inet_aton(dest)      # a hostname would make connect() resolve
        except Exception:               # DNS on a path that must stay instant
            continue
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        ip = ""
        try:
            s.connect((dest, 1))
            ip = s.getsockname()[0]
        except Exception:
            ip = ""
        finally:
            s.close()
        if ip and not ip.startswith("127."):
            return ip
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return "127.0.0.1"


def _mac_fallback():
    try:
        node = uuid.getnode()
        mac = "%012x" % node
        return ":".join(mac[i:i + 2] for i in range(0, 12, 2)).upper()
    except Exception:
        return "02:00:00:00:00:00"


WIFI_HINTS = ("wireless", "wi-fi", "wifi", "wlan", "802.11")
WIRED_HINTS = ("ethernet", "gbe", "gigabit", " lan", "lan ", "pci e", "pcie",
               "realtek", "atheros", "intel(r) eth", "broadcom netxtreme")


def _iface_ipv4(name):
    """The primary IPv4 bound to one interface, without shelling out.

    Off-Windows half of R51-9's "which adapter owns the address we report?"
    question; on Windows Get-NetIPAddress answers it in the same batch as the
    adapter list. SIOCGIFADDR returns the primary address, which is all
    detect_network() needs. Any failure is an empty list, and an empty list
    leaves the previous adapter-ranking behaviour exactly as it was - this can
    refine the answer, never remove one.
    """
    try:
        import fcntl
        import struct
    except ImportError:
        return []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            packed = fcntl.ioctl(s.fileno(), 0x8915,   # SIOCGIFADDR
                                 struct.pack("256s", str(name)[:15].encode("utf-8")))
            ip = socket.inet_ntoa(packed[20:24])
        finally:
            s.close()
        return [ip] if ip else []
    except Exception:
        return []


def detect_interfaces():
    """Physical adapters as [{name, mac, kind, up}] - kind is ethernet|wifi|other.
    IptvUtil.getMacAddress() reads eth0 first and only then wlan0, because the
    set-top boxes (and this deployment) are wired; the same preference applies
    here so a machine with both a cable and Wi-Fi reports the cable's MAC."""
    out = []
    if os.name == "nt":
        # Get-NetAdapter descriptions are vendor strings, so they survive a
        # non-English Windows (ipconfig's headers do not).
        ps = ("Get-NetAdapter -Physical | Select-Object Name,InterfaceDescription,MacAddress,Status "
              "| ConvertTo-Json -Compress")
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                               capture_output=True, timeout=20, creationflags=flags)
            txt = (r.stdout or b"").decode("utf-8", "replace").strip()
            data = json.loads(txt) if txt else []
            if isinstance(data, dict):
                data = [data]
            for a in data:
                mac = (a.get("MacAddress") or "").replace("-", ":").upper()
                if not mac or mac.count(":") != 5:
                    continue
                low = ((a.get("InterfaceDescription") or "") + " " + (a.get("Name") or "")).lower()
                kind = "wifi" if any(h in low for h in WIFI_HINTS) else (
                    "ethernet" if any(h in low for h in WIRED_HINTS) else "other")
                out.append({"name": a.get("Name") or "", "mac": mac, "kind": kind,
                            "up": (a.get("Status") or "").lower() == "up"})
        except Exception:
            pass
    if not out:
        base = "/sys/class/net"
        try:
            for n in sorted(os.listdir(base)):
                if n == "lo":
                    continue
                try:
                    mac = open(os.path.join(base, n, "address")).read().strip().upper()
                except Exception:
                    mac = ""
                if not mac or mac == "00:00:00:00:00:00":
                    continue
                try:
                    up = open(os.path.join(base, n, "operstate")).read().strip() == "up"
                except Exception:
                    up = False
                kind = ("wifi" if n.startswith(("wl", "ra", "ath")) else
                        "ethernet" if n.startswith(("eth", "en", "usb")) else "other")
                out.append({"name": n, "mac": mac, "kind": kind, "up": up})
        except Exception:
            pass
    # R51-9 (external review, round 51): every adapter now also carries the IPv4
    # addresses it owns, so detect_network() can answer "which adapter does the
    # IP we report belong to?" instead of ranking wired adapters and hoping.
    # Additive and best-effort: a failed lookup leaves ips empty and the old
    # ranking decides, so this cannot make identity detection worse than it was.
    for a in out:
        a.setdefault("ips", [])
    if out and os.name == "nt":
        by_alias = {}
        try:
            ps2 = ("Get-NetIPAddress -AddressFamily IPv4 | "
                   "Select-Object InterfaceAlias,IPAddress | ConvertTo-Json -Compress")
            r2 = subprocess.run(["powershell", "-NoProfile", "-NonInteractive",
                                 "-Command", ps2], capture_output=True, timeout=12,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            txt2 = (r2.stdout or b"").decode("utf-8", "replace").strip()
            rows = json.loads(txt2) if txt2 else []
            if isinstance(rows, dict):
                rows = [rows]
            for e in rows:
                alias = (e.get("InterfaceAlias") or "").strip()
                ip = (e.get("IPAddress") or "").strip()
                if alias and ip:
                    by_alias.setdefault(alias, []).append(ip)
        except Exception:
            by_alias = {}
        for a in out:
            if by_alias.get(a.get("name")):
                a["ips"] = by_alias[a["name"]]
    elif out:
        for a in out:
            ips = _iface_ipv4(a.get("name"))
            if ips:
                a["ips"] = ips
    return out


def detect_network():
    """The identity the platform server knows this client by.

    R51-9 (external review, round 51): the MAC used to come from the
    highest-ranked UP wired adapter while the IP came from detect_local_ip(),
    which asks the routing table about the HEAD-END. On a two-NIC box those are
    two different questions with two different answers, so GetRoomInfo could
    report one adapter's address beside another adapter's MAC - and the
    2026-11-30 field box was exactly that shape (detect_local_ip()'s own
    docstring records it: the blind wired adapter's address was reported while
    multicast flowed elsewhere). The platform keys the client record by MAC, so
    a MAC from an adapter that carries no IPTV traffic is an identity that does
    not describe the connection in use.

    Now the address decides: the adapter that OWNS the IP detect_local_ip()
    returned supplies the MAC, the name and the kind. A loopback address owns
    nothing and is skipped, so the smoke environment and the field's mscore
    config (streamMediaIp 127.0.0.1) fall through to the old ranking rather than
    to a fabricated answer. mac_source names which strategy answered, because
    "the MAC is wrong" is only actionable if the box can say how it chose.
    """
    rank = {"ethernet": 0, "wifi": 1, "other": 2}
    ifs = detect_interfaces()
    up = sorted([i for i in ifs if i["up"]], key=lambda i: rank.get(i["kind"], 3))
    ranked = up[0] if up else (sorted(ifs, key=lambda i: rank.get(i["kind"], 3))[:1] or [None])[0]
    ip = detect_local_ip()
    owner = None
    if ip and not ip.startswith("127."):
        for i in ifs:
            if ip in (i.get("ips") or []):
                owner = i
                break
    chosen = owner or ranked
    mac_source = ("ip-owner" if owner else
                  "ranked-up" if up else
                  "ranked-any" if ranked else "none")
    if not chosen:
        return {"mac": _mac_fallback(), "iface": "", "kind": "unknown", "ip": ip,
                "wired": False, "interfaces": ifs, "mac_source": mac_source}
    return {"mac": chosen["mac"], "iface": chosen["name"], "kind": chosen["kind"],
            "ip": ip, "wired": chosen["kind"] == "ethernet", "interfaces": ifs,
            "mac_source": mac_source}


def detect_mac():
    return NETWORK["mac"] if NETWORK.get("mac") else _mac_fallback()


# Seeded instantly, refreshed in the background. detect_network() shells out
# to PowerShell (Get-NetAdapter) on Windows and on a cold/WMI-slow machine that
# cost 10-20 s AT IMPORT TIME - before main() could bind the HTTP socket, so
# the launcher's wait window expired while python was merely enumerating
# adapters (external review of b53d3bb, field photos 2026-11-21). The previous
# run's cached values are good enough for the first seconds; /api/network still
# recomputes synchronously on demand so unplugging shows up without a restart.
NETWORK = {"mac": _mac_fallback(), "iface": "", "kind": "unknown",
           "ip": "", "wired": False, "interfaces": []}


def refresh_network(background=False):
    def _do():
        global NETWORK
        try:
            net = detect_network()
            if net:
                NETWORK = net
                # R51-9/R51-10: keep the SETTINGS copy of the identity in step
                # with the live one. This background refresh runs seconds after
                # boot, i.e. after Settings.__init__ recorded whatever the
                # seeded NETWORK still held (the serial-derived fallback), so
                # without this the diagnostic pair device_mac_detected /
                # device_mac_source that /api/config publishes stayed at its
                # boot-time values until somebody POSTed /api/network - and a
                # technician asking "which adapter did it pick, and did a human
                # override it?" would read a stale answer. Same override-
                # respecting write as the other two call sites, so an explicit
                # device_mac_manual still wins.
                apply_detected_mac(SETTINGS.d, net.get("mac"))
                SETTINGS.d["device_mac_source"] = net.get("mac_source", "")
                SETTINGS.save()
        except Exception as e:
            try:
                append_log("network refresh failed: %r" % (e,))
            except Exception:
                pass
    if background:
        threading.Thread(target=_do, daemon=True, name="net-detect").start()
    else:
        _do()

SETTINGS = Settings()


def append_log(line):
    """backend.log in the data dir: the only forensic trail a headless install
    leaves behind (the console window is hidden by design)."""
    try:
        p = os.path.join(data_dir(), "backend.log")
        if os.path.exists(p) and os.path.getsize(p) > 900000:
            os.replace(p, p + ".old")
        with open(p, "a", encoding="utf-8", errors="replace") as f:
            f.write(line + "\n")
    except Exception:
        pass


# --- deployment-baked head-end (install\headend.txt -> launch.ps1 -> env) ----
# tools/extract_headend.py reads 10.21.0.10:8030 (RTSP 554) out of the vendor
# APK's IptvConfig - the only building address embedded in the software - and
# the installer ships it as headend.txt. It is applied as a *seed*: once a
# resident changes the address from Settings the marker matches and their
# choice survives restarts; re-editing headend.txt re-seeds it.
_seed_ip = os.environ.get("IPTV_SERVER_IP", "").strip()
_seed_port = os.environ.get("IPTV_SERVER_PORT", "").strip()
if _seed_ip:
    _seed = "%s:%s" % (_seed_ip, _seed_port or SETTINGS.get("server_port"))
    if SETTINGS.get("headend_seed") != _seed:
        SETTINGS.d["server_ip"] = _seed_ip
        if _seed_port.isdigit():
            SETTINGS.d["server_port"] = int(_seed_port)
        SETTINGS.d["headend_seed"] = _seed
        SETTINGS.save()

# --------------------------------------------------------------------------- #
# HTTP API client (mirrors HttpUtil / OkGo usage)
# --------------------------------------------------------------------------- #
TIMEOUT = 8.0


# OkHttp in the APK never consults the Windows system proxy; urllib does, and a
# machine behind a PAC/proxy would otherwise send every head-end call (even to
# 10.x LAN addresses) into the proxy and time out. Pin the opener to direct.
_NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# The same policy has to cover the CHILD processes, and it did not. ffmpeg
# honours the http_proxy/all_proxy ENVIRONMENT variables (it documents
# "-http_proxy  <string>  set HTTP proxy to tunnel through"), so a remux
# inherits whatever proxy the environment names and tunnels a LAN head-end
# request through it. MEASURED in this sandbox with http_proxy=http://127.0.0.1:1
# exported before the backend started: every remuxed channel died with
#   ffmpeg exit 145 [tcp @ ...] Connection to tcp://127.0.0.1:1 failed:
#   Connection refused | Error opening input file
#   http://127.0.0.1:8030/iptv2/vod/test.ts
# while the same channel against a backend started WITHOUT those variables
# returned a valid playlist and its segment. The remuxed set is essentially the
# whole live line-up (184 of the field's 186 channels are pure multicast), so
# this is a total loss of picture rather than a degraded one. It is external
# review item ج‑۱ reached through the child process instead of urllib, and
# install/launch.ps1's Invoke-LocalApi already learned the identical lesson for
# PowerShell - "Invoke-WebRequest honours the Windows proxy (Psiphon/Nova live
# on the field machines)" - by setting Proxy=$null.
# Honest scope note: Windows keeps the system proxy in the REGISTRY, not in the
# environment, and getenv() does not see it, so this is not proven to bite the
# field today. What is proven is that a machine which does export those
# variables loses every remuxed channel, and that "direct, always" now covers
# the child too - so no environment can silently re-route the media path.
PROXY_ENV_KEYS = ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY",
                  "all_proxy", "ALL_PROXY", "no_proxy", "NO_PROXY")


def direct_env(base=None):
    """os.environ with every proxy variable removed - for spawning ffmpeg."""
    env = dict(os.environ if base is None else base)
    for k in PROXY_ENV_KEYS:
        env.pop(k, None)
    return env


def http_get(url, timeout=TIMEOUT, binary=False, headers=None):
    req = urllib.request.Request(url, headers=headers or {
        "User-Agent": "PARDIK-SMART-IPTV-Win/%s" % APP_VERSION_NAME})
    with _NO_PROXY.open(req, timeout=timeout) as r:
        data = r.read()
        ctype = r.headers.get("Content-Type", "")
    if binary:
        # N2 (round 49): hasattr() only covers a MISSING attribute. For a
        # file:// or data: URL urllib returns an addinfourl whose .status
        # EXISTS but is None (FileHandler passes no code), so the old test
        # returned None and every caller that formatted it as %d raised
        # "%d format: a real number is required, not NoneType". Measured on
        # Python 3.11: file:// -> status=None code=None; HTTPError -> both 404.
        st = getattr(r, "status", None) or getattr(r, "code", None) or 200
        return data, ctype, int(st)
    return data, ctype, 200


def api_get(endpoint, params=None, timeout=TIMEOUT):
    """The APK builds manager URLs as {addr}/iptv2/{ep}; some deployments also
    expose them under {addr}/iptv2/manager/{ep}. Try the APK form first, then
    fall back to the manager form."""
    qs = ("?" + urllib.parse.urlencode(params)) if params else ""
    last = None
    for base in (SETTINGS.address() + "/iptv2/",
                 SETTINGS.address() + "/iptv2/manager/"):
        url = base + endpoint + qs
        try:
            data, ctype, status = http_get(url, timeout=timeout)
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 404:
                continue
            raise
        except Exception as e:
            last = e
            continue
        try:
            return json.loads(data.decode("utf-8", "replace"))
        except ValueError as e:
            # 200 but not JSON (captive portal, proxy error page, wrong
            # deployment shape) - the /iptv2/manager/ form must still get
            # its chance instead of dying on the first base.
            last = e
            continue
    if isinstance(last, Exception):
        raise last
    raise IOError("no response")


def api_post_form(endpoint, fields, timeout=TIMEOUT):
    """POST application/x-www-form-urlencoded with the SAME base-URL fallback
    as api_get (/iptv2/ then /iptv2/manager/) and the same proxy bypass.
    The APK's mscore transmit handshake (LivePlayerActivity.playTV ->
    notifyServerStartTransmmitPrg -> GetLiveStart, then getProgramStatus ->
    GetLiveStatus) is a FORM POST of name+mac; the old GET wrappers never
    triggered anything on the head-end."""
    body = urllib.parse.urlencode(fields or {}).encode("utf-8")
    last = None
    for base in (SETTINGS.address() + "/iptv2/",
                 SETTINGS.address() + "/iptv2/manager/"):
        req = urllib.request.Request(
            base + endpoint, data=body,
            headers={"User-Agent": "PARDIK-SMART-IPTV-Win/%s" % APP_VERSION_NAME,
                     "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with _NO_PROXY.open(req, timeout=timeout) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 404:
                continue
            raise
        except Exception as e:
            last = e
            continue
        try:
            return json.loads(data.decode("utf-8", "replace"))
        except ValueError as e:
            last = e
            continue
    if isinstance(last, Exception):
        raise last
    raise IOError("no response")


def safe_headend_path(rel, allow_query=False):
    """N7 (round 49 audit): /api/raw?path= and /api/img?path= append a
    caller-supplied string straight onto SETTINGS.address(), so the string is a
    URL fragment, not a filename, and it is interpreted as one.

    What was measured before the fix (live backend, attacker origin on :47723):
      path=@127.0.0.1:47723/stolen -> urlsplit() really does read the host as
        the attacker's, but the request then dies with "Name or service not
        known": http.client, unlike urlsplit, does NOT strip userinfo, so it
        tries to resolve "127.0.0.1:8030@127.0.0.1". Arbitrary-host SSRF is
        therefore NOT achievable this way - the claim was tested, not assumed.
      path=//host:port/x           -> stays a PATH on the configured head-end (404).
      path=../../../etc/passwd     -> dot-segments are sent verbatim (urllib does
        not normalise them), so this walks off /iptv2/manager/ on the head-end.
      path=x?admin=1               -> query injection into that same request.
    Control characters and spaces are already refused by the stdlib
    ("URL can't contain control characters"), so header injection was never open.

    The residual risk is confined to the head-end this box is already talking
    to, which is why this is hardening rather than an emergency: keep the
    diagnostic working, stop it escaping its own prefix.
    """
    r = (rel or "").strip()
    if not r:
        return None, "empty path"
    if r.startswith("@"):
        return None, "a leading '@' would make the head-end address userinfo"
    if r.startswith("//"):
        return None, "a leading '//' is not a path on this head-end"
    if not r.startswith("/"):
        r = "/" + r
    if "#" in r:
        return None, "a fragment would truncate the request"
    if "?" in r and not allow_query:
        return None, "a query string is not part of an asset path"
    segs = [s for s in r.split("/") if s]
    if ".." in segs:
        return None, "'..' would escape the head-end path this endpoint is for"
    return r, ""


def api_get_raw(path, timeout=TIMEOUT):
    url = SETTINGS.address() + path
    return http_get(url, timeout=timeout, binary=True)


class Api(object):
    """Every manager endpoint used by the Android app."""

    def mac(self):
        return SETTINGS.get("device_mac")

    def _m(self, extra=None):
        p = {"mac": self.mac()}
        if extra:
            p.update(extra)
        return p

    def get_settings(self):
        return api_get("GetSettings")

    def get_client(self):
        return api_get("GetClient", self._m())

    def get_welcome_word(self):
        # GetWelcomWord?mac= (the platform's own spelling) -> WelcomeWordBean
        # {content, content_en}; "%s%" is the guest name, "%s%:" the salutation.
        return api_get("GetWelcomWord", self._m())

    def get_apk(self):
        # GetAPK -> List<ThirdPartyApkBean> behind the "third app" popup (type 8)
        return api_get("GetAPK")

    def get_room_info(self):
        return api_get("GetRoomInfo", self._m({
            "ip": detect_local_ip(), "online": "1",
            "versionCode": APP_VERSION_CODE, "versionName": APP_VERSION_NAME}))

    def update_client(self, playing=""):
        p = self._m({
            "ip": detect_local_ip(), "online": "1",
            "versionCode": APP_VERSION_CODE, "versionName": APP_VERSION_NAME,
            "name": playing or ""})
        room = SETTINGS.get("iptv_room_number")
        if room:
            p["roomNumber"] = room
        return api_get("UpdateClient", p)

    def get_time(self):
        return api_get("GetCurrentTimeAndZone")

    def get_live_packages(self):
        return api_get("GetLivePackage", self._m())

    def get_live_tv(self, package_id=-1):
        return api_get("GetLiveTV", {"packageId": package_id, "mac": self.mac()})

    def get_live_status(self, name=None, package_id=None):
        # 2026-11-29: the APK POSTs form name=&mac= here (RE report line 197);
        # a GET with mac only was never the transmit-status call.
        if name is not None:
            return api_post_form("GetLiveStatus",
                                 {"name": name, "mac": self.mac()})
        p = self._m()
        if package_id is not None:
            p["packageId"] = package_id
        return api_get("GetLiveStatus", p)

    def get_live_start(self, name=None):
        # notifyServerStartTransmmitPrg(name, playUrl): the head-end starts
        # transmitting the channel's multicast; TransmitTvResulrBean{ready}.
        if name is not None:
            return api_post_form("GetLiveStart",
                                 {"name": name, "mac": self.mac()})
        return api_get("GetLiveStart", self._m())

    def get_vod_types(self):
        return api_get("GetVodType", self._m())

    def get_vod(self, type_id=None, ids=None, keyword=None, hot=False):
        p = {}
        if type_id is not None:
            p["typeId"] = type_id
        if ids is not None:
            p["ids"] = ids
        if keyword:
            p["keyword"] = keyword
        if hot:
            p["isHot"] = 1
        p["mac"] = self.mac()
        return api_get("GetVod", p)

    def get_vod_url(self, vod_id):
        return api_get("GetVodUrl", {"vodId": vod_id})

    def client_id(self):
        """F1 (round 39): AddVodRecord sends
        BaseApplication.getInstance().getClient().getId() - the Client bean's
        id, NOT the MAC (VodPlayerActivity:492-501). GetClient / GetRoomInfo
        answers are kept in CONNECTION.client. Fall back to the MAC only when
        the head-end never published an id, so the record stays attributable."""
        try:
            c = getattr(CONNECTION, "client", None) or {}
            v = c.get("id") if isinstance(c, dict) else None
            if v not in (None, ""):
                return str(v)
        except Exception:
            pass
        return self.mac()

    def add_vod_record(self, vod_name, duration):
        return api_get("AddVodRecord", {
            "clientId": self.client_id(), "vodName": vod_name, "duration": duration})

    def update_vod_click(self, vod_id):
        return api_get("UpdateVodClickRate", {"vodId": vod_id})

    def get_adv_image(self, type_, language_code=None):
        """GetAdvImage?mac=&type= -> List<String> of paths under /iptv2/manager/
        (getImagePath). type 1 = welcome background slideshow (PPT),
        type 3 = live-player watermark, type 12 = hotel-manager signature,
        0/2 = main-page PPT and title, 9 = home picture ad, 11 = city lookup,
        13 = service picture, 14 = wakeup picture, 17 = welcome-word title,
        18 = home-page picture (all 13 values censused from the APK).

        G1 (round 39): exactly ONE call site adds a third parameter -
        StyleOneHomePageFragment.getWifiBgPic():117 and the StyleTwo twin send
        type=15 with languageCode = 1 when getSelectLanguage() != 0 else 2.
        Optional here so that screen can be ported faithfully; no other type
        takes it."""
        p = {"type": type_}
        if language_code is not None:
            p["languageCode"] = language_code
        return api_get("GetAdvImage", self._m(p))

    def get_adv_video_em(self):
        """GetAdvVideoEM?mac= -> List<String> (WebTag.TAG_BOOT_VIDEO).
        Paths are relative to /iptv2/ (IptvSP.getUrl), e.g. "res/adv/video/x.mp4".
        Played full-screen before the welcome screen by BootVideoActivity when
        settings.advVideoEM is true, and as the welcome background video when it
        is false. Empty list -> straight to the welcome screen."""
        return api_get("GetAdvVideoEM", self._m())

    # ---- v2.7.2.06 in-player advertising (LivePlayerWithEpgActivity) ----
    def get_next_adv(self, live_id):
        """GetNextAdv?mac=&liveId= -> List<LiveProgramAdvVideoBean>
        {status, msg, resource{id,name,url,allowSkip,countTime,count,size,checked}}
        status 0 = no advert (play the channel), 200 = play resource.url first."""
        return api_get("GetNextAdv", self._m({"liveId": live_id}))

    def add_adv_history(self, id, type_=2, time=0, check=1):
        """AddAdvHistory?mac=&id=&type=&time=&check=
        type 1 = live programme watch time (id = liveProgramId)
        type 2 = advert video (id = adVideoProgramId), check 1 = played to the
        end, 2 = skipped by the guest."""
        return api_get("AddAdvHistory",
                       self._m({"id": id, "type": type_, "time": time, "check": check}))

    def get_homepage_icon(self):
        return api_get("GetHomepageIcon")

    def get_service_icon(self, package_id=None):
        p = self._m()
        if package_id is not None:
            p["packageId"] = package_id
        return api_get("GetServiceIcon", p)

    def get_scenery(self):
        return api_get("GetScenery")

    def get_hotel(self, type_id=None):
        """G4 (round 39): the two GetHotel call sites send either NOTHING
        (HotelIntroduceActivity:87) or typeId (HotelIntroAlbumActivity:64,
        .params("typeId", getIntent().getIntExtra("ALBUM_TYPE_ID", -1))).
        Neither sends mac - the port's ?mac= was invented."""
        return api_get("GetHotel", None if type_id is None else {"typeId": type_id})

    def get_hotel_type(self):
        return api_get("GetHotelType")

    def get_hotel_information(self):
        return api_get("GetHotelInformation")

    def get_food_type(self, parent_id=None):
        # v2.7.2.06: "?parentId=" filters the food types of one catering country
        p = {"parentId": parent_id} if parent_id not in (None, "", -1) else None
        return api_get("GetFoodType", p)

    def get_clothing_type(self):
        # v2.7.2.06: laundry service (serviceType != 2) lists clothing types
        return api_get("GetClothingType")

    def get_service_order(self):
        # v2.7.2.06: room-service order history (replaces GetGoodsOrder)
        return api_get("GetServiceOrder", self._m())

    def get_live_epg(self, live_id):
        # v2.7.2.06: LivePlayerWithEpgActivity programme guide
        #
        # M4 (round 48): liveId is an INTEGER in the APK. Its own signature is
        # `private void getEpgInfoData(int p4, boolean p5)` and the caller passes
        # `((LiveTV) programsList.get(currentPosition)).getId()`, so the type
        # system forbids a non-numeric id - the APK cannot send one. This port
        # could, because parse_m3u() gives locally imported channels ids like
        # "m3u-7", and setupEpg() forwarded item.id verbatim. The head-end has
        # no such channel, so the request could never succeed: it is malformed
        # on arrival, and the mock head-end raised an unhandled ValueError on
        # int("m3u-7") and answered 500.
        #
        # Guarded here rather than only in the page, because this is the one
        # place every caller passes through. An imported channel simply has no
        # building EPG, which is an empty list, not an error - so nothing is
        # sent to the head-end at all. Playback is untouched: EPG is metadata
        # shown beside the picture, never part of the stream path.
        try:
            n = int(str(live_id).strip())
        except (TypeError, ValueError):
            n = 0
        if n <= 0:
            append_log("GetLiveEPG skipped: liveId=%r is not a head-end channel "
                       "id (an imported M3U channel has no building EPG)" % (live_id,))
            return []
        return api_get("GetLiveEPG", {"liveId": n})

    def get_food(self, type_id):
        return api_get("GetFood", {"typeId": type_id})

    def add_food_order(self, payload):
        p = self._m(payload or {})
        return api_get("AddFoodOrder", p)

    def get_food_order(self):
        return api_get("GetFoodOrder", self._m())

    def get_goods(self):
        return api_get("GetGoods")

    def get_goods_order(self):
        return api_get("GetGoodsOrder")

    def add_goods_order(self, type_id, wakeup_time=0, extra=None):
        # AddGoodsOrder?mac=&typeId=&wakeupTime=   (typeId 4 = wake-up, 7 = taxi)
        p = self._m({"typeId": type_id, "wakeupTime": wakeup_time or 0})
        if extra:
            p.update(extra)
        return api_get("AddGoodsOrder", p)

    def get_wakeup(self):
        return api_get("GetWakeUp", self._m())

    def add_checkout_order(self):
        return api_get("AddClientCheckOutOrder", self._m())

    def get_folio(self, pms_type):
        return api_get("GetFolio", self._m({"PmsType": pms_type}))

    def get_consume(self):
        return api_get("GetConsume", self._m())

    def add_consume(self, consume_id, type_id=2):
        return api_get("AddConsume", self._m({"consumeId": consume_id,
                                               "typeId": type_id}))

    def get_music_category(self):
        return api_get("GetMusicCategory", self._m())

    def get_music_list(self, album_id, language_type=None):
        """G5 (round 39): MusicDetailActivity.getAlbumMusicList():124-129 sends
        ?albumId=&tvType=0&languageType={IptvSP.getSelectLanguage()}, and
        getSelectLanguage() defaults to 1 (kv.decodeInt("select_language_flag",
        1)). The port hardcoded 0, i.e. always asked for the OTHER language's
        track list. Defaults to the stored flag now.
        (StyleThreeMusicActivity:113 is a different screen and keys the list by
        musicCategoryId instead of albumId.)"""
        if language_type is None:
            language_type = SETTINGS.get("select_language_flag", 1)
        return api_get("GetMusicList", {
            "albumId": album_id, "tvType": 0, "languageType": language_type})

    def get_rec_tv(self, live_id=None):
        # v2.7.2.06: GetRecTV is called without parameters (all recorded channels)
        p = {"liveId": live_id} if live_id not in (None, "") else None
        return api_get("GetRecTV", p)

    def get_rec_program(self, live_id):
        return api_get("GetRecProgram", {"liveId": live_id})

    def get_epg_rec_program(self, live_id):
        return api_get("GetEpgRecProgram", {"liveId": live_id})

    def get_version(self):
        return api_get("GetVersion")

    def get_weather_days(self):
        """G3 (round 39): BaseApplication.getWeather():518 and the two welcome
        activities call getUrl("apk/getWeatherDays") with NO parameter at all -
        not even mac; the head-end answers for the city it already has in
        Settings.city. The port appended ?mac=."""
        return api_get("apk/getWeatherDays")

    def get_bg_musics(self):
        return api_get("apk/getClientBackgroundMusics", self._m())

    def get_bg_videos(self, type_=None):
        """G2 (round 39): MainStyleThirdActivity.getBgVideo():958 (and the
        Fourth/First/Second twins) build ONLY "?mac=" - there is no type
        parameter on this tag. The port always appended type=0, which a strict
        head-end may reject or answer differently. Sent only when a caller
        explicitly asks for one."""
        return api_get("apk/getClientBackgroundVideos",
                       self._m() if type_ is None else self._m({"type": type_}))

    def get_in_stream(self):
        return api_get("GetInStream", self._m())

    def get_subtitles(self):
        return api_get("GetSubtitles", self._m())

    def get_subtitle_style(self):
        """G6 (round 39): MyService.getSubtitleStytle():118-123 passes the bare
        getUrl("GetSubtitleStyle") to HttpUtil with no query at all."""
        return api_get("GetSubtitleStyle")

    # ---- round 39: the two WebTag values that were missing here AND have a
    # real call site in the shipped app. The other fourteen (GetFavorite,
    # AddFavorite, RemoveFavorite, GetEmergencyBroadcast, getCentralServerIp,
    # GetCurrentTimeMillis, GetClientCheckOutOrder, GetCheckInInfo,
    # GetCommodity, GetCommodityType, GetProduct, GetAlbum's siblings,
    # GetHuaXi, apk/getClientBackgroundImages) are declared in WebTag.java but
    # referenced by NO class in either 2.7.1.71 or 2.7.2.06 - their parameter
    # shapes are therefore unknowable from the source, and inventing them
    # would only add 404 noise. Verified with:
    #   grep -rl "GetFavorite" java_all | grep -v WebTag.java   -> 0 files
    def update_room_info(self, room_number):
        """SettingsActivity:294 - GET UpdateRoomInfo?mac=&roomNumber="""
        return api_get("UpdateRoomInfo",
                       {"mac": self.mac(), "roomNumber": room_number})

    def get_album(self, type_id=None):
        """MusicActivity:89 - GET GetAlbum?typeId="""
        p = {}
        if type_id is not None:
            p["typeId"] = type_id
        return api_get("GetAlbum", p)


API = Api()

# query-key (as used by the web UI / Android) -> python kwarg
PARAM_ALIAS = {
    "packageId": "package_id",
    "typeId": "type_id",
    "liveId": "live_id",
    "parentId": "parent_id",
    "albumId": "album_id",
    "vodId": "vod_id",
    "pms_type": "pms_type",
    "PmsType": "pms_type",
    "language_type": "language_type",
    "isHot": "hot",
    "ids": "ids",
    "keyword": "keyword",
    "type": "type_",
    "wakeupTime": "wakeup_time",
    "orderId": "order_id",
    "roomNumber": "room_number",
    # G1 (round 39): GetAdvImage?type=15 also takes languageCode
    # (StyleOneHomePageFragment.getWifiBgPic():117)
    "languageCode": "language_code",
    # F2 (round 39): AddVodRecord's own query keys (VodPlayerActivity:494-501)
    "vodName": "vod_name",
    "consumeId": "consume_id",
    "duration": "duration",
}

# --------------------------------------------------------------------------- #
# Connection engine - the APK's start-up handshake, ported call by call
#
#   BaseApplication.onCreate()        -> ConnectionEngine.on_create()
#     getPmsStatus()                    GetRoomInfo?mac=&ip=&online=&versionCode=&versionName=
#     getClientFromServer()             GetClient?mac=        (gated by isGetClient)
#     getDataFromServer()               GetSettings, plus GetAdvImage?type=11,
#                                       UpdateClient / GetRoomInfo on every 2nd
#                                       tick and GetCurrentTimeAndZone when the
#                                       clock is stale or the link is down
#     startServerIpThread()             the UDP 27777 announce listener
#     getTimeFromServer()               GetCurrentTimeAndZone
#     timer.schedule(task, 2000, 5000)  the 5 s maintenance loop
#
#   PingServerActivity.startTimer()   -> ConnectionEngine.ping_loop()
#     Timer(task, 0, 2000): the first tick sleeps 2 s, then times++ and while
#     times != 20 both BaseApplication.getSettingsFromServer() and the
#     activity's own GetSettings call are made; at times == 20 the app stops
#     trying and opens the welcome screen with layout 0.
#
#   BaseApplication$9                 -> `connected` becomes true only when a
#     GetSettings response parses and false when the request fails. Every menu
#     entry of MainStyleThirdActivity is gated on that flag (isConnectServer()
#     -> Toast status_disconnected), so this flag is what decides whether the
#     resident ever reaches the live-TV menu.
#
#   BaseApplication$3                 -> the head-end announces itself with a
#     JSON datagram {"ip": "...", "port": N} on UDP 27777; the client adopts it
#     (setServerIp / setOtherServerIp / setServerPort) and the next GetSettings
#     goes to the right machine. This is how a tower deployment finds its
#     server without anybody typing an address, so the port listens too.
# --------------------------------------------------------------------------- #
DISCOVERY_PORT = int(os.environ.get("IPTV_DISCOVERY_PORT", "27777"))
DISCOVERY_TIMEOUT = 20.0          # DatagramSocket.setSoTimeout(20000)
DISCOVERY_MAX_THREADS = 180       # BaseApplication.startServerIpThread(): serverIpTimes < 180
PING_MAX_ATTEMPTS = 20            # PingServerActivity$2: while (times != 20)
PING_INTERVAL = 2.0               # PingServerActivity.startTimer(): Timer(task, 0, 2000)
APP_TIMER_DELAY = 2.0             # BaseApplication.onCreate(): timer.schedule(task, 2000, 5000)
APP_TIMER_PERIOD = 5.0
DAY_MS = 86400000                 # getDataFromServer(): refresh the clock once a day
# Windows-port aid (not in the APK): when no announce arrives and the stored
# address does not answer, look for the head-end on the local subnet.
SWEEP_ENABLED = os.environ.get("IPTV_SWEEP", "1") not in ("0", "false", "no")
SWEEP_PORT_TIMEOUT = 0.35
SWEEP_HTTP_TIMEOUT = 1.5

# util.IpaddressCheck
_IP_RE = re.compile(r"^(1\d{2}|2[0-4]\d|25[0-5]|[1-9]\d|[1-9])\."
                    r"(1\d{2}|2[0-4]\d|25[0-5]|[1-9]\d|\d)\."
                    r"(1\d{2}|2[0-4]\d|25[0-5]|[1-9]\d|\d)\."
                    r"(1\d{2}|2[0-4]\d|25[0-5]|[1-9]\d|\d)$")
_DOMAIN_RE = re.compile(r"^((?!-)[A-Za-z0-9-]{1,63}(?<!-)\.)+[A-Za-z]{2,6}$")


def check_ipaddress(v):
    """IpaddressCheck.checkIpaddress - dotted quad, no leading zeros allowed."""
    return bool(v) and _IP_RE.match(str(v)) is not None


def is_valid_domain(v):
    """IpaddressCheck.isValidDomain"""
    return bool(v) and _DOMAIN_RE.match(str(v)) is not None


def has_letter(v):
    """IpaddressCheck.hasLetter - SettingsActivity rejects letters in an IP field."""
    return re.search(r"[a-zA-Z]", str(v or "")) is not None


def _port(v, default=8030):
    try:
        p = int(v)
    except Exception:
        return default
    return p if 0 < p < 65536 else default


def default_gateway():
    """The router of the interface we are on - the usual place a building's
    head-end sits when it is not the address the APK was built with."""
    try:
        if os.name == "nt":
            ps = ("(Get-NetRoute -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | "
                  "Sort-Object RouteMetric | Select-Object -First 1).NextHop")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                               capture_output=True, timeout=15, creationflags=flags)
            gw = (r.stdout or b"").decode("utf-8", "replace").strip()
            return gw if check_ipaddress(gw) else ""
        for line in open("/proc/net/route").read().splitlines()[1:]:
            f = line.split()
            if len(f) > 2 and f[1] == "00000000":
                return socket.inet_ntoa(struct.pack("<L", int(f[2], 16)))
    except Exception:
        pass
    return ""


def local_subnet(ip=None):
    """/24 neighbours of our own address, in the order a technician would try.

    The loopback guard is part of external review item آ‑۱ (round 50). When
    detect_local_ip() found no route it fell back to the hostname, which on a
    Debian-style hosts file is 127.0.1.1 - and this function rejected APIPA but
    not loopback, so it handed ServerDiscovery 253 neighbours in 127.0.1.0/24
    to probe (measured: base=127.0.1.1, 253 hosts, first 127.0.1.2). No head-end
    has ever answered on loopback, so that sweep could only cost time on a box
    that was already failing to find its server. detect_local_ip() now asks about
    the head-end first and returns a real address far more often; this guard is
    the belt behind that brace, and it is additive - a non-loopback address
    behaves exactly as before.
    """
    ip = ip or NETWORK.get("ip") or detect_local_ip()
    if not check_ipaddress(ip) or ip.startswith(("169.254.", "127.")):
        return ip, []
    base = ip.rsplit(".", 1)[0]
    hosts = ["%s.%d" % (base, i) for i in range(1, 255) if "%s.%d" % (base, i) != ip]
    return ip, hosts


class ServerDiscovery(threading.Thread):
    """BaseApplication$3 + startServerIpThread(): listen on UDP 27777 for the
    head-end's {"ip","port"} announcement and adopt it. The socket timeout is
    20 s and the listener is re-armed at most 180 times, exactly as the APK
    does, so a server that announces late is still picked up."""

    def __init__(self, engine):
        super(ServerDiscovery, self).__init__(daemon=True, name="iptv-discovery")
        self.engine = engine
        self.sock = None
        self.bound = False
        self.error = ""
        self.packets = 0
        self.threads = 0
        self.last = None
        self.stop_flag = False

    def state(self):
        return {"port": DISCOVERY_PORT, "bound": self.bound, "error": self.error,
                "packets": self.packets, "threads": self.threads, "last": self.last}

    def adopt(self, payload, why, addr=None):
        """ServerIpAddrBean {ip, port} -> setServerIp / setOtherServerIp /
        setServerPort, with the APK's own validation."""
        try:
            ip = str((payload or {}).get("ip") or "").strip()
            port = _port((payload or {}).get("port"), 0)
        except Exception:
            return False
        if not check_ipaddress(ip) or not (0 < port < 65536):
            self.engine.note("announce rejected: ip=%r port=%r" % (ip, port))
            return False
        self.last = {"ip": ip, "port": port, "why": why, "from": addr or "",
                     "at": round(time.time(), 3)}
        self.engine.adopt_server(ip, port, why)
        return True

    def run(self):
        while not self.stop_flag and self.threads < DISCOVERY_MAX_THREADS:
            self.threads += 1
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                except Exception:
                    pass
                s.bind(("0.0.0.0", DISCOVERY_PORT))
                s.settimeout(DISCOVERY_TIMEOUT)
                self.sock, self.bound, self.error = s, True, ""
                self.engine.note("discovery: listening on UDP %d (thread %d/%d)"
                                 % (DISCOVERY_PORT, self.threads, DISCOVERY_MAX_THREADS))
                while not self.stop_flag:
                    try:
                        buf, addr = s.recvfrom(512)
                    except socket.timeout:
                        break                       # -> startServerIpThread() again
                    except Exception as e:
                        self.error = str(e)
                        break
                    self.packets += 1
                    text = buf.decode("utf-8", "replace").strip()
                    self.engine.note("discovery: %d byte(s) from %s:%s -> %s"
                                     % (len(buf), addr[0], addr[1], text[:160]))
                    try:
                        payload = json.loads(text)
                    except Exception:
                        payload = None
                    if not isinstance(payload, dict):
                        time.sleep(6.0)             # BaseApplication$3: bean == null -> sleep 6000
                        continue
                    if self.adopt(payload, "udp-announce", "%s:%s" % (addr[0], addr[1])):
                        return                      # address adopted: stop announcing
                s.close()
            except Exception as e:
                self.bound, self.error = False, str(e)
                self.engine.note("discovery: bind failed on UDP %d: %s" % (DISCOVERY_PORT, e))
                time.sleep(2.0)
        self.bound = False


class ConnectionEngine(object):
    """BaseApplication + PingServerActivity, in one place.

    `connected` is the flag MainStyleThirdActivity.isConnectServer() reads, and
    the whole point of the boot phase: the welcome screen and the live-TV menu
    only open when a GetSettings response has parsed."""

    def __init__(self):
        self.lock = threading.RLock()
        self.connected = False
        self.settings = None                 # bean.Settings
        self.client = None                   # bean.Client
        self.pms_type = 0
        self.is_get_pms_data = False         # settings.getPmsType() != 0
        self.is_get_client = True            # GetClient is asked for once
        self.is_get_ping_ser_img = True      # GetAdvImage?type=11 (boot background)
        self.update_room_number = True       # BaseApplication.updateRoomNumber
        self.times = 0                       # 5 s maintenance loop counter
        self.times1 = 0                      # getDataFromServer() counter
        self.ping_times = 0                  # PingServerActivity.times
        self.server_ip_times = 0
        self.system_cur_time = 0
        self.server_time_mills = 0           # GetCurrentTimeAndZone -> DigitalClock
        self.cur_playing = ""                # UpdateClient?name=<live programme>
        self.server_room_num = ""
        self.time_zone = ""
        self.cur_language = ""
        self.phase = "boot"                  # boot -> ping -> welcome -> main
        self.welcome = None                  # openWelcomeActivity() payload
        self.last_error = ""
        self.last_ok = 0.0
        self.started = 0.0
        self.log = collections.deque(maxlen=240)
        self.discovery = ServerDiscovery(self)
        self.sweep = {"enabled": SWEEP_ENABLED, "done": False, "running": False,
                      "tried": 0, "found": None, "log": []}
        self._threads = []
        self._stop = threading.Event()

    # ---- logging / state ------------------------------------------------- #
    def note(self, msg):
        line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
        with self.lock:
            self.log.append(line)
        try:
            print("CONNECTION " + line)
            sys.stdout.flush()
        except Exception:
            pass                      # a dead/odd console must never kill a thread
        append_log("CONNECTION " + line)

    def state(self):
        try:
            return self._state()
        except Exception as e:                         # a broken state() must not
            return {"connected": bool(self.connected),  # freeze the boot screen
                    "phase": self.phase, "ping_times": self.ping_times,
                    "ping_max": PING_MAX_ATTEMPTS, "welcome": self.welcome,
                    "settings_ok": bool(self.settings), "engine_error": str(e),
                    "last_error": "state(): %s" % e,
                    "log": list(self.log)[-40:]}

    def _state(self):
        with self.lock:
            st = self.settings or {}
            return {
                "connected": self.connected,
                "phase": self.phase,
                "ping_times": self.ping_times,
                "ping_max": PING_MAX_ATTEMPTS,
                "welcome": self.welcome,
                "server": {"ip": SETTINGS.get("server_ip"), "port": SETTINGS.get("server_port"),
                           "address": SETTINGS.address(),
                           "is_factory_default": SETTINGS.get("server_ip") == DEFAULTS["server_ip"]},
                "unit": SETTINGS.get("iptv_room_number") or "",
                "server_room_num": self.server_room_num,
                "client": self.client,
                "settings_ok": bool(self.settings),
                "pms_type": self.pms_type,
                "layout": st.get("layout", SETTINGS.get("app_layout_style", 0)),
                "enter_live_page": bool(st.get("enterLivePage")),
                "need_cheek_in": bool(st.get("needCheekIn")),
                "enabled": self.is_enabled(),
                "adv_video_em": bool(st.get("advVideoEM")),
                "skip_welcome_page": bool(st.get("skipWelcomePage")),
                "ping_bg": SETTINGS.get("ping_server_bg_image") or "",
                # BaseApplication.getSettings() / curPlayingLiveProgramName /
                # DigitalClock.currentTimeMillis(): the screens read these.
                "server_settings": self.settings,
                "cur_playing": self.cur_playing,
                "server_time": self.server_time_mills,
                "time_zone": self.time_zone,
                "last_error": self.last_error,
                "last_ok": self.last_ok,
                "uptime": round(time.time() - self.started, 1) if self.started else 0,
                "discovery": self.discovery.state(),
                "sweep": {k: v for k, v in self.sweep.items() if k != "log"},
                "sweep_log": list(self.sweep["log"])[-25:],
                "log": list(self.log)[-40:],
                "ws": {"prg": bool(WS.prg and WS.prg.connected),
                       "vol": bool(WS.vol and WS.vol.connected)},
            }

    def is_enabled(self):
        """MainStyleThirdActivity.isEnabled(): only a checked-in client is
        blocked, and only when the server asks for check-in at all."""
        st = self.settings or {}
        if not st.get("needCheekIn"):
            return True
        c = self.client
        return not (c is not None and not c.get("enable", True))

    # ---- the individual server calls ------------------------------------- #
    def _fail(self, what, e):
        self.last_error = "%s: %s" % (what, e)
        self.note(self.last_error)

    def get_settings_from_server(self):
        """BaseApplication.getSettingsFromServer() + $9: this is the call that
        decides `connected`."""
        try:
            data = API.get_settings()
        except Exception as e:
            self.connected = False
            self._fail("GetSettings", e)
            return None
        if not isinstance(data, dict):
            self.connected = False
            self._fail("GetSettings", "answer is not an object (%r)" % type(data).__name__)
            return None
        self.connected = True
        self.last_ok = time.time()
        self.last_error = ""
        if data != self.settings:
            self.settings = data
            # A1/D (round 39, evidence: bean/Settings.java + WebTag.buildUrl +
            # StyleOneTvLiveFragment$1.getPlayAddress): the head-end's Settings
            # bean is the ONLY authority for which of url/rtspUrl/httpUrl/
            # hlsUrl a channel plays with. Until now this method logged
            # `protocol` and threw the rest away, so every picker downstream
            # believed the bean default "rtsp". Store protocol where the
            # pickers read it, and keep the whole bean namespaced so the
            # overlay and /api/config can show what the head-end ordered.
            proto = str(data.get("protocol") or "").strip().lower()
            if proto:
                SETTINGS.set("_server_protocol", proto)
            SETTINGS.set("_server_traffic_save", bool(data.get("trafficSaveMode")))
            for k in ("playerFlag", "tfPlayerFlag", "timeout", "streamMediaIp",
                      "streamMediaPort", "timeshiftServerIp",
                      "timeshiftServerPort", "timeshiftPlayIp",
                      "timeshiftPlayPort", "timeshiftPlayPath",
                      "timeshiftPlayProtocol", "timeshiftDays",
                      "timeshiftHours", "epg", "showPackage", "enterLivePage",
                      "skipWelcomePage", "pictureInterval", "apkUpdateType",
                      "changeChannelType", "recordMode", "chargeMode",
                      "vodFreeMinutes", "activeAdv", "advVideoEM",
                      "serverIpAddress", "timeZone", "timeFormat",
                      "trafficSaveMode", "showLogo", "showWaterMark",
                      "showWeather", "city", "hotelName", "hotelNameEn",
                      "operatorNumber", "phone", "symbol", "layout"):
                if k in data:
                    SETTINGS.set("_srv_" + k, data.get(k))
            self.pms_type = int(data.get("pmsType") or 0)
            self.is_get_pms_data = self.pms_type != 0
            lang = data.get("language")
            if lang is not None and SETTINGS.get("server_language_flag") != lang:
                SETTINGS.set("server_language_flag", lang)
            dlang = data.get("defaultLanguage")
            if dlang is not None and SETTINGS.get("server_language_defalut_select_flag") != dlang:
                SETTINGS.set("server_language_defalut_select_flag", dlang)
            # Vendor support guidance for the boxes ("if Iranian channels have
            # sound problems or play error, install VLC player"): the head-end
            # can publish the VLC switch itself. Parity: when GetSettings
            # carries use_vlc_paly_live_prg / vlc_decode_value, follow it -
            # the port then hands live playback to its BUNDLED VLC exactly
            # like LivePlayerActivity.playWithVlc on a provisioned box.
            if "use_vlc_paly_live_prg" in data:
                SETTINGS.set("use_vlc_paly_live_prg",
                             bool(data.get("use_vlc_paly_live_prg")))
            elif str(data.get("vlcDecodeValue") or
                     data.get("vlc_decode_value") or "").lower() \
                    in ("enable_vlc", "1", "true"):
                SETTINGS.set("use_vlc_paly_live_prg", True)
            self.note("GetSettings ok: protocol=%s layout=%s showPackage=%s epg=%s "
                      "enterLivePage=%s pmsType=%s"
                      % (data.get("protocol"), data.get("layout"), data.get("showPackage"),
                         data.get("epg"), data.get("enterLivePage"), self.pms_type))
        return data

    def get_client_from_server(self):
        """BaseApplication.getClientFromServer() + $7 (only while isGetClient)."""
        if not self.is_get_client:
            return self.client
        try:
            data = API.get_client()
        except Exception as e:
            self._fail("GetClient", e)
            return None
        if isinstance(data, dict):
            self.connected = True
            self.is_get_client = False
            self.client = data
            self.note("GetClient ok: name=%r enable=%s" % (data.get("name"), data.get("enable")))
        return self.client

    def get_pms_status(self):
        """BaseApplication.getPmsStatus() - despite the name it calls GetRoomInfo."""
        try:
            data = API.get_room_info()
        except Exception as e:
            self._fail("GetRoomInfo", e)
            return None
        if isinstance(data, dict):
            self.client = data
            self.connected = True
            self.note("GetRoomInfo ok: name=%r" % data.get("name"))
        return data

    def update_client(self, playing=""):
        """BaseApplication.updateClient() + $6: also how the head-end hands this
        client its unit number (Client.name -> IptvSP.setRoomNumber)."""
        try:
            data = API.update_client(playing or self.cur_playing)
        except Exception as e:
            self._fail("UpdateClient", e)
            return None
        if not isinstance(data, dict):
            return None
        self.client = data
        self.connected = True
        tz = data.get("timeZone")
        if tz and tz != self.time_zone:
            self.get_time_from_server()
        name = data.get("name")
        if self.update_room_number and name and ":" not in str(name):
            self.server_room_num = SETTINGS.get("iptv_room_number") or ""
            if self.server_room_num != name:
                SETTINGS.set("iptv_room_number", name)
                self.note("UpdateClient: unit number set to %r (was %r)"
                          % (name, self.server_room_num))
        return data

    def get_time_from_server(self):
        try:
            data = API.get_time()
        except Exception as e:
            self._fail("GetCurrentTimeAndZone", e)
            return None
        if isinstance(data, dict):
            self.time_zone = data.get("timeZone") or self.time_zone
            try:
                self.server_time_mills = int(data.get("timeMills") or 0)
            except (TypeError, ValueError):
                pass
            self.note("GetCurrentTimeAndZone ok: %s %s"
                      % (data.get("timeMills"), self.time_zone or ""))
        return data

    def get_ping_ser_img_data(self):
        """BaseApplication.getPingSerImgData() + $5: GetAdvImage?type=11 becomes
        the boot-screen background (IptvSP.setPingSerBgImg)."""
        try:
            lst = API.get_adv_image(11)
        except Exception as e:
            self._fail("GetAdvImage?type=11", e)
            return
        items = [x for x in (lst if isinstance(lst, list) else []) if x]
        if not items:
            return
        self.is_get_ping_ser_img = False
        SETTINGS.set("ping_server_bg_image", SETTINGS.image_path(items[0]))
        self.note("boot background: %s" % items[0])

    def get_force_change_program(self):
        """BaseApplication.getForceChangeProgram() - GetInStream (even ticks)."""
        try:
            API.get_in_stream()
        except Exception:
            pass                              # the APK ignores this one silently

    def get_data_from_server(self):
        """BaseApplication.getDataFromServer(), in order."""
        self.get_settings_from_server()
        if self.is_get_ping_ser_img:
            self.get_ping_ser_img_data()
        if self.times1 % 2 == 0:
            self.times1 = 0
            self.update_client()
            if self.is_get_pms_data:
                self.get_pms_status()
        self.times1 += 1
        now = int(time.time() * 1000)
        if not self.connected or (now - self.system_cur_time) > DAY_MS:
            self.system_cur_time = now
            self.get_time_from_server()

    # ---- address adoption + sweep ---------------------------------------- #
    def adopt_server(self, ip, port, why):
        port = _port(port, SETTINGS.get("server_port"))
        old = SETTINGS.address()
        SETTINGS.set("server_ip", ip)
        SETTINGS.set("other_server_ip", ip)
        SETTINGS.set("server_port", port)
        self.note("server address adopted from %s: %s (was %s)" % (why, SETTINGS.address(), old))
        self.is_get_client = True
        self.get_settings_from_server()
        WS.start()

    def sweep_for_head_end(self):
        """Windows-port aid: try the addresses a building head-end usually has.
        Only runs when the APK's own paths (stored address + UDP announce) did
        not produce a GetSettings answer."""
        if self.sweep["running"] or not SWEEP_ENABLED:
            return None
        self.sweep["running"] = True

        def log(msg):
            self.sweep["log"].append(msg)
            self.note("sweep: " + msg)

        def answers(ip, port):
            try:
                sk = socket.create_connection((ip, int(port)), timeout=SWEEP_PORT_TIMEOUT)
                sk.close()
            except Exception:
                return False
            url = "http://%s:%s/iptv2/GetSettings" % (ip, port)
            try:
                data, _ct, _st = http_get(url, timeout=SWEEP_HTTP_TIMEOUT)
                obj = json.loads(data.decode("utf-8", "replace"))
                return isinstance(obj, dict) and bool(obj)
            except Exception:
                return False

        try:
            port = _port(SETTINGS.get("server_port"))
            gw = default_gateway()
            mine, hosts = local_subnet()
            first = [SETTINGS.get("server_ip"), DEFAULTS["server_ip"],
                     SETTINGS.get("other_server_ip"), gw,
                     mine.rsplit(".", 1)[0] + ".1" if check_ipaddress(mine) else "",
                     mine.rsplit(".", 1)[0] + ".254" if check_ipaddress(mine) else ""]
            seen, ordered = set(), []
            for ip in first:
                if ip and check_ipaddress(ip) and ip not in seen:
                    seen.add(ip)
                    ordered.append(ip)
            log("candidates: %s (gateway %s, local %s)" % (", ".join(ordered), gw or "-", mine))
            for ip in ordered:
                self.sweep["tried"] += 1
                if answers(ip, port):
                    log("head-end answered on %s:%s" % (ip, port))
                    self.sweep["found"] = "%s:%s" % (ip, port)
                    self.adopt_server(ip, port, "sweep")
                    return ip
            if not self.connected and hosts:
                log("scanning %d host(s) of %s/24 on port %d" % (len(hosts), mine.rsplit(".", 1)[0], port))
                found = []

                def probe(ip):
                    self.sweep["tried"] += 1
                    if answers(ip, port):
                        found.append(ip)

                threads = [threading.Thread(target=probe, args=(h,), daemon=True) for h in hosts]
                for t in threads[:64]:
                    t.start()
                for t in threads[:64]:
                    t.join(timeout=SWEEP_PORT_TIMEOUT + SWEEP_HTTP_TIMEOUT + 1)
                for chunk in range(64, len(threads), 64):
                    for t in threads[chunk:chunk + 64]:
                        t.start()
                    for t in threads[chunk:chunk + 64]:
                        t.join(timeout=SWEEP_PORT_TIMEOUT + SWEEP_HTTP_TIMEOUT + 1)
                    if found:
                        break
                if found:
                    ip = sorted(found, key=lambda x: int(x.rsplit(".", 1)[1]))[0]
                    log("head-end answered on %s:%s" % (ip, port))
                    self.sweep["found"] = "%s:%s" % (ip, port)
                    self.adopt_server(ip, port, "sweep")
                    return ip
                log("no head-end answered on this subnet")
            return None
        finally:
            self.sweep["running"] = False
            self.sweep["done"] = True

    # ---- the two APK loops ----------------------------------------------- #
    def app_tick(self):
        """BaseApplication$1.run() - Timer(task, 2000, 5000)."""
        if self.settings is not None and (self.times % 2) == 0:
            self.get_force_change_program()
        if self.times in (0, 5):
            self.times = 0
            self.get_client_from_server()
            self.get_data_from_server()
        self.times += 1

    def ping_tick(self):
        """PingServerActivity$2.run() - Timer(task, 0, 2000), 20 attempts."""
        if self.welcome is not None:
            return True                                   # isLeave: the timer is cancelled
        self.ping_times += 1
        if self.ping_times != PING_MAX_ATTEMPTS:
            self.get_settings_from_server()               # BaseApplication.getSettingsFromServer()
            self.ping_get_settings_from_server()          # the activity's own call
        else:
            self.note("ping: %d attempts without an answer -> welcome with layout 0"
                      % PING_MAX_ATTEMPTS)
            self.open_welcome(False, 0)
        return self.welcome is not None

    def ping_get_settings_from_server(self):
        """PingServerActivity.getSettingsFromServer() + $3: on the first parsed
        answer it stores the language/layout and opens the welcome screen."""
        data = self.get_settings_from_server()
        if not isinstance(data, dict) or self.welcome is not None:
            return
        layout = data.get("layout")
        if layout is not None:
            SETTINGS.set("app_layout_style", layout)
        lang = data.get("language")
        if lang is not None:
            SETTINGS.set("select_language_flag", lang)
        self.open_welcome(bool(data.get("advVideoEM")),
                          SETTINGS.get("app_layout_style", 0), lang)

    def open_welcome(self, adv_video_em, layout, language=None):
        """PingServerActivity.openWelcomeActivity(advVideoEM, layout[, language]):
        advVideoEM -> BootVideoActivity, layout 0 -> WelcomeStyleZeroActivity,
        any other layout (5 included, a decompiler artefact) -> WelcomeStyleOther."""
        if self.welcome is not None:
            return
        if self.settings is not None:
            SETTINGS.set("app_layout_style", layout)
        style = SETTINGS.get("app_layout_style", 0)
        if adv_video_em:
            screen = "bootvideo"
        elif style == 0 or style == 5:
            screen = "welcome_zero"
        else:
            screen = "welcome_other"
        self.welcome = {"advVideoEM": bool(adv_video_em), "layout": style,
                        "language": language, "screen": screen,
                        "connected": self.connected,
                        "main": "MainStyleThird" if style == 0 else "MainStyleFourth"}
        self.phase = "welcome"
        self.note("openWelcomeActivity(advVideoEM=%s, layout=%s) -> %s / %s"
                  % (adv_video_em, style, screen, self.welcome["main"]))

    def skip_ping(self):
        """PingServerActivity.onKeyDown(): any key leaves the boot screen at once."""
        if self.welcome is None:
            st = self.settings or {}
            self.open_welcome(bool(st.get("advVideoEM")),
                              int(st.get("layout") or SETTINGS.get("app_layout_style", 0) or 0),
                              st.get("language"))
            self.note("ping: left by a key press")
        return self.welcome

    def ping_loop(self):
        time.sleep(PING_INTERVAL)                    # the first tick sleeps 2 s
        while not self._stop.is_set() and self.welcome is None:
            try:
                done = self.ping_tick()
            except Exception as e:
                self._fail("ping tick", e)
                done = False
            if done:
                break
            self._stop.wait(PING_INTERVAL)

    def app_loop(self):
        while not self._stop.is_set():
            if self._stop.wait(APP_TIMER_PERIOD):
                break
            try:
                self.app_tick()
            except Exception as e:
                self._fail("maintenance loop", e)
            try:
                STREAMS.maintain()
            except Exception as e:
                self._fail("stream maintain", e)

    def sweep_loop(self):
        """Runs after the boot phase: if the APK's own paths found nothing, look
        for the head-end on the local subnet (Windows-port aid)."""
        self._stop.wait(PING_MAX_ATTEMPTS * PING_INTERVAL + 2)
        if self._stop.is_set() or self.connected:
            return
        self.sweep_for_head_end()
        if self.connected and self.welcome is None:
            self.ping_get_settings_from_server()

    # ---- lifecycle -------------------------------------------------------- #
    def on_create(self):
        """BaseApplication.onCreate(), in the APK's order."""
        self.started = time.time()
        self.system_cur_time = int(time.time() * 1000)
        self.note("onCreate: mac=%s iface=%s ip=%s server=%s"
                  % (SETTINGS.get("device_mac"), NETWORK.get("iface"),
                     NETWORK.get("ip"), SETTINGS.address()))
        # BaseApplication runs these in order, but on a real Windows box any one
        # of them can throw (odd adapter, proxy, code page, ...); a dead step
        # must never stop the chain or the PingServerActivity timers.
        for step in (self.get_pms_status, self.get_client_from_server,
                     self.get_data_from_server, self.start_server_ip_thread,
                     self.get_time_from_server, WS.start):
            try:
                step()
            except Exception as e:
                self._fail("onCreate:%s" % getattr(step, "__name__", "step"), e)
        self.phase = "ping"
        for target, name in ((self.app_loop, "iptv-app-timer"),
                             (self.ping_loop, "iptv-ping-timer"),
                             (self.sweep_loop, "iptv-sweep")):
            try:
                th = threading.Thread(target=target, daemon=True, name=name)
                th.start()
                self._threads.append(th)
            except Exception as e:
                self._fail("thread:%s" % name, e)

    def start_server_ip_thread(self):
        """BaseApplication.startServerIpThread() - at most 180 listener threads."""
        if self.discovery.is_alive():
            return
        self.server_ip_times += 1
        if self.server_ip_times > DISCOVERY_MAX_THREADS:
            return
        self.discovery = ServerDiscovery(self)
        self.discovery.start()

    def retry(self):
        """Settings -> "reconnect": the whole boot handshake again."""
        self.note("retry requested by the user")
        self.connected = False
        self.welcome = None
        self.ping_times = 0
        self.times = 0
        self.times1 = 0
        self.is_get_client = True
        self.is_get_ping_ser_img = True
        self.phase = "ping"
        self.sweep["done"] = False
        self.sweep["found"] = None
        self.get_client_from_server()
        self.get_data_from_server()
        self.start_server_ip_thread()
        threading.Thread(target=self.ping_loop, daemon=True, name="iptv-ping-retry").start()
        threading.Thread(target=self.sweep_loop, daemon=True, name="iptv-sweep-retry").start()
        return self.state()


CONNECTION = ConnectionEngine()


def _thread_excepthook(args):
    """A thread that dies silently is exactly how the boot screen froze on the
    field: log it into the engine (and backend.log) instead."""
    import traceback
    name = getattr(args.thread, "name", "?")
    CONNECTION.note("thread %s died: %r" % (name, args.exc_value))
    tb = "".join(traceback.format_exception(args.exc_type, args.exc_value,
                                            args.traceback)).strip()
    if tb:
        CONNECTION.note(tb[-900:])


threading.excepthook = _thread_excepthook


# --------------------------------------------------------------------------- #
# v2.7.2.06 local features
#   * SettingAppShowActivity + database/app.db  -> "APP show in menu"
#   * use_vlc_paly_live_prg                     -> hand playback to VLC
#   * util.BootReceiver                         -> start with Windows
# --------------------------------------------------------------------------- #
RUN_KEY = r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "PARDIK-SMART-IPTV"


# --------------------------------------------------------------------------- #
# Optional external channel list (m3u / m3u8 playlist)
#   A residential head-end is usually published as a plain playlist rather than
#   through the platform's GetLiveTV table. When it is enabled, the parsed
#   entries become the live channel list (group-title -> package) and the server
#   list is the fallback.
# --------------------------------------------------------------------------- #
def m3u_file():
    return os.path.join(data_dir(), "m3u.json")


def parse_m3u(text):
    out = []
    name, group, logo = "", "", ""
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTINF"):
            attrs = dict(re.findall(r'([\w-]+)\s*=\s*"([^"]*)"', line))
            group = attrs.get("group-title") or group or ""
            logo = attrs.get("tvg-logo") or ""
            name = attrs.get("tvg-name") or (line.split(",", 1)[1].strip() if "," in line else "")
        elif line.startswith("#"):
            continue
        else:
            out.append({"id": "m3u-%d" % (len(out) + 1), "number": len(out) + 1,
                        "name": name or line, "url": line,
                        "group": group or "Channels", "logo": logo})
            name, logo = "", ""
    return out


def load_m3u():
    d = {"enabled": False, "url": "", "path": "", "text": "", "channels": [],
         "error": "", "updated": 0}
    try:
        with open(m3u_file(), "r", encoding="utf-8") as f:
            d.update(json.load(f))
    except Exception:
        pass
    return d


def save_m3u(d):
    try:
        tmp = m3u_file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, m3u_file())
    except Exception:
        pass
    return d


def refresh_m3u(d):
    """Read the playlist from url / path / pasted text and parse it."""
    text, err = d.get("text") or "", ""
    try:
        if d.get("url"):
            # N1b (round 49): this is the second caller-supplied URL that
            # reaches urllib, and http_get() itself has no scheme policy. The
            # function already separates the two cases on purpose - `url` is the
            # NETWORK playlist and `path` is the LOCAL file (expanduser'd just
            # below) - so requiring http(s) here removes no legitimate feature,
            # it just stops a file:// URL typed into the wrong field (or pushed
            # at this box by rendered content) from turning into a local read.
            if not playable_scheme(d["url"], PROXY_SCHEMES):
                err = ("blocked: the playlist URL must start with http:// or "
                       "https:// - for a file on this machine use the path field")
                append_log("M3U blocked non-http(s) playlist url: %.80r" % (d["url"],))
            else:
                data, ctype, st = http_get(d["url"], timeout=25)
                if st != 200:
                    err = "HTTP %s" % st
                text = data.decode("utf-8", "replace") if isinstance(data, bytes) else (data or "")
        elif d.get("path"):
            with open(os.path.expanduser(d["path"]), "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
    except Exception as e:
        err = str(e)
    chans = parse_m3u(text)
    d["channels"] = chans
    d["error"] = err or ("" if chans else "playlist is empty")
    d["updated"] = int(time.time())
    if not d.get("text") and text:
        d["text"] = text[:200000]        # keep a copy so the list survives offline
    return save_m3u(d)


def diagnose():
    """Pre-flight check for live playback: is the head-end reachable, does it hand
    out channels, and can this machine actually play the URLs it returns?
    Everything the UI shows in Settings -> "Connection check" comes from here."""
    # R51-9 / R51-10: "the MAC is wrong" is only actionable if the box can say
    # HOW it chose the adapter and whether a human overrode the answer. This is
    # the section a technician reads in Settings -> Connection check, so it
    # carries the strategy name beside the value, and the detected-vs-in-use
    # pair that makes an override visible instead of mysterious. Additive: the
    # page reads network.mac and network.ip by name (app.js), never the keys.
    net = {k: NETWORK.get(k) for k in ("mac", "iface", "kind", "ip", "wired",
                                       "mac_source")}
    net["mac_detected"] = SETTINGS.get("device_mac_detected") or ""
    net["mac_manual"] = bool(SETTINGS.get("device_mac_manual"))
    out = {
        "mode": APP_MODE,
        "server": {"ip": SETTINGS.get("server_ip"), "port": SETTINGS.get("server_port"),
                   "rtsp_port": SETTINGS.get("rtsp_port"), "address": SETTINGS.address()},
        "unit": SETTINGS.get("iptv_room_number") or "",
        "network": net,
        "ffmpeg": bool(find_ffmpeg()),
        "ffmpeg_path": find_ffmpeg() or "",
        "vlc": bool(find_vlc()),
        "vlc_fetch": vlc_fetch_enabled(),
        "multicast": dict(MULTICAST),
        "mscore": dict(MSCORE),
        "checks": [], "issues": [], "ok": True,
    }

    def chk(name, ok, detail="", hint=""):
        """hint is only reported when the check fails, so a green line never
        carries advice that reads like a problem."""
        ok = bool(ok)
        out["checks"].append({"name": name, "ok": ok,
                              "detail": detail if ok else (detail or hint),
                              "hint": "" if ok else hint})
        if not ok:
            out["ok"] = False
            out["issues"].append(hint or detail or name)

    # 1. the cable itself: a MAC and an IP that is not APIPA/self-assigned
    wired = bool(NETWORK.get("wired"))
    ip = NETWORK.get("ip") or ""
    chk("network_adapter", bool(NETWORK.get("mac")),
        "%s (%s) mac=%s ip=%s" % (NETWORK.get("iface") or "-", NETWORK.get("kind") or "-",
                                  NETWORK.get("mac") or "-", ip or "-"),
        "هیچ کارت شبکهٔ فیزیکی‌ای پیدا نشد؛ کابل شبکه را بررسی کنید.")
    if not wired:
        out["checks"].append({"name": "wired_link", "ok": False,
                              "detail": "کارت شبکهٔ انتخاب‌شده %s است" % (NETWORK.get("kind") or "-"),
                              "hint": "ترجیح با کابل شبکه است: کابل را وصل کنید و «اتصال مجدد به سرور» را بزنید."})
    if ip.startswith("169.254."):
        out["checks"].append({"name": "ip_address", "ok": False, "detail": ip,
                              "hint": "آی‌پی 169.254.x.x یعنی DHCP روی LAN پاسخ نداده؛ با مدیر مجتمع "
                                      "بررسی کنید یا آی‌پی ثابت ست کنید."})

    # 2. TCP to the head-end (fast, tells a wrong IP from a blocked port)
    tcp_ms, tcp_err = None, ""
    try:
        t0 = time.time()
        sk = socket.create_connection((str(SETTINGS.get("server_ip")), int(SETTINGS.get("server_port"))), timeout=4)
        sk.close()
        tcp_ms = int((time.time() - t0) * 1000)
    except Exception as e:
        tcp_err = str(e)
    chk("tcp_head_end", tcp_ms is not None,
        ("%d ms" % tcp_ms) if tcp_ms is not None else tcp_err,
        "به %s نمی‌رسیم؛ آی‌پی/پورت هداند را در تنظیمات وارد کنید (پیش‌فرض کارخانه %s "
        "است و ممکن است مال شبکهٔ شما نباشد)." % (SETTINGS.address(), DEFAULT_SERVER_HINT))

    # 3. the APK's own handshake: is the boot loop connected, and did the
    #    head-end announce itself on UDP 27777 (BaseApplication$3)?
    conn = CONNECTION.state()
    out["connection"] = {k: conn[k] for k in ("connected", "phase", "ping_times", "ping_max",
                                              "last_error", "server_room_num", "enabled")}
    out["discovery"] = conn["discovery"]
    out["sweep"] = conn["sweep"]
    disc = conn["discovery"]
    chk("udp_announce", bool(disc.get("bound")),
        ("UDP %s فعال، %d بسته" % (disc.get("port"), disc.get("packets") or 0))
        if disc.get("bound") else (disc.get("error") or "شنونده بسته است"),
        "شنوندهٔ UDP %s بالا نیامد؛ اگر برنامهٔ دیگری این پورت را گرفته آن را ببندید. "
        "هداند پاردیک آدرسش را روی همین پورت اعلام می‌کند." % disc.get("port"))
    if disc.get("packets"):
        out["checks"].append({"name": "server_announce", "ok": bool(disc.get("last")),
                              "detail": json.dumps(disc.get("last") or {}, ensure_ascii=False),
                              "hint": ""})
    chk("handshake", bool(conn.get("connected")),
        "connected=%s phase=%s تلاش %d/%d" % (conn.get("connected"), conn.get("phase"),
                                              conn.get("ping_times"), conn.get("ping_max")),
        "دست‌دادن GetSettings انجام نشد؛ برنامه مثل نرم‌افزار برج ۲۰ بار هر ۲ ثانیه تلاش "
        "می‌کند و تا پاسخ نگیرد وارد منوی پخش زنده نمی‌شود. آدرس هداند را در تنظیمات "
        "وارد کنید یا «جستجوی هداند» را بزنید.")

    # 3b. the registration verdict the field log finally exposed (2026-11-23):
    #     GetClient answers name=<mac> enable=False - the head-end keeps a
    #     client record for this MAC but marks it DISABLED. Control plane
    #     still serves it (settings, 186 channels) while the media plane
    #     (multicast + RTSP) stays silent: the classic unregistered-client
    #     signature. Say it out loud instead of letting the resident guess.
    cl = conn.get("client") or {}
    if isinstance(cl, dict) and cl:
        en = cl.get("enable")
        chk("client_registration", en is not False,
            "GetClient: name=%s enable=%s" % (cl.get("name"), en),
            "" if en is not False else
            ("سرور کنترل پروندهٔ این MAC را با enable=False برگرداند: دستگاه در پنل "
             "پاردیک ثبت/فعال نشده و سرویس رسانه فقط به کلاینت‌های فعال جریان می‌دهد. "
             "متن پاردیک در README پورتابل را بفرستید تا همین MAC فعال شود."))

    live_ok, live_det = fw_live_rules()
    if os.name == "nt":
        chk("fw_rules_live", bool(live_ok),
            "windows says: %s" % live_det,
            "" if live_ok else
            ("قاعدهٔ UDP مولتی‌کست در فایروال ویندوز وجود ندارد/غیرفعال است؛ دکمهٔ "
             "«ثبت فایروال (UAC)» یا install\\allow_multicast.bat با Run as administrator."))
    fw_ok = fw_marker_present()
    chk("firewall_rules", fw_ok,
        "marker=%s root=%s" % ("present" if fw_ok else "missing", fw_root()),
        "" if fw_ok else
        ("قاعده‌های فایروال مولتی‌کست برای پوشهٔ در حال اجرا ثبت نشده؛ روی پیام پخش "
         "دکمهٔ «ثبت فایروال (UAC)» را بزنید یا install\\allow_multicast.bat را با "
         "Run as administrator اجرا کنید. بدون آن python/ffmpeg کر می‌مانند ولی VLC بازی می‌کند."))
    root = fw_root()
    chk("serving_root", "appdata" not in root.lower(), root,
        "" if "appdata" not in root.lower() else
        ("پورت 8787 دست پوشهٔ دیگری از همین برنامه است نه پوشه‌ای که باز کردید؛ STOP.bat "
         "بزنید، میان‌بر PARDIK را از shell:startup و Task Manager>Startup غیرفعال کنید، "
         "پوشهٔ AppData\\Local\\PARDIK-SMART-IPTV را rename کنید و PORTABLE.bat همین "
         "پوشه را اجرا کنید."))

    # 4. the platform contract: GetSettings then the live tables
    st = None
    if tcp_ms is not None:
        try:
            st = API.get_settings()
            chk("get_settings", isinstance(st, dict),
                "protocol=%s showPackage=%s epg=%s activeAdv=%s" % (
                    (st or {}).get("protocol"), (st or {}).get("showPackage"),
                    (st or {}).get("epg"), (st or {}).get("activeAdv")),
                "GetSettings پاسخ نداد؛ سرویس iptv2 روی سرور در حال اجرا نیست؟")
        except Exception as e:
            chk("get_settings", False, str(e),
                "GetSettings خطا داد: %s" % e)

    chans, pkgs = [], []
    if isinstance(st, dict):
        try:
            pkgs = API.get_live_packages() or []
        except Exception:
            pkgs = []
        try:
            chans = API.get_live_tv(-1) or []
        except Exception as e:
            chk("get_live_tv", False, str(e), "GetLiveTV خطا داد: %s" % e)
        if chans:
            chk("get_live_tv", True, "%d کانال در %d بسته" % (len(chans), len(pkgs) or 0), "")
        else:
            chk("get_live_tv", False, "هیچ کانالی برنگشت",
                "سرور کانالی برای این MAC/واحد برنگرداند؛ ثبت دستگاه در پنل پردیک را بررسی کنید.")

    # 4b. RTSP over TCP: the decisive discriminator between "the media plane
    #     is unreachable" (VLAN / switch / server firewall) and "the media
    #     server answers but this client gets nothing" (registration). RTSP
    #     is TCP 554 - the Windows firewall's inbound UDP rules cannot be the
    #     reason a TCP OPTIONS dies, so a red line here means NETWORK, not
    #     this machine's firewall.
    sip = str(SETTINGS.get("server_ip") or "")
    rtsp_port = int(SETTINGS.get("rtsp_port") or 554)
    if sip and not sip.startswith("169.254."):
        rsp, rerr = "", ""
        try:
            sk = socket.create_connection((sip, rtsp_port), timeout=4)
            sk.settimeout(3)
            sk.sendall(("OPTIONS rtsp://%s:%d RTSP/1.0\r\nCSeq: 1\r\n\r\n"
                        % (sip, rtsp_port)).encode("ascii"))
            rsp = sk.recv(200).decode("utf-8", "replace").strip()
            sk.close()
        except Exception as e:
            rerr = str(e)
        ok = rsp.upper().startswith("RTSP/1.0")
        any_rtsp = any(
            (c.get("url") or c.get("src") or "").startswith("rtsp://") or
            any(v.startswith("rtsp://") for v in (c.get("urls") or {}).values())
            for c in chans)
        if not ok and chans and not any_rtsp:
            # 184/186 field channels are pure multicast: a dead RTSP port
            # then says nothing about live TV (only VOD/timeshift), so it
            # must not pollute issues[] (external review).
            chk("rtsp_tcp", True,
                (rsp.splitlines()[0][:80] if rsp else (rerr or "پاسخی نیامد")) +
                " — اطلاعاتی: هیچ کانالی RTSP نیست؛ پخش زندهٔ این هداند فقط "
                "مولتی‌کست است و RTSP فقط برای VOD/timeshift معنا دارد", "")
        else:
            chk("rtsp_tcp", ok,
            (rsp.splitlines()[0][:80] if rsp else (rerr or "پاسخی نیامد")),
            ("پورت TCP %d رسانه باز است ولی پاسخ RTSP نیامد؛ سرویس رسانهٔ "
             "هداند مشکل دارد." % rtsp_port) if not rerr else
            ("به پورت RTSP (TCP %s:%d) نمی‌رسیم. این مسیر TCP است و فایروال "
             "UDP مقصرش نیست: یا این کامپیوتر در VLAN دیگری نسبت به گیرنده‌های "
             "ساختمان است، یا سرور رسانه فقط به دستگاه‌های ثبت‌شده سرویس "
             "می‌دهد. با مدیر شبکهٔ مجتمع چک کنید." % (sip, rtsp_port)))

    # 4c. media-port map for the network admin: which TCP ports of the
    #     head-end reach this machine at all. The field capture of
    #     2026-11-21 22:4x is the textbook case: control port 8030 answers
    #     in 2 ms and returns 186 channels, while RTSP 554 times out and
    #     every multicast group delivers 0 bytes - control plane routed,
    #     media plane filtered (media VLAN / switch ACL / MAC registration
    #     on the media server). One line of open/drop/refused per port is
    #     exactly the evidence an admin ticket needs.
    if sip and not sip.startswith("169.254."):
        mp = []
        for pn in (rtsp_port, 8060, 8080):
            try:
                s2 = socket.create_connection((sip, int(pn)), timeout=0.8)
                s2.close()
                mp.append("%s:open" % pn)
            except socket.timeout:
                mp.append("%s:drop" % pn)
            except Exception:
                mp.append("%s:refused" % pn)
        media_ok = any(m.endswith(":open") for m in mp)
        chk("media_ports", media_ok, " ".join(mp),
            "" if media_ok else
            # H5: name the control port that was actually configured, not 8030.
            (("پورت کنترل %s باز است ولی پورت‌های رسانه باز نیستند: فیلترینگ سطح "
              % (SETTINGS.get("server_port") or 8030)) +
             "شبکه (VLAN رسانه / ACL سوئیچ / ثبت MAC در سرور رسانه). این مورد دیگر "
             "نه تقصیر برنامه است نه فایروال ویندوز؛ متن آمادهٔ ticket برای مدیر "
             "شبکه/پاردیک در README پورتابل آمده است."))

    # 4a-bis. the one open media port: is there live-as-timeshift HLS on it?
    if not TIMESHIFT["root"] and time.time() - TIMESHIFT["at"] < 300:
        chk("timeshift_http", True, "probe running - reopen in ~10 s", "")
    elif TIMESHIFT["tmpl"]:
        chk("timeshift_http", True,
            ("template=%s hits=%s" % (TIMESHIFT["tmpl"],
                                      ",".join(TIMESHIFT["hits"])))[:160],
            "")
    else:
        # H5 (round 44): report the host/port that was ACTUALLY probed. The hint
        # used to print the literal http://10.21.0.10:8060/ while the probe
        # resolves both from server_settings, so on any non-default install it
        # pointed the user at a machine nobody had just tested.
        tbase = TIMESHIFT.get("base") or timeshift_base()
        thostport = tbase.replace("http://", "").rstrip("/")
        if tbase:
            tshint = ("پورت timeshift هداند باز است ولی قالب HLS/timeShift کشف نشد. "
                      "نشانی %s را در مرورگر باز کنید و عکسش را بفرستید؛ همین پرسش "
                      "در متن پاردیک هم هست." % tbase)
        else:
            tshint = ("نشانی timeshift هداند معلوم نیست: نه دست‌دادن انجام شده و نه "
                      "server_ip تنظیم شده است؛ اول اتصال به هداند را برقرار کنید.")
        chk("timeshift_http", False,
            ("%s root: %s" % (thostport or "8060?",
                              TIMESHIFT["root"] or "not probed"))[:160],
            tshint)
        if time.time() - TIMESHIFT["at"] > 300:
            probe_timeshift_background()

    # 4b. what the head-end orders for playback: server_settings.protocol.
    #     The 2026-11-21 field capture carried protocol=mscore with
    #     streamMediaIp=127.0.0.1:8261 - on the Android box playback runs
    #     through a LOCAL MStar middleware daemon on the box itself, which
    #     does not exist on Windows. This port therefore ignores mscore and
    #     plays the channels' direct urls; saying so in the diagnosis beats
    #     another silent black screen.
    ss = CONNECTION.state().get("server_settings") or {}
    proto = (ss.get("protocol") or "").strip()
    if proto:
        sm = "%s:%s" % (ss.get("streamMediaIp") or "?",
                        ss.get("streamMediaPort") or "?")
        local_ms = False
        try:
            pnum = int(ss.get("streamMediaPort") or 0)
            if pnum:
                _s = socket.create_connection(("127.0.0.1", pnum), 0.4)
                _s.close()
                local_ms = True
        except Exception:
            local_ms = False
        chk("headend_protocol", proto in ("rtsp", "hls", "http", "udp"),
            "protocol=%s streamMedia=%s local_service=%s"
            % (proto, sm, "up" if local_ms else "absent"),
            ("هداند پروتکل mscore خواسته: روی گیرندهٔ اندرویدی پخش از سرویس محلی "
             "روی خود جعبه (%s) می‌گذرد که روی ویندوز وجود ندارد. این پورت به‌جای آن "
             "نشانی مستقیم کانال‌ها (rtsp/udp/hls) را می‌زند؛ اگر پخش سیاه است قاعدهٔ "
             "فایروال مولتی‌کست (allow_multicast.bat با Run as administrator) و مسیر "
             "rtsp را چک کنید." % sm)
            if proto == "mscore" and not local_ms else "")

    # 5. can THIS machine actually receive the head-end's multicast? Android
    #    joins the group inside IjkMediaPlayer; on Windows the firewall or a
    #    VPN adapter can swallow the membership silently - VLC's cone and a
    #    zero-byte ffmpeg remux both look like "decoding failed" then.
    murl = next((c.get("url") or "" for c in chans
                 if (c.get("url") or "").startswith(("udp://", "rtp://"))), "")
    if murl:
        got, merr = _multicast_probe(murl)
        MULTICAST.update(url=murl, bytes=got, at=time.time(), error=merr)
        chk("multicast_recv", got > 0,
            ("%s → %d بایت در ۲٫۵ ثانیه (join روی %s، %s)"
             % (murl, got, ip or "؟", MULTICAST.get("mode") or "?"))
            if got else (merr or ("۰ بایت (join روی %s، %s)"
                                 % (ip or "؟", MULTICAST.get("mode") or "?"))),
            "هیچ بستهٔ مولتی‌کستی به این دستگاه نرسید، در حالی که عضویت گروه روی "
            "همین نشانی پین شده بود (ffmpeg با ?localaddr، VLC با --miface-addr، "
            "probe با IP_ADD_MEMBERSHIP روی همان رابط): پس نه آداپتر اشتباه مقصر است "
            "نه VPN. اگر allow_multicast.bat را با ادمین زده‌اید و VPN خاموش است، "
            "صفر بایت یعنی جریان در مسیر شبکه حذف می‌شود؛ آزمون جابه‌جایی پورت در "
            "README پورتابل را انجام دهید.")

    blind, egress, flowed = vlc_mcast_blind()
    chk("vlc_mcast_route", not blind,
        ("VLC بدون پین‌کردنِ رابط از %s join می‌شود ولی مولتی‌کست روی %s جریان "
         "دارد - واگذاریِ خودکار به VLC روی این جعبه ممنوع است"
         % (egress, flowed))
        if blind else
        ("join پیش‌فرضِ VLC و مسیرِ جریانِ مولتی‌کست هر دو روی %s است" % egress)
        if egress else
        ("هنوز شاهدی نیست: رابطِ جاری‌کنندهٔ مولتی‌کست ثبت نشده (ever=%s)"
         % bool(MULTICAST.get("ever"))),
        "روتِ پیش‌فرضِ مولتی‌کستِ ویندوز با رابطی که جریان روی آن است تفاوت "
        "دارد: VLC پنجرهٔ سیاه نشان می‌دهد در حالی که ffmpegِ پین‌شده دریافت "
        "می‌کند. این ردیف همان قیاس را در عکس میدانی دیدنی می‌کند.")

    ffl = ts_input_fflags()
    chk("ts_fflags", True,
        ("ffmpeg با `%s` اجرا می‌شود - بسته‌های آسیب‌دیده دور ریخته می‌شوند "
         "(پیش‌فرض از راند ۴۶)" % ffl)
        if "discardcorrupt" in ffl else
        ("ffmpeg با `%s` اجرا می‌شود - فریم‌های آسیب‌دیده به دیکدر می‌رسند "
         "(تنظیمِ discard_corrupt خاموش است)" % ffl),
        "کلیدِ A/B راند ۵۷: جایِ این تنظیم را در settings.json یا با "
        "POST /api/settings عوض کنید و بعد کانال را دوباره بزنید. خاموش "
        "یعنی فریمِ خراب به MSE می‌رسد؛ روشن یعنی فریمِ خراب دور ریخته "
        "می‌شود. تصمیمِ میدان با این ردیف گرفته می‌شود، نه با حدس.")

    # 5. can those URLs be played here?
    kinds = {}
    for c in chans:
        for f in ("hlsUrl", "httpUrl", "rtspUrl", "url"):
            v = c.get(f) or ""
            if v:
                kinds[classify(v)] = kinds.get(classify(v), 0) + 1
                break
    out["source_kinds"] = kinds
    proto = ((st or {}).get("protocol") or "").lower()
    out["protocol"] = proto or "(بدون protocol؛ انتخاب خودکار hls→http→url→rtsp)"
    needs_ff = bool(kinds.get("rtsp") or kinds.get("udp") or kinds.get("mpegts")) or proto in ("rtsp", "udp")
    if chans or needs_ff:
        chk("ffmpeg", out["ffmpeg"], out["ffmpeg_path"] or "پیدا نشد",
            "کانال‌های RTSP/TS/UDP بدون FFmpeg پخش نمی‌شوند: فایل ffmpeg.exe را در "
            "tools\\ کنار برنامه بگذارید (نصب‌کننده خودش از PyPI می‌گیرد).")

    # 6. the alternative source: an m3u playlist from the head-end
    m = m3u_public(load_m3u())
    out["m3u"] = {k: v for k, v in m.items() if k != "channels"}
    if m.get("enabled"):
        chk("m3u", bool(m.get("count")), "%d کانال از %s" % (m.get("count") or 0, m.get("url") or m.get("path") or "-"),
            "فهرست m3u خوانده نشد: %s" % (m.get("error") or "خطای نامشخص"))
    out["sample_channels"] = [
        {"number": c.get("number"), "name": c.get("name") or c.get("name_1") or "",
         "src": norm_media_url(c.get("hlsUrl") or c.get("httpUrl") or c.get("url") or c.get("rtspUrl") or "")[:120],
         "kind": classify(c.get("hlsUrl") or c.get("httpUrl") or c.get("url") or c.get("rtspUrl") or ""),
         "node": "channel" if (c.get("hlsUrl") or c.get("httpUrl") or c.get("url") or c.get("rtspUrl")) else "menu",
         "urls": {k: norm_media_url(c.get(k)) for k in ("url", "rtspUrl", "hlsUrl", "httpUrl") if c.get(k)}}
        for c in chans[:6]]
    out["multicast"] = dict(MULTICAST)
    out["mscore"] = dict(MSCORE)
    out["x264"] = ffmpeg_has_x264()
    try:
        tail = []
        lp = os.path.join(data_dir(), "backend.log")
        if os.path.exists(lp):
            for ln in open(lp, encoding="utf-8", errors="replace").read().splitlines():
                if ln.startswith("PLAYER ") or ln.startswith("MULTICAST "):
                    tail.append(ln)
        out["player_log"] = tail[-6:]
    except Exception:
        out["player_log"] = []
    return out


def m3u_public(d):
    return {"enabled": bool(d.get("enabled")), "url": d.get("url", ""),
            "path": d.get("path", ""), "error": d.get("error", ""),
            "updated": d.get("updated", 0), "count": len(d.get("channels") or []),
            "groups": sorted({c.get("group") or "" for c in (d.get("channels") or [])}),
            "channels": d.get("channels") or []}


def apps_file():
    return os.path.join(data_dir(), "apps.json")


def load_apps():
    try:
        with open(apps_file(), "r", encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {"custom": [], "selected": []}


def save_apps(d):
    try:
        with open(apps_file(), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def installed_apps():
    """Windows equivalent of PackageManager.queryIntentActivities(MAIN):
    everything the user can launch from the Start Menu, plus manually added
    entries (the Android app.db table `app(package_name, name)`)."""
    out = []
    seen = set()
    store = load_apps()
    for a in store.get("custom", []):
        n = (a.get("name") or "").strip()
        p = (a.get("path") or "").strip()
        if n and p and n not in seen:
            seen.add(n)
            out.append({"name": n, "path": p, "custom": True})
    if os.name == "nt":
        roots = []
        for env in ("APPDATA", "ProgramData"):
            base = os.environ.get(env)
            if base:
                roots.append(os.path.join(
                    base, "Microsoft", "Windows", "Start Menu", "Programs"))
        for root in roots:
            for dp, _dn, fn in os.walk(root):
                for f in fn:
                    if not f.lower().endswith(".lnk"):
                        continue
                    name = os.path.splitext(f)[0]
                    if name in seen or name.lower().startswith("uninstall"):
                        continue
                    seen.add(name)
                    out.append({"name": name,
                                "path": os.path.join(dp, f),
                                "custom": False})
    out.sort(key=lambda a: a["name"].lower())
    return out


def launch_app(name):
    for a in installed_apps():
        if a["name"] == name:
            if os.name == "nt":
                os.startfile(a["path"])  # noqa - Windows only
            else:
                subprocess.Popen(["xdg-open", a["path"]])
            return {"ok": True, "app": name}
    return {"ok": False, "error": "app not found"}


def _reuse_roots():
    """Earlier portable folders and the updater's AppData copy: the LITE test
    zip ships without ffmpeg/VLC/runtime and reuses the binaries those folds
    already proved on this machine (field request 2026-11-27: smaller zip)."""
    roots = []
    la = os.environ.get("LOCALAPPDATA")
    if la:
        roots.append(os.path.join(la, "PARDIK-SMART-IPTV"))
    parent = os.path.dirname(os.path.dirname(HERE))
    try:
        for ent in sorted(os.listdir(parent))[:25]:
            p = os.path.join(parent, ent)
            if os.path.isdir(p) and p != os.path.dirname(HERE):
                roots.append(p)
    except Exception:
        pass
    return roots


def find_vlc():
    """org.videolan.vlc on Android -> vlc.exe on Windows."""
    cands = [os.environ.get("IPTV_VLC")] if os.environ.get("IPTV_VLC") else []
    _vd = os.path.join(FF_DIR, "vlc")          # portable self-heal unpack
    cands.append(os.path.join(_vd, "vlc.exe"))
    if os.path.isdir(_vd):
        for _ent in sorted(os.listdir(_vd)):
            cands.append(os.path.join(_vd, _ent, "vlc.exe"))
    for r in _reuse_roots():
        cands.append(os.path.join(r, "tools", "vlc", "vlc.exe"))
        vd = os.path.join(r, "tools", "vlc")
        if os.path.isdir(vd):
            for ent in sorted(os.listdir(vd)):
                cands.append(os.path.join(vd, ent, "vlc.exe"))
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles"),
                     os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("LOCALAPPDATA")):
            if base:
                cands.append(os.path.join(base, "VideoLAN", "VLC", "vlc.exe"))
    else:
        for b in ("/usr/bin/vlc", "/usr/local/bin/vlc", "/snap/bin/vlc"):
            cands.append(b)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


# P1 (round 46) - field report: "sometimes several VLC windows open for no
# reason". play_with_vlc() used to Popen unconditionally with no record of the
# process it had just started, so every caller opened ANOTHER window. The UI
# has four independent hand-off sites and eight triggers that reach
# showPlayerError(); the udp path there (M1-new) sits earlier in the function
# than the once-per-channel S._vlcHanded guard and had no guard of its own, so
# one failing multicast channel produced one VLC per trigger - proven by
# tools/smoke/test_p1_vlc_spawn.js: 4 identical POSTs, 4 windows, one channel.
# The dedupe lives HERE rather than only in the page: the backend is the single
# choke point every current and future caller must pass through, and it is the
# only place that can see whether the process it spawned is still alive.
VLC_LOCK = threading.Lock()
VLC_PROC = None            # the one external player this app owns
VLC_URL = ""               # the url that player was opened with
VLC_AT = 0.0               # when it was opened
VLC_RESPAWN_SECS = 8.0     # repeats of the same url inside this window are no-ops


def vlc_stop(reason=""):
    """Close the external player WE own. Only ever touches the process this
    backend spawned - a VLC the resident opened by hand is left alone, because
    killing an unrelated player is worse than the duplicate this prevents."""
    global VLC_PROC, VLC_URL, VLC_AT
    with VLC_LOCK:
        p, VLC_PROC, VLC_URL, VLC_AT = VLC_PROC, None, "", 0.0
    if p is None:
        return {"ok": False, "reason": "not_running"}
    try:
        if p.poll() is None:
            p.terminate()          # TerminateProcess on Windows; SIGTERM elsewhere
            try:
                p.wait(timeout=4)
            except Exception:
                p.kill()
        append_log("VLC stopped (%s)" % (reason or "requested"))
        return {"ok": True}
    except Exception as e:
        return {"ok": False, "reason": str(e)}


def play_with_vlc(url, title="", force=False):
    """Mirrors LivePlayerActivity.playWithVlc(): if VLC is missing the Android
    app toasts `vlc_player_install_tips` and keeps the internal player."""
    global VLC_PROC, VLC_URL, VLC_AT
    vlc = find_vlc()
    if not vlc or not url:
        r = {"ok": False, "installed": bool(vlc), "reason": "not_installed"}
        if not vlc and url:
            # Round 47 (slim builds): being asked to hand a stream to VLC is
            # itself the consent to go and get one. Without this the answer was
            # a bare not_installed and nothing started, so a build that ships no
            # tools\vlc stayed that way until the resident happened on the
            # decode-failure panel's install button. ensure_vlc() is idempotent,
            # a no-op when any VLC is already discoverable or when
            # IPTV_VLC_FETCH=0, and its state comes back so the page can show a
            # download in progress instead of a dead end. An empty url must not
            # trigger a 121 MB download, hence the `and url`.
            r["vlc_fetch"] = ensure_vlc("external player asked")
        return r
    # 2026-11-28 field: --no-autoupdate made VLC 3.0 exit with "could not
    # start / invalid options or no plugins" - every fallback died with it.
    # The update nag stays; a working player beats a quiet one.
    # 2026-11-29 review: --meta-title is cosmetic and --miface-addr is an
    # OUTPUT-side option in VLC (the 11-27 capture proved input joins ignore
    # it: VLC received on the right NIC while pinned to the blind one), and
    # any option VLC 3.0 rejects opens a dialog and keeps the process alive,
    # which makes failure undetectable. Keep the launch minimal; cwd next to
    # vlc.exe so the plugin cache resolves even from odd working dirs.
    args = [vlc, "--play-and-exit", "--no-video-title-show"]
    # keep the APK's sourceless-group form: udp://@group:port
    m = re.match(r"(udp|rtp)://([^@:/?]+):", url)
    if m and not url.startswith(m.group(1) + "://@"):
        host = m.group(2)
        if host.split(".")[0].isdigit() and 224 <= int(host.split(".")[0]) <= 239:
            url = url.replace("://" + host, "://@" + host, 1)
    args.append(url)
    with VLC_LOCK:
        now = time.time()
        alive = VLC_PROC is not None and VLC_PROC.poll() is None
        if alive and VLC_URL == url and not force:
            if now - VLC_AT < VLC_RESPAWN_SECS:
                # The same channel, the same player, still on screen. Answering
                # ok=True keeps every caller's success path (hide the loader,
                # toast, return) unchanged, so no UI branch has to learn that
                # this call was a no-op.
                return {"ok": True, "installed": True, "player": vlc,
                        "reused": True, "reason": "already_playing"}
            # Outside the window: VLC is up and the resident asked again on
            # purpose, so fall through and replace it rather than add a second.
        if alive:
            # A different channel, or a deliberate replay: ONE window, not two.
            try:
                VLC_PROC.terminate()
                VLC_PROC.wait(timeout=3)
            except Exception:
                try:
                    VLC_PROC.kill()
                except Exception:
                    pass
            VLC_PROC = None
        try:
            VLC_PROC = subprocess.Popen(args, close_fds=True,
                                        cwd=os.path.dirname(vlc) or None)
        except Exception as e:
            VLC_PROC = None
            return {"ok": False, "installed": True, "reason": str(e)}
        VLC_URL, VLC_AT = url, now
        append_log("VLC spawned for %s (%s)" % (url, title or "-"))
        return {"ok": True, "installed": True, "player": vlc, "spawned": True}


# R54 (field 2026-12-06): the two AUTOMATIC udp hand-offs (MSE codec death and
# the 55 s stall escalation) handed the stream to VLC on every box that merely
# HAS a VLC - but VLC's IGMP join follows the OS default multicast route, which
# on a box whose IPTV VLAN carries no default route is the BLIND nic, while our
# ffmpeg flows because it pins the interface. The 2026-12-05 reading "VLC's
# empty cone means the head-end is silent" was this artefact seen from outside
# our stack: the control build ac6c76e, which fell through to the software
# transcode instead of handing off, played the very same IRIB groups (chunky).
# So measure the route instead of guessing it: a connected UDP datagram socket
# sends nothing, but the connect() runs the route lookup for 224/4 and
# getsockname() then names the egress interface - exactly the nic an unpinned
# multicast socket (VLC) will join through.
VLC_AUTO_TRIGGERS = ("auto_mse_death", "panel_auto_stall_decode")


def mcast_egress_ip(group="224.0.0.1", port=10000):
    """The source address the OS would use for an unpinned multicast join."""
    try:
        sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sk.settimeout(0.2)
        try:
            sk.connect((group, port))
            return sk.getsockname()[0]
        finally:
            sk.close()
    except OSError:
        return ""


def vlc_mcast_blind():
    """(blind, egress, flowed): would an unpinned multicast join (VLC's) leave
    through a different interface than the one this box's multicast actually
    flows on? YES only with positive evidence on both sides: a flowed interface
    from the probes (or the persisted ever + the head-end-facing ip) AND an
    egress address that is one of our own interfaces but not that one. No
    evidence yet, an egress equal to the flowed interface, or an egress that is
    not ours at all (vpn tunnels, exotic routes) all answer NO - declining a
    hand-off on uncertainty would recreate the black screen this gate exists
    to prevent."""
    flowed = MULTICAST.get("iface") or ""
    if not flowed and MULTICAST.get("ever"):
        flowed = detect_local_ip() or ""
    if not flowed:
        return False, "", ""
    egress = mcast_egress_ip()
    if not egress or egress == flowed:
        return False, egress, flowed
    if egress not in mcast_ifaces():
        return False, egress, flowed
    return True, egress, flowed


def autostart_state():
    if os.name != "nt":
        return bool(SETTINGS.get("autostart"))
    try:
        out = subprocess.run(["reg", "query", RUN_KEY, "/v", RUN_NAME],
                             capture_output=True, timeout=10)
        return out.returncode == 0
    except Exception:
        return bool(SETTINGS.get("autostart"))


def set_autostart(on):
    """util.BootReceiver equivalent: relaunch the app when Windows starts."""
    SETTINGS.set("autostart", bool(on))
    if os.name != "nt":
        return {"ok": True, "enabled": bool(on), "note": "non-windows: stored only"}
    try:
        if on:
            exe = sys.argv[0]
            cmd = '"%s"' % os.path.abspath(exe)
            subprocess.run(["reg", "add", RUN_KEY, "/v", RUN_NAME,
                            "/t", "REG_SZ", "/d", cmd, "/f"],
                           capture_output=True, timeout=10)
        else:
            subprocess.run(["reg", "delete", RUN_KEY, "/v", RUN_NAME, "/f"],
                           capture_output=True, timeout=10)
        return {"ok": True, "enabled": autostart_state()}
    except Exception as e:
        return {"ok": False, "error": str(e)}

# --------------------------------------------------------------------------- #
# FFmpeg stream engine  (RTSP / MPEG-TS / UDP  ->  HLS for the browser)
# --------------------------------------------------------------------------- #
FFMPEG = None


# Where the self-heal drop lands: <install>\tools by default, overridable for
# tests so a verification run never writes into the repository.
FF_DIR = os.environ.get("IPTV_FFMPEG_DIR") or os.path.join(os.path.dirname(HERE), "tools")


RTSP_TIMEOUT_OPT = None


def rtsp_timeout_opt():
    """Which option name THIS ffmpeg uses for the RTSP socket timeout:
    4.x calls it -stimeout, 5.x+ renamed it to -timeout (where plain
    -timeout means listen-mode and would BREAK playback). Guessing from the
    version string fails on git/daily builds ("git-2020-08-31-..." reads as
    major 2020), so ask the binary: -h demuxer=rtsp lists the real options."""
    global RTSP_TIMEOUT_OPT
    if RTSP_TIMEOUT_OPT is None:
        RTSP_TIMEOUT_OPT = "-stimeout"
        ff = find_ffmpeg()
        if ff:
            try:
                out = subprocess.run(
                    [ff, "-hide_banner", "-h", "demuxer=rtsp"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    timeout=15,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ).stdout.decode("utf-8", "replace")
                if re.search(r"\bstimeout\b", out):
                    RTSP_TIMEOUT_OPT = "-stimeout"
                elif re.search(r"\btimeout\b", out):
                    RTSP_TIMEOUT_OPT = "-timeout"
            except Exception:
                pass
    return RTSP_TIMEOUT_OPT


_HTTP_RECONNECT = None


def ts_input_fflags():
    """The -fflags value every ffmpeg input of this engine gets.

    +genpts is not negotiable: a copied TS off the wire carries no usable
    presentation timestamps for the HLS muxer.

    R57 (external review of 8147d18): +discardcorrupt is the one flag here
    that settings.json can move ("discard_corrupt", default true = the
    behaviour shipped since round 46). The review suspected the flag of
    killing whole GOPs on burst loss and recommended defaulting it OFF for
    multicast. The sandbox A/B (this repo's ffmpeg, a 30 s 720p25 x264
    GOP-50 source, six bursts of 30 missing 1316-byte datagrams, and the
    same bursts as payload corruption with sync bytes intact) measured the
    DIRECTION but not the severity or the prescription: 734/750 frames
    decoded with the flag, 748/750 without - yet no GOP-wide kill (0.64 s
    of picture lost across all six bursts) and no "non-existing PPS" in
    either position, because x264 repeats SPS/PPS at every IDR. And the
    frames the flag drops are corrupt-flagged frames: without it the decoder
    turns them into visible garbage, and garbage into MSE is exactly the
    field photo of 2026-12-06 (grey picture + macroblocks, no error). More
    decoded frames is not more playable frames. The default therefore stays
    ON; the toggle exists so a field A/B on the real feed can settle it with
    the resident's own eyes instead of anyone's synthetic clip.

    Flip with POST /api/settings {"discard_corrupt": false}; the DIAGNOSE
    row "ts_fflags" shows the current position. Sessions started before the
    flip keep their old args - re-tune the channel afterwards.
    """
    v = SETTINGS.get("discard_corrupt", True)
    if isinstance(v, str):
        v = v.strip().lower() not in ("0", "false", "no", "off", "")
    return "+genpts+discardcorrupt" if v else "+genpts"


def http_reconnect_opts():
    """M2 (round 48): the recovery options the APK's own player asks for.

    IjkVideoView.createPlayer() (extracted 2.7.2.06 source, lines 633-680) sets
    reconnect=1, reconnect_at_eof=1 and reconnect_delay_amx=2 [sic - the typo is
    in the APK] on the FORMAT category, which is exactly ffmpeg's http protocol
    -reconnect / -reconnect_at_eof / -reconnect_delay_max. The port passed none
    of them, so an http-served live .ts had no recovery at all when the head-end
    dropped the connection mid-stream: the session simply ended. That path is
    real, not theoretical - /stream/play only diverts an http source to the
    proxy when it is NOT a .ts, so GetLiveTV's own httpUrl reaches
    StreamSession and ffmpeg.

    Adopted: -reconnect, -reconnect_streamed, -reconnect_delay_max 2.

      * -reconnect is documented by ffmpeg as "auto reconnect after disconnect
        BEFORE EOF", so a finite source still ends cleanly and the H7/H8
        semantics (#EXT-X-ENDLIST on a clean exit, the named "source ended"
        failure, the bounded same-source replay) are untouched. Both tests play
        finite .ts assets over http, which is why this was read off the binary's
        own help text rather than assumed from the option name.
      * -reconnect_streamed is what makes the option apply to a LIVE feed at
        all: without it, reconnect covers only seekable streams and a streamed
        .ts is not seekable - so it would have done nothing for precisely the
        case that motivated it.
      * -reconnect_delay_max is "max delay in seconds after which to GIVE UP",
        not a retry count, so 2 bounds the window: a dead head-end still fails
        fast and the watchdog still names it, instead of reconnecting forever.

    Deliberately NOT adopted: -reconnect_at_eof. The APK sets it, but in this
    port EOF is a MEANINGFUL state - H7 finalises the playlist on a clean exit
    and H8 tells the resident "the stream reached end-of-file (the head-end
    stopped sending this channel)". Reconnecting at EOF would make a finished
    source never finish, which is a playback bug rather than an improvement. The
    APK could afford it because ijkplayer drives live TV only; this pipeline also
    serves finite recordings and VOD.

    The names are verified against the binary for the same reason
    rtsp_timeout_opt() verifies -stimeout vs -timeout: an option ffmpeg does not
    know makes it refuse to start at all, so a guessed name would turn one
    reliability fix into an outage for every http channel."""
    global _HTTP_RECONNECT
    if _HTTP_RECONNECT is None:
        _HTTP_RECONNECT = []
        ff = FFMPEG or None
        if not ff:
            try:
                ff = find_ffmpeg()
            except Exception:
                ff = None
        if ff:
            try:
                out = subprocess.run(
                    [ff, "-hide_banner", "-h", "full"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    timeout=20,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                ).stdout.decode("utf-8", "replace")
                opts = []
                # only names this binary actually documents are ever passed
                if re.search(r"^\s+-reconnect\s", out, re.M):
                    opts += ["-reconnect", "1"]
                if re.search(r"^\s+-reconnect_streamed\s", out, re.M):
                    opts += ["-reconnect_streamed", "1"]
                if re.search(r"^\s+-reconnect_delay_max\s", out, re.M):
                    opts += ["-reconnect_delay_max", "2"]
                _HTTP_RECONNECT = opts
            except Exception:
                _HTTP_RECONNECT = []
    return list(_HTTP_RECONNECT)


_X264 = {"has": None}


def ffmpeg_has_x264():
    """Transcode escalation is only honest if the bundled ffmpeg actually
    carries libx264 (imageio-ffmpeg builds usually do; ask once, cache)."""
    if _X264["has"] is not None:
        return _X264["has"]
    has = False
    ff = FFMPEG or None
    if not ff:
        try:
            ff = find_ffmpeg()
        except Exception:
            ff = None
    if ff:
        try:
            out = subprocess.run([ff, "-hide_banner", "-encoders"],
                                 capture_output=True, timeout=15,
                                 creationflags=getattr(subprocess,
                                                       "CREATE_NO_WINDOW", 0))
            has = b"libx264" in (out.stdout or b"")
        except Exception:
            has = False
    _X264["has"] = has
    return has


_BWDIF = {"has": None}


def ffmpeg_has_bwdif():
    """R60: the deinterlacer an interlaced head-end feed needs. bwdif is the
    same algorithm family as yadif but measurably cheaper per frame, which
    matters on the box that already spends 171% of 400% CPU on a transcode;
    it has shipped in ffmpeg since 3.0, but 'since' is not 'every build the
    field carries', so ask once and cache, exactly like ffmpeg_has_x264().
    A build without it falls back to yadif, never to no deinterlacer."""
    if _BWDIF["has"] is not None:
        return _BWDIF["has"]
    has = False
    ff = FFMPEG or None
    if not ff:
        try:
            ff = find_ffmpeg()
        except Exception:
            ff = None
    if ff:
        try:
            out = subprocess.run([ff, "-hide_banner", "-filters"],
                                 capture_output=True, timeout=15,
                                 creationflags=getattr(subprocess,
                                                       "CREATE_NO_WINDOW", 0))
            for line in (out.stdout or b"").splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[1] == b"bwdif" \
                        and parts[2].startswith(b"V->V"):
                    has = True
                    break
        except Exception:
            has = False
    _BWDIF["has"] = has
    return has


# R60 (field photos 2026-12-08, GEM Classic/Life/Film/Fit HD + Persiana
# Sport 39): the pictures the resident sent are interlace COMBING - static
# areas clean, moving edges doubled with horizontal teeth one field line
# apart. ffmpeg's own stream banner carries the field order in the pixel-
# format parenthesis, on the very line _drain() already parses:
#   Stream #0:0[0x100]: Video: h264 (High), yuv420p(tv, bt709, top first),
#   1920x1080 [SAR 1:1 DAR 16:9], 25 fps, 25 tbr, 90k tbn
# so interlaced costs no second probe (the same banner that decides MSE
# safety decides this). A copied interlaced stream reaches Edge's MSE as
# interlaced frames and the browser displays them combed - it does not
# deinterlace - which is also how a field-coded (PAFF) channel can die
# outright instead of combing (GEM Rubix/Entertainment, Persiana Irania).
# Measured spellings on ffmpeg 9 (vendor/ffmpeg9, -flags +ildct+ilme
# fixture): "(tv, bottom coded first (swapped))" on the encode side and
# "(top first)" / "(bottom first)" on decoded feeds; progressive feeds say
# "(progressive)" or "(tv, bt709, progressive)". One regex for all four
# interlaced spellings, verified against both in test_r60_interlace.py.
INTERLACED_RE = re.compile(
    r"\b(top|bottom)\s+(?:coded\s+)?first\s*(?:\(swapped\))?\s*\)", re.I)
PROGRESSIVE_RE = re.compile(r"\bprogressive\s*\)", re.I)


# Codec banners MSE can never play from a copied TS.
#
# H2 (round 44): the comment that used to sit here claimed the banner carries
# "codec name + profile but NO pix_fmt", and the yuv* patterns were deleted as
# dead code on that basis. The premise is wrong. _drain() passes _maybe_escalate()
# the WHOLE stderr line, and ffmpeg prints the pixel format after the first
# comma on that same line:
#   Stream #0:0[0x100]: Video: h264 (High 4:4:4 Predictive) ([27][0][0][0] /
#   0x001B), yuv444p(progressive), 640x360 [SAR 1:1 DAR 16:9], 25 fps, ...
# Only the piece captured into self.codec (up to that comma) lacks the pix_fmt.
# So both markers are matched: profile names AND pixel formats. Matching the
# pixel format is the stronger test, because MSE decodes 8-bit 4:2:0 only - an
# encoder that labels a 4:4:4 stream with a profile name we did not enumerate
# is still caught.
#
# H1 (round 44): "High 4:4:4 Predictive" was missing from this list entirely.
# It is not MSE-decodable, so such a source was copied into HLS and the browser
# died with MEDIA_ERR_DECODE (error 3) while _maybe_escalate stayed silent -
# the one failure the escalation exists to prevent. Reproduced against the real
# ffmpeg with tools/mock_media/test.ts, which is yuv444p/High 4:4:4 Predictive.
# yuvj420p is deliberately NOT listed: it is 8-bit 4:2:0 full range and plays.
BAD_VIDEO_RE = re.compile(
    r"hevc|h265|mpeg2video|mpeg1video|vc1|wmv\d|msmpeg4|mpeg4|"
    r"High 10|Hi422|Hi444|4:2:2|4:4:4|"
    r"yuv422p|yuv444p|yuv420p1[02]le|yuv422p1[02]le|yuv444p1[02]le", re.I)
# P2 (round 46): ffmpeg asks for an 8 MB UDP receive buffer and the OS may grant
# far less - on Windows the ceiling is a system-wide limit (AFD /
# MaxUserUdpBuff), not a per-process one, and it is granted silently. This line
# is the difference between "the cable is weak" and "this machine cannot cushion
# an HD burst at all": an HD feed overruns a 425 KB socket and drops packets
# while a lower-bitrate news channel on the SAME cable plays fine - which is
# exactly the field report ("news channels are good, HD drops out"). Parsed and
# surfaced rather than left in the log tail, so the resident can be told which
# of the two they are looking at.
RCVBUF_RE = re.compile(
    r"attempted to set receive buffer to size (\d+)"
    r" but it only ended up set as (\d+)", re.I)

# R58 (external review of the field capture FIELDDIAG-20261207-212911): the
# TV3 HD feed is HEVC Main10 1080p50 and the field PC decodes it at
# speed=0.8x with NOTHING else running - the kernel then drops UDP datagrams
# (Receive Errors +91 in 90 s) because ffmpeg only reads the socket once the
# previous frame is finished. The bundled Windows ffmpeg has no pthread
# (probe.txt: "'circular_buffer_size' option ... not supported on this
# build"), so -fifo_size/-overrun_nonfatal are inert there and overruns/
# continuity_errors stayed 0 while the picture greyed out: the damage shows
# up as corrupt NALs ("PPS id out of range", "Could not find ref with POC")
# instead. A transcode preset that is right for a strong PC is therefore a
# self-inflicted packet loss on a weak one. Tiers: start with today's
# settings (yadif is kept ONLY there - IRIB 1080i sources exist and the
# probe cannot tell interlaced from progressive reliably), and step down
# while the measured encode speed stays under SPEED_FLOOR. Tier 1 halves the
# output frame rate and drops the deinterlacer (a progressive 1080p50 feed
# pays yadif for nothing - the cap is applied by an `fps=` FILTER, never by
# the output `-r` option, see the R59 note in start()); tier 2 goes ultrafast.
# R60 corrects the parenthesised premise above: the banner DOES tell
# interlaced from progressive ("(top first)" vs "(progressive)"), so the
# deinterlacer is no longer a tier-0 guess - an interlaced source keeps a
# deinterlacer (bwdif, yadif only as the fallback) on EVERY tier, including
# the ones the governor steps down to. Tier 0 still carries yadif for the
# half-second before the banner arrives (a relaunch to drop it would cost
# the viewer a hiccup on every progressive channel); below tier 0 a
# progressive source pays for no deinterlacer at all.
# The step is announced in
# backend.log and via /api/streams so the resident is told the channel is
# heavier than this PC instead of watching grey blocks in silence.
TRANSCODE_TIERS = [
    {"name": "full", "preset": "veryfast", "fps": 0, "width": 1280,
     "yadif": True},
    {"name": "light", "preset": "superfast", "fps": 25, "width": 960,
     "yadif": False},
    {"name": "tiny", "preset": "ultrafast", "fps": 25, "width": 960,
     "yadif": False},
]
TRANSCODE_TIER_MAX = len(TRANSCODE_TIERS) - 1
SPEED_FLOOR = 0.97        # below this a LIVE transcode falls behind the feed
SPEED_LOW_SECS = 20       # ... for this long before one step down
SPEED_RE = re.compile(r"speed=\s*([0-9.]+)x")
# Corrupt-frame witnesses that ARE printed at the running loglevel (the
# existing continuity counter watches lines ffmpeg only prints at debug -
# the reviewer's "counters were blind" point). Each is counted per session
# and surfaced by /api/streams; these, not overruns, are what a Windows box
# with a pthread-less ffmpeg can report about a damaged feed.
CORRUPT_LINE_RES = (
    ("dropped", re.compile(r"dropped corrupted packet", re.I)),
    ("pes", re.compile(r"pes packet size mismatch", re.I)),
    ("ref", re.compile(r"could not find ref", re.I)),
    ("decode", re.compile(r"error while decoding", re.I)),
    ("pps", re.compile(r"pps id out of range|non-existing pps", re.I)),
    # R59 (field capture FIELDDIAG-20261208-193634): the muxer's own
    # timestamp complaint, in the wording the field's ffmpeg 4.2.x actually
    # prints - "Application provided invalid, non monotonically increasing
    # dts to muxer in stream 0: 1 >= 1", 736 times in one 30 s bench. The
    # older "Non-monotonous DTS in output stream" wording is matched too.
    # Neither used to be counted: `continuity` looked for "non-monotonous
    # dts", which the 4.2 text does not contain, so a recipe that emitted
    # colliding timestamps on every other frame still reported a clean
    # session. This is OUR witness, not the feed's, which is why it left
    # `continuity` and joined the corrupt table.
    ("dts", re.compile(r"non monotonically increasing dts|non-monotonous dts",
                       re.I)),
)
# R59: the hls muxer prints two "Opening '...' for writing" lines per 2 s
# segment. /api/streams exposes only the last 6 entries of the 40-line
# session ring, so on a healthy session the field capture came back with
# 6/6 lines of that chatter and ~5 s of history - a real warning would have
# been evicted before anyone could read it. The chatter is dropped here; the
# counters above still see every line.
HLS_OPEN_RE = re.compile(r"^\[hls @ [^\]]+\] Opening '.*' for writing\s*$")


def udp_in_errors():
    """R58: cumulative UDP InErrors for the whole box (kernel-level socket
    drops - what a consumer that reads too slowly produces), or None where
    iphlpapi is unavailable. Read through ctypes, no subprocess, no cost to
    the /api/streams poll loop. The field capture showed NIC discards/errs 0
    while this counter moved 91 in 90 s: the split between "the cable drops"
    and "WE drop" lives in exactly this pair of numbers."""
    if os.name != "nt":
        return None
    try:
        import ctypes

        class _MIB_UDPSTATS(ctypes.Structure):
            _fields_ = [("dwInDatagrams", ctypes.c_uint32),
                        ("dwNoPorts", ctypes.c_uint32),
                        ("dwInErrors", ctypes.c_uint32),
                        ("dwOutDatagrams", ctypes.c_uint32),
                        ("dwNumAddrs", ctypes.c_uint32)]

        st = _MIB_UDPSTATS()
        if ctypes.windll.iphlpapi.GetUdpStatistics(ctypes.byref(st)) == 0:
            return int(st.dwInErrors)
    except Exception:
        pass
    return None

STALL_SECS_MC = 25
# Field 2026-11-30: on this head-end a multicast group starts flowing only
# ~45-60 s AFTER the first IGMP join (switch/head-end group activation). The
# 25 s watchdog killed and re-joined ffmpeg twice - reaching the error page
# exactly when the group went warm, which is why VLC and "retry" then played
# at once. The FIRST join therefore gets a long grace; a session that already
# delivered media keeps the short mid-stream leash.
MC_FIRST_GRACE = 75
# P2 (round 46) - field report: "the IRIB bouquet is good but the HD channels
# drop out". The resident's own diagnosis (a weak cable) is plausible and is not
# contradicted here; this is about what OUR code does when it happens. The
# mid-stream leash for multicast used to be STALL_SECS_MC=25: 25 s without a new
# segment and the watchdog killed ffmpeg, which drops the IGMP membership - and
# on this head-end a dropped group goes COLD again, so recovering it costs
# another ~45-60 s. A transient cable glitch was therefore turned into a
# permanent outage by the very watchdog meant to report it. Holding the join
# through a longer silence gives the feed the chance to resume on its own, which
# is what a weak cable actually needs. The page still reacts at 15 s (its own
# stall watchdog) with an honest message and the VLC option, so the resident is
# not left staring at a frozen frame in silence while we wait.
MC_RESUME_GRACE = 60


def find_ffmpeg():
    global FFMPEG
    if FFMPEG:
        return FFMPEG
    cands = []
    env = os.environ.get("IPTV_FFMPEG")
    if env:
        cands.append(env)
    cands.append(os.path.join(FF_DIR, "ffmpeg.exe"))
    cands.append(os.path.join(FF_DIR, "ffmpeg"))
    tools = os.path.join(os.path.dirname(HERE), "tools")
    cands.append(os.path.join(tools, "ffmpeg.exe"))
    cands.append(os.path.join(tools, "ffmpeg"))
    for r in _reuse_roots():
        cands.append(os.path.join(r, "tools", "ffmpeg.exe"))
    cands.append("ffmpeg")
    cands.append("ffmpeg.exe")
    for c in cands:
        try:
            if os.path.sep in c or c in ("ffmpeg", "ffmpeg.exe"):
                p = subprocess.run([c, "-version"], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=10)
                if p.returncode == 0:
                    FFMPEG = c
                    return c
        except Exception:
            continue
    return None


# --------------------------------------------------------------------------- #
# FFmpeg self-heal: the installer's PowerShell download can die on old TLS
# stacks or a blocked PyPI, and a building LAN is sometimes offline at install
# time but online later. Python's urllib speaks modern TLS, so the backend can
# fetch the same static Windows build (the ffmpeg.exe inside the imageio-ffmpeg
# wheel) into <install>\tools\ while the app runs, and the UI replays the
# channel the moment it lands.
# --------------------------------------------------------------------------- #
FFMPEG_FETCH = {"running": False, "done": False, "error": "", "path": "", "bytes": 0}
FFMPEG_PINNED = ("https://files.pythonhosted.org/packages/82/0c/a1d49f3dd268bbbd750b4986f8e271ad11f8e729a896070ea25f587b44da8/"
                 "imageio_ffmpeg-0.8.1-py3-none-win_amd64.whl")


def ffmpeg_fetch_enabled():
    return os.environ.get("IPTV_FFMPEG_FETCH", "1") not in ("0", "false", "no")


def ffmpeg_fetch_state():
    d = dict(FFMPEG_FETCH)
    d["enabled"] = ffmpeg_fetch_enabled()
    return d


def ensure_ffmpeg(reason=""):
    if not ffmpeg_fetch_enabled():
        FFMPEG_FETCH["error"] = "disabled (IPTV_FFMPEG_FETCH=0)"
        return ffmpeg_fetch_state()
    if FFMPEG_FETCH["running"] or FFMPEG_FETCH["done"] or find_ffmpeg():
        return ffmpeg_fetch_state()
    FFMPEG_FETCH["running"] = True
    threading.Thread(target=_ffmpeg_fetch_loop, args=(reason,), daemon=True,
                     name="ffmpeg-fetch").start()
    return ffmpeg_fetch_state()


def _ffmpeg_fetch_loop(reason):
    global FFMPEG
    tmp = ""
    try:
        CONNECTION.note("ffmpeg: self-heal download started (%s)" % reason)
        urls = []
        try:
            data, _ct, _st = http_get("https://pypi.org/pypi/imageio-ffmpeg/json", timeout=20)
            for u in json.loads(data.decode("utf-8", "replace")).get("urls", []):
                if "win_amd64.whl" in (u.get("filename") or ""):
                    urls.append(u.get("url"))
        except Exception as e:
            CONNECTION.note("ffmpeg: PyPI json failed: %r" % (e,))
        urls.append(FFMPEG_PINNED)
        os.makedirs(FF_DIR, exist_ok=True)
        tmp = os.path.join(FF_DIR, "ffmpeg-wheel.zip.tmp")
        last = None
        for u in urls:
            try:
                req = urllib.request.Request(u, headers={
                    "User-Agent": "PARDIK-SMART-IPTV-Win/%s" % APP_VERSION_NAME})
                with _NO_PROXY.open(req, timeout=300) as r, open(tmp, "wb") as f:
                    while True:
                        chunk = r.read(1 << 16)
                        if not chunk:
                            break
                        f.write(chunk)
                        FFMPEG_FETCH["bytes"] += len(chunk)
                last = None
                break
            except Exception as e:
                last = e
        if last is not None:
            raise last
        import zipfile as _zf
        with _zf.ZipFile(tmp) as z:
            member = next((n for n in z.namelist()
                           if n.lower().endswith(".exe") and "ffmpeg" in n.lower()), None)
            if not member:
                raise IOError("no ffmpeg exe inside the wheel")
            blob = z.read(member)
        dest = os.path.join(FF_DIR, "ffmpeg.exe")
        with open(dest, "wb") as f:
            f.write(blob)
        FFMPEG = None
        ok = bool(find_ffmpeg())
        FFMPEG_FETCH.update(running=False, done=True, path=dest if ok else "",
                            error="" if ok else "extracted but -version failed")
        CONNECTION.note("ffmpeg: installed to %s (ok=%s, %d bytes)"
                        % (dest, ok, FFMPEG_FETCH["bytes"]))
    except Exception as e:
        FFMPEG_FETCH.update(running=False, done=False, error=str(e))
        CONNECTION.note("ffmpeg: self-heal failed: %r" % (e,))
    finally:
        try:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


VLC_DIR = os.path.join(FF_DIR, "vlc")
VLC_PINNED = "https://get.videolan.org/vlc/3.0.21/win64/vlc-3.0.21-win64.zip"
VLC_FETCH = {"running": False, "done": False, "bytes": 0, "error": None, "path": ""}


def vlc_fetch_enabled():
    return os.environ.get("IPTV_VLC_FETCH", "1") not in ("0", "false", "no")


def vlc_fetch_state():
    d = dict(VLC_FETCH)
    d["enabled"] = vlc_fetch_enabled()
    return d


def ensure_vlc(reason=""):
    """A head-end stream the browser's MSE cannot decode (H.265 being the
    usual suspect on Windows) still plays through VLC, exactly like the APK's
    LivePlayerActivity.playWithVlc(). Where VLC is absent - most hotel rooms -
    fetch the portable VideoLAN zip and unpack it under tools\\vlc, no admin
    rights and no installer required."""
    if not vlc_fetch_enabled():
        VLC_FETCH["error"] = "disabled (IPTV_VLC_FETCH=0)"
        return vlc_fetch_state()
    if VLC_FETCH["running"] or VLC_FETCH["done"] or find_vlc():
        return vlc_fetch_state()
    VLC_FETCH["running"] = True
    threading.Thread(target=_vlc_fetch_loop, args=(reason,), daemon=True,
                     name="vlc-fetch").start()
    return vlc_fetch_state()


def _vlc_fetch_loop(reason):
    tmp = ""
    try:
        CONNECTION.note("vlc: self-heal download started (%s)" % reason)
        urls = []
        try:
            data, _ct, _st = http_get("https://get.videolan.org/vlc/last/win64/",
                                      timeout=20)
            page = data.decode("utf-8", "replace")
            names = sorted(set(re.findall(r'href="(vlc-[\d.]+-win64\.zip)"', page)))
            if names:
                urls.append("https://get.videolan.org/vlc/last/win64/" + names[-1])
        except Exception as e:
            CONNECTION.note("vlc: listing failed: %r" % (e,))
        urls.append(VLC_PINNED)
        os.makedirs(FF_DIR, exist_ok=True)
        tmp = os.path.join(FF_DIR, "vlc-portable.zip.tmp")
        last = None
        for u in urls:
            try:
                req = urllib.request.Request(u, headers={
                    "User-Agent": "PARDIK-SMART-IPTV-Win/%s" % APP_VERSION_NAME})
                with _NO_PROXY.open(req, timeout=600) as r, open(tmp, "wb") as f:
                    while True:
                        chunk = r.read(1 << 16)
                        if not chunk:
                            break
                        f.write(chunk)
                        VLC_FETCH["bytes"] += len(chunk)
                last = None
                break
            except Exception as e:
                last = e
        if last is not None:
            raise last
        import zipfile as _zf
        dest_dir = VLC_DIR
        with _zf.ZipFile(tmp) as z:
            z.extractall(dest_dir)
        exe = ""
        for root, _dirs, files in os.walk(dest_dir):
            if "vlc.exe" in files:
                exe = os.path.join(root, "vlc.exe")
                break
        if not exe:
            raise IOError("no vlc.exe inside the portable zip")
        ok = bool(find_vlc())
        VLC_FETCH.update(running=False, done=True, path=exe if ok else "",
                         error="" if ok else "extracted but not discoverable")
        CONNECTION.note("vlc: portable unpacked to %s (ok=%s, %d bytes)"
                        % (exe, ok, VLC_FETCH["bytes"]))
    except Exception as e:
        VLC_FETCH.update(running=False, done=False, error=str(e))
        CONNECTION.note("vlc: self-heal failed: %r" % (e,))
    finally:
        try:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass


def udp_bind_url(url):
    """Pin a udp:// multicast input to this machine's LAN interface.

    Windows joins a multicast group on the *default* interface; with a VPN
    adapter installed that can be the tunnel, and then the building's
    multicast never arrives (VLC shows its cone, ffmpeg reads zero bytes).
    ffmpeg's udp protocol accepts ?localaddr= to choose the membership
    interface, so hand it the wired LAN address we already know."""
    # R51-14 (found while verifying R51-12): the field head-end sends the
    # single-slash form "udp:/@224.3.0.3:10003" - the reason norm_media_url()
    # exists. This gate tested the RAW string, so that channel was not pinned to
    # the probe-proven interface at all: it returned early and ffmpeg joined on
    # the default interface, which on a box with a VPN adapter is the tunnel and
    # the multicast never arrives (this function's own docstring). Normalising
    # first is a no-op for every two-slash URL.
    #
    # MEASURED before trusting it (ffmpeg 9.0.2, -loglevel debug; the sandbox
    # has no multicast, so every variant ends in "Input/output error" - the
    # question was which ones REACH the udp protocol at all, and whether
    # appending ?localaddr= to a url that already carries the "@" userinfo form
    # is accepted):
    #   udp:/@224.3.0.3:10003                      -> [udp @] "end receive buffer
    #                                                  size reported is 425984"
    #   udp://@224.3.0.3:10003                     -> identical
    #   udp://@224.3.0.3:10003?localaddr=127.0.0.1 -> identical (THE NEW CASE)
    #   udp://224.3.0.3:10003?localaddr=127.0.0.1  -> identical (the field's form)
    #   udp://224.3.0.3:10003?localaddr=999.1.1.1  -> DIFFERENT: no [udp @] line
    #     at all, i.e. an unusable localaddr dies before the socket is opened.
    # So the option really is read, and pinning the "@" spelling behaves exactly
    # like pinning the plain one: this fix cannot cost that channel its picture.
    # norm_media_url() deliberately keeps the "@" - it only rewrites the
    # scheme's slashes, and the "@" is ffmpeg's own "join with no local address
    # preference" spelling, not something to strip.
    url = norm_media_url(url or "")
    if not url or not url.startswith(("udp://", "rtp://")):
        return url
    lip = MULTICAST.get("iface") or ""
    if not lip or lip.startswith("169.254.") or "localaddr=" in url:
        # field 2026-11-30: until the probe has PROVEN a flowing interface,
        # join UNPINNED - exactly what VLC does, and VLC played the group our
        # ffmpeg starved on while pinned to NETWORK ip (the blind wired
        # adapter of the two-NIC field box). Pin only what the probe proved.
        return url
    return url + ("&" if "?" in url else "?") + "localaddr=" + lip


MULTICAST = {"url": "", "bytes": -1, "at": 0.0, "error": "", "mode": "",
           "groups": [], "iface": "", "tried": []}
# P3 (round 46): "ever" survives the per-probe overwrite of "bytes" and answers
# one question the start-up path needs: does THIS machine have a working
# multicast path at all? If it does, a silent group is most likely a COLD one
# (this head-end warms a group ~45-60 s after the first IGMP join) and the
# first join deserves the full grace. If nothing has ever flowed here, waiting
# 75 s for a path that does not exist is just a slow lie, so the session fails
# honestly after the short socket timeout instead.
# R53: a box that has EVER received multicast keeps the patient first join
# across reboots. settings.json is the only disk this process owns, and the
# external review of 0a4f115 measured why it matters: at night every group is
# cold, the boot probe sees zero, and without history the first ffmpeg of the
# evening gets the 20 s fail-fast fuse while warm-up takes 45-60 s - the box
# spends its restart budget dying before the group goes warm, every evening.
MULTICAST["ever"] = bool(SETTINGS.get("multicast_ever_seen", False))


def mark_multicast_ever():
    """R53: record "this machine does receive multicast" in memory AND on disk.

    The in-memory flag decides the first-join fuse; the settings key survives
    the reboot that would otherwise forget an evening of good picture.
    Settings.set() saves, and the get() guard keeps every later flip (probe
    thread, check() thread) from rewriting the file again - one write per box
    lifetime, from whichever thread sees the first byte."""
    MULTICAST["ever"] = True
    if not SETTINGS.get("multicast_ever_seen", False):
        SETTINGS.set("multicast_ever_seen", True)
# udp group urls seen in channel lists / play sessions; the per-session probe
# joins two of them as neighbours so "THIS group is dead" can be told apart
# from "the whole network is blind" (field 2026-11-30, GEM SPORT 2 HD).
MC_SEEN = []

MC_URL_RE = re.compile(r"(?:udp|rtp)://@?([^:/?@]+):(\d+)", re.I)


def mc_url_key(url):
    """(group, port) for a udp/rtp url, else None - the only safe way to compare
    two multicast urls.

    The field sends both `udp://224.3.0.3:10003` and `udp://@224.3.0.3:10003`,
    and norm_media_url() only rewrites the single-slash `udp:/@...` shape, so a
    raw string comparison can silently fail to match a channel against its own
    probe result. _multicast_probe() already parses with this pattern; using the
    same one here keeps the watchdog and the probe in agreement (external review
    item ب‑۲, round 50).
    """
    m = MC_URL_RE.match((url or "").strip())
    return (m.group(1).lower(), int(m.group(2))) if m else None

# Field capture 23:08: the launcher's one-shot UAC never fired because port
# 8787 was already held by the self-updated INSTALLED copy serving from its
# own folder - the new folder's launch.ps1 never ran at all. So firewall
# registration now lives in the BACKEND: whichever copy serves can raise the
# consent prompt (overlay button, plus one auto-ask after a blind probe), and
# /api/fw_state names the serving root so "which copy am I even running?"
# answers itself instead of eating another field evening.
FW = {"asked": False, "proc": None}

# mscore on-demand transmit handshake (PART 1, field round 2026-11-29):
# one record of the latest handshake so diagnose and the player overlay can
# show what the head-end answered, poll by poll.
MSCORE = {"name": "", "start_ready": None, "polls": 0, "ready": None,
          "raw": None, "error": None, "at": 0.0}


def mscore_call(which, name):
    """which in ("start", "status"): ONE request, no blocking loop."""
    rec = {"ready": False, "raw": None, "error": None}
    # B1 (round 39): StyleOneTvLiveFragment.playTV():254 and
    # LivePlayerActivity:597 run the transmit handshake ONLY when
    # isTrafficSaveMode() && getProtocol().equals("mscore"). A head-end that
    # publishes trafficSaveMode=false transmits continuously, so the POST and
    # its polls are pure latency - skip them and report why.
    ss = CONNECTION.state().get("server_settings") or {}
    tsm = ss.get("trafficSaveMode")
    if tsm is not None and str(tsm).strip().lower() not in ("1", "true", "yes"):
        rec["ready"] = True
        rec["error"] = ("skipped: head-end trafficSaveMode=%r (APK only "
                        "handshakes in traffic-save mode)" % (tsm,))
        MSCORE.update(name=name, start_ready=True, polls=0, ready=True,
                      raw=None, error=rec["error"], at=time.time(),
                      no_route=False)
        CONNECTION.note("mscore %s name=%r skipped (trafficSaveMode=%r)"
                        % (which, name, tsm))
        return rec
    if MSCORE.get("no_route"):
        # field 2026-11-30: every channel of the field night got HTTP 404 on
        # GetLiveStart - this head-end has no such route at all. One proof is
        # enough: later zaps skip the useless request entirely (the overlay
        # still shows the cached verdict).
        rec["error"] = "route-missing (head-end 404, cached)"
    else:
        try:
            raw = (API.get_live_start(name) if which == "start"
                   else API.get_live_status(name))
            rec["raw"] = raw
            # B2 (round 39): bean/TransmitTvResulrBean declares
            # `private int ready = 1;`, so Gson leaves an ABSENT or unparseable
            # field at 1 and the APK plays immediately. Failing closed here
            # turned a head-end that answers {} into ten 2 s polls per zap.
            try:
                v = raw.get("ready") if isinstance(raw, dict) else None
                rec["ready"] = int(1 if v is None else v) != 0
            except Exception:
                rec["ready"] = True
        except Exception as e:
            rec["error"] = str(e)
            if " 404" in str(e) or " 405" in str(e):
                MSCORE["no_route"] = True
    now = time.time()
    if which == "start" or MSCORE.get("name") != name:
        MSCORE.update(name=name, start_ready=None, polls=0, ready=None,
                      raw=None, error=None, at=now)
    if which == "start":
        MSCORE["start_ready"] = rec["ready"]
    else:
        MSCORE["polls"] = int(MSCORE.get("polls") or 0) + 1
    MSCORE["ready"] = rec["ready"]
    MSCORE["raw"] = rec["raw"]
    # field 2026-11-28: the head-end may not know the route at all (4XX page);
    # the overlay and /api/diagnose must show that apart from a clean ready:0
    MSCORE["error"] = rec["error"]
    MSCORE["at"] = now
    CONNECTION.note("mscore %s name=%r ready=%s raw=%s err=%s"
                    % (which, name, rec["ready"], str(rec["raw"])[:120],
                       rec["error"]))
    return rec


def fw_marker_path():
    return os.path.normpath(os.path.join(HERE, "..", "install", "fw_rules.ok"))


def fw_root():
    return os.path.normpath(os.path.join(HERE, ".."))


def fw_marker_present():
    try:
        return os.path.exists(fw_marker_path())
    except Exception:
        return False


def fw_state():
    root = fw_root()
    return {"marker": fw_marker_present(), "root": root,
            "installed_copy": "appdata" in root.lower(),
            "pending": FW.get("proc") is not None and FW["proc"].poll() is None}


def fw_spawn_uac():
    """Raise the multicast-firewall consent prompt from the backend itself."""
    bat = os.path.normpath(os.path.join(HERE, "..", "install",
                                         "allow_multicast.bat"))
    if not os.path.exists(bat):
        return {"state": "error", "error": "allow_multicast.bat missing"}
    if fw_marker_present():
        return {"state": "marker"}
    if FW.get("proc") is not None and FW["proc"].poll() is None:
        return {"state": "pending"}
    try:
        FW["proc"] = subprocess.Popen(
            ["powershell", "-NoProfile", "-Command",
             "Start-Process -FilePath '%s' -ArgumentList 'auto' -Verb RunAs "
             "-Wait" % bat],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        FW["asked"] = True
        append_log("FW UAC consent requested from backend (root=%s)" % fw_root())
        return {"state": "asked"}
    except Exception as e:
        return {"state": "error", "error": str(e)}

# Field capture 2026-11-23: media_ports said "554:drop 8060:open 8080:drop".
# 8060 is the vendor's timeshift/HLS port (the APK's own debug literal is a
# hard-coded test HLS url on :8060) and it is the ONE media-adjacent port
# this PC reaches. If the head-end serves live-as-timeshift HLS there, a
# Windows client can play WITHOUT any VLAN/registration change - so discover
# the url template empirically and, once found, inject it as each channel's
# hlsUrl (the picker prefers hls, hls.js plays it natively).
TIMESHIFT = {"tmpl": "", "at": 0.0, "root": "", "hits": [], "base": ""}
TS_PATH_CANDIDATES = (
    "msrec/{n}.m3u8", "msrec/{n}/index.m3u8", "msrec/{n}/now.m3u8",
    "hls/{n}.m3u8", "live/{n}.m3u8", "{n}.m3u8",
)


def timeshift_base():
    """The live-as-timeshift root the probe actually uses, as a single source of
    truth. H5 (round 44): the diagnose hint used to hardcode
    "http://10.21.0.10:8060/" while probe_timeshift_background() resolved the
    host from server_settings.timeshiftServerIp (falling back to
    SETTINGS.server_ip) and the port from timeshiftServerPort (falling back to
    8060). On any install whose head-end is not the factory default the hint
    therefore sent the user to a DIFFERENT machine than the one that had just
    been probed. RecPlayerActivity.playRecProg:307 is the APK authority for the
    timeshiftServer* precedence: http://{timeshiftServerIp}:{timeshiftServerPort}/{url}.
    Returns "" when no host is known yet (nothing has been probed and the
    handshake produced no settings), so callers can say "not probed". """
    st = CONNECTION.state().get("server_settings") or {}
    ip = str(st.get("timeshiftServerIp") or SETTINGS.get("server_ip") or "").strip()
    if not ip:
        return ""
    try:
        port = int(st.get("timeshiftServerPort") or 8060)
    except Exception:
        port = 8060
    return "http://%s:%d/" % (ip, port)


def probe_timeshift_background():
    def run():
        try:
            TIMESHIFT["at"] = time.time()
            base = timeshift_base()
            if not base:
                return
            TIMESHIFT["base"] = base
            try:
                # external review item ج‑۱: direct, like every other fetch here
                with _NO_PROXY.open(base, timeout=2) as r:
                    TIMESHIFT["root"] = "/ -> HTTP %s %r" % (
                        r.status, r.read(24))
            except Exception as e:
                TIMESHIFT["root"] = "/ -> %s" % (e.__class__.__name__)
            for n in (1, 2):
                for cand in TS_PATH_CANDIDATES:
                    u = base + cand.replace("{n}", str(n))
                    try:
                        # external review item ج‑۱: direct, like every other
                        # fetch here - a timeshift server is always on the LAN
                        with _NO_PROXY.open(u, timeout=2) as r:
                            body = r.read(256)
                            ct = (r.headers.get("Content-Type") or "").lower()
                        if (body[:7] == b"#EXTM3U" or body[:1] == b"\x47"
                                or "mpegurl" in ct):
                            TIMESHIFT["tmpl"] = base + cand
                            TIMESHIFT["hits"].append(
                                "n=%s %s -> HTTP %s %dB"
                                % (n, cand, r.status, len(body)))
                            append_log("TIMESHIFT HLS template found: %s"
                                       % TIMESHIFT["tmpl"])
                            return
                    except Exception:
                        continue
            append_log("TIMESHIFT probe: no HLS template on %s (%s)"
                       % (base, TIMESHIFT["root"]))
        except Exception as e:
            TIMESHIFT["root"] = (TIMESHIFT["root"] + " | err %r" % (e,))[:160]
    threading.Thread(target=run, daemon=True, name="ts-probe").start()


def schedule_multicast_probe(chans, force=False):
    # 23:08 capture: VLC went dark on ONE channel while PRESS TV had played
    # an hour earlier - "is the channel dead or are we blind?" must be
    # answerable in-app, so the probe visits up to three distinct groups.
    urls = []
    for c in chans or []:
        u = (c.get("url") or "") if isinstance(c, dict) else ""
        if u.startswith(("udp://", "rtp://")) and u not in urls:
            urls.append(u)
        if len(urls) >= 3:
            break
    if not urls:
        return
    for u in urls:
        if u not in MC_SEEN:
            MC_SEEN.append(u)
    del MC_SEEN[:-12]
    url = urls[0]
    now = time.time()
    if not force and MULTICAST["url"] == url and now - MULTICAST["at"] < 120:
        return
    MULTICAST["url"] = url

    def run():
        groups = []
        for u in urls:
            got, err = _multicast_probe(u)
            groups.append({"url": u, "bytes": got, "error": err,
                           "mode": MULTICAST.get("mode") or ""})
        got, err = groups[0]["bytes"], groups[0]["error"]
        MULTICAST.update(bytes=got, at=time.time(), error=err, groups=groups,
                         mode=groups[0].get("mode") or "")
        flowed = sum(1 for g in groups if g["bytes"] > 0)
        if flowed:
            # P3 (round 46): a durable fact about this machine, not a result for
            # this probe - MULTICAST["bytes"] is overwritten every time, and the
            # start-up path needs to know whether a silent group is probably
            # COLD (path works, head-end has not started transmitting) or
            # probably IMPOSSIBLE (nothing has ever arrived on any group).
            # R53: and now durable across the reboot too, via settings.json.
            mark_multicast_ever()
        append_log("MULTICAST %s bytes=%d %s | groups %d/%d flowed"
                   % (url, got, err, flowed, len(groups)))
        CONNECTION.note("multicast probe %s -> %d bytes %s (%d/%d groups)"
                        % (url, got, err, flowed, len(groups)))
        # the launcher's UAC may never fire (another copy serves the port),
        # so the backend raises the consent prompt itself, once per session,
        # the first time a blind probe meets an unregistered folder
        if flowed == 0 and not fw_marker_present() and not FW["asked"]:
            FW["asked"] = True
            append_log("FW auto-UAC after blind probe: %s"
                       % fw_spawn_uac().get("state"))
    threading.Thread(target=run, daemon=True, name="mc-probe").start()


IFACES = {"list": [], "at": 0.0}


def mcast_ifaces():
    """Every plausible join interface, detected IP first.

    2026-11-27 field night: VLC (pinned like us) received the sports channel
    while python counted 0 bytes on THREE groups with the firewall port rule
    present - the one variable left is WHICH adapter the membership lands on
    (the taskbar VPN badge is on in every capture). So the probe now walks
    every IPv4 the machine owns plus the default join, and reports the
    winner so ffmpeg/VLC can pin to the interface that actually flows."""
    now = time.time()
    if IFACES["list"] and now - IFACES["at"] < 300:
        return IFACES["list"]
    ips = []

    def add(ip):
        ip = (ip or "").strip()
        if ip and not ip.startswith(("127.", "169.254.")) and ip not in ips:
            ips.append(ip)
    add(NETWORK.get("ip") or "")
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-NetIPAddress -AddressFamily IPv4).IPAddress"],
            capture_output=True, timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for line in (out.stdout or b"").decode("utf-8", "ignore").splitlines():
            add(line)
    except Exception:
        pass
    if len(ips) < 2:
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None):
                try:
                    add(info[4][0])
                except Exception:
                    pass
        except Exception:
            pass
    if not ips:
        ips = ["0.0.0.0"]
    IFACES.update(list=ips, at=now)
    return ips


FWLIVE = {"at": 0.0, "ok": None, "detail": ""}


def fw_live_rules():
    """Ask WINDOWS itself whether the multicast rules exist and are enabled -
    the marker file only says the bat ran once; rules can be removed later by
    policy/AV, and a ghost folder can hold a marker of its own."""
    now = time.time()
    if FWLIVE["ok"] is not None and now - FWLIVE["at"] < 120:
        return FWLIVE["ok"], FWLIVE["detail"]
    if os.name != "nt":
        FWLIVE.update(at=now, ok=True, detail="n/a (not windows)")
        return True, "n/a"
    ok, detail = False, ""
    try:
        out = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule",
             "name=PARDIK IPTV udp multicast 10000-10999"],
            capture_output=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        txt = (out.stdout or b"").decode("utf-8", "ignore")
        if "Yes" in txt or "Enabled" in txt:
            ok = "Enabled:              Yes" in txt or "Yes" in txt
            detail = "rule present"
        else:
            detail = "rule missing"
    except Exception as e:
        detail = "query failed: %s" % e
    FWLIVE.update(at=now, ok=ok, detail=detail)
    return ok, detail


def _multicast_probe(url, secs=3.0):
    """Join the group like a player would and count bytes for `secs`.

    Two bind styles: the field proof of 2026-11-23 (bundled VLC played the
    live channel while our socket counted 0 bytes) means some Windows
    stacks deliver multicast only to sockets bound to the GROUP address -
    which is what VLC does. So a blind first pass earns a group-bind second
    chance, and the winning mode is reported for the diagnosis."""
    m = re.match(r"(?:udp|rtp)://@?([^:/?@]+):(\d+)", url or "")
    if not m:
        return 0, "bad url"
    grp, port = m.group(1), int(m.group(2))
    ifaces = list(mcast_ifaces())
    if "0.0.0.0" not in ifaces:
        ifaces.append("0.0.0.0")

    def attempt(bind_addr, iface, secs):
        sk = None
        try:
            sk = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sk.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sk.bind((bind_addr, port))
            sk.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                          socket.inet_aton(grp) + socket.inet_aton(iface))
            sk.settimeout(secs)
            got = 0
            while got < 3000000:
                try:
                    b = sk.recv(65536)
                except socket.timeout:
                    break
                if not b:
                    break
                got += len(b)
            return got, ""
        except Exception as e:
            return 0, str(e)
        finally:
            try:
                if sk:
                    sk.close()
            except Exception:
                pass

    got, err, win, mode = 0, "", "", "none"
    for iface in ifaces:
        g, e = attempt("", iface, secs)
        if g:
            got, err, win, mode = g, "", iface, "any-bind"
            break
        err = err or e
    if not got:
        g2, e2 = attempt(grp, ifaces[0], secs)
        if g2:
            got, err, win, mode = g2, "", ifaces[0], "group-bind"
        else:
            err = err or e2
    MULTICAST["mode"] = mode
    MULTICAST["iface"] = win
    MULTICAST["tried"] = ifaces
    return got, err


UPDATE_MANIFEST_URL = ("https://raw.githubusercontent.com/1362ali-alt/Tv/"
                       "arena/8d696e12-tv/dist/MANIFEST.json")
UPDATE = {"state": "idle", "error": None, "commit": "", "bytes": 0}


def update_check():
    """Is a newer build published? MANIFEST.json carries commit+sha256+url
    per flavour, so the app can update itself without any zip handling by
    the user - the round-trip that kept failing in the field."""
    if os.name != "nt":
        return {"available": False, "build": BUILD_STAMP, "reason": "not-windows"}
    try:
        data, _ct, _st = http_get(UPDATE_MANIFEST_URL, timeout=15)
        m = json.loads(data.decode("utf-8", "replace"))
    except Exception as e:
        return {"available": False, "build": BUILD_STAMP, "error": str(e)}
    key = "portable" if portable_root() else \
        (APP_MODE if APP_MODE in ("residential", "hotel") else "residential")
    e = m.get(key) or {}
    commit = e.get("commit") or ""
    return {"available": bool(commit) and commit != BUILD_STAMP,
            "build": BUILD_STAMP, "commit": commit, "size": e.get("size"),
            "sha256": e.get("sha256"), "url": e.get("url"),
            "state": UPDATE["state"], "error": UPDATE["error"]}


def update_apply():
    info = update_check()
    if not info.get("available") or UPDATE["state"] == "running":
        return info
    UPDATE.update(state="running", error=None, commit=info.get("commit") or "", bytes=0)
    threading.Thread(target=_update_loop, args=(info,), daemon=True,
                     name="self-update").start()
    return info


def _update_loop(info):
    """Download the sha-verified zip, stage it beside the install, then hand
    over to a detached swap script: stop us, replace the folder, relaunch."""
    tmp = ""
    try:
        dst = os.path.dirname(HERE)
        staging = dst + "-new"
        tmp = os.path.join(os.environ.get("TEMP") or dst, "pardik-update.zip")
        req = urllib.request.Request(info["url"], headers={
            "User-Agent": "PARDIK-SMART-IPTV-Win/%s" % APP_VERSION_NAME})
        with _NO_PROXY.open(req, timeout=900) as r, open(tmp, "wb") as f:
            while True:
                chunk = r.read(1 << 16)
                if not chunk:
                    break
                f.write(chunk)
                UPDATE["bytes"] += len(chunk)
        blob = open(tmp, "rb").read()
        h = hashlib.sha256(blob).hexdigest()
        if h != info.get("sha256"):
            raise IOError("sha256 mismatch %s != %s" % (h, info.get("sha256")))
        import shutil
        import zipfile as _zf
        for d in (staging, staging + "-extract"):
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)
        with _zf.ZipFile(tmp) as z:
            z.extractall(staging + "-extract")
        inner = os.path.join(staging + "-extract", "PARDIK-SMART-IPTV")
        if os.path.isdir(inner):
            os.replace(inner, staging)
            shutil.rmtree(staging + "-extract", ignore_errors=True)
        else:
            os.replace(staging + "-extract", staging)
        bat = os.path.join(os.environ.get("TEMP") or dst, "pardik_swap.bat")
        with open(bat, "w", newline="\r\n") as f:
            f.write("@echo off\r\n")
            f.write("timeout /t 3 /nobreak >nul\r\n")
            f.write('powershell -NoProfile -ExecutionPolicy Bypass -File "%s" >nul 2>&1\r\n'
                    % os.path.join(staging, "install", "stop_old.ps1"))
            f.write('rmdir /s /q "%s"\r\n' % dst)
            f.write('move /y "%s" "%s" >nul\r\n' % (staging, dst))
            f.write('start "" "%s"\r\n' % os.path.join(dst, "PARDIK-SMART-IPTV.bat"))
            f.write('del "%~f0"\r\n')
        detached = getattr(subprocess, "DETACHED_PROCESS", 0) | \
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(["cmd", "/c", bat], creationflags=detached, close_fds=True)
        UPDATE.update(state="swapping")
        CONNECTION.note("self-update: swap scheduled for %s" % info.get("commit"))
        append_log("UPDATE swap scheduled %s" % info.get("commit"))
        time.sleep(1.5)
        os._exit(0)
    except Exception as e:
        UPDATE.update(state="error", error=str(e))
        CONNECTION.note("self-update failed: %r" % (e,))
        append_log("UPDATE failed %r" % (e,))


STALL_SECS = 12        # alive-but-no-media for this long = stalled source
# P4 (round 46): how long a RECORDED failure blocks a retry of the same source.
# Long enough that a page polling a genuinely dead group cannot respawn ffmpeg
# in a tight loop (the honest failure keeps surfacing immediately for this
# long), short enough that a resident who zaps away and back - or who waits out
# the 80 s playlist_for on a cold group - gets a real second attempt instead of
# the cached one.
ERROR_RETRY_SECS = 20
# R51-2 (external review, round 51): check() allows a session two automatic
# restarts and `restarts` was only ever cleared by constructing a NEW session,
# so a box left on one channel all evening spent the whole budget on two
# glitches hours apart - and the third, however transient, became a permanent
# error banner until somebody pressed retry. The budget exists for "this source
# is failing right now", not for "this source has ever failed", so it decays:
# RESTART_DECAY_SECS of media ACTUALLY flowing forgets the restarts. Requiring
# flowing media is what stops a dead source farming restarts forever - decay is
# only reachable while the picture is on.
RESTART_DECAY_SECS = 300
# R51-4 (external review, round 51): how many ffmpeg sessions may be ALIVE at
# once. Nothing stopped a session when the guest zapped; _reaper() only drops
# one 120 s after its last use, so an evening of channel-hopping left several
# ffmpegs each pulling its own multicast group - 8-15 Mbit/s per HD channel on
# an adapter that may be linked at 100 Mbit/s, plus a remux each on a hotel PC's
# CPU. start()'s own comment already says two ffmpegs on one group double the
# loss; five groups on one adapter is the same arithmetic, and it is a candidate
# cause of the very HD dropouts this round is about. Two keeps the channel being
# watched plus ONE warm spare, so a zap-back is still instant (on this head-end
# a dropped group goes cold for 45-60 s, so evicting is not free) and a third
# distinct source evicts the least recently used. Only ALIVE sessions count
# toward the cap: a finished VOD session must keep its segments on disk, which
# is _reaper()'s own rule and is not changed here.
MAX_LIVE_SESSIONS = 2
# P5 (round 46): when THIS process started. A session dir on disk outlives the
# process that wrote it, and that has to be detectable - see StreamSession.
PROCESS_START = time.time()


class StreamSession(object):
    """One ffmpeg -> HLS remux job."""

    def __init__(self, key, source, protocol, mode="copy", clean=False):
        self.key = key
        self.source = source
        # A6 (round 39): the web picker used to label a udp:// source "auto",
        # and `protocol` gates the multicast ffmpeg options in start(), the
        # live-session restart in StreamEngine.ensure() and the playlist waits.
        # A stale or wrong label therefore silently downgraded a multicast
        # session to unicast behaviour. The URL scheme is the FACT and the
        # label is only a hint, so derive the protocol from the source.
        # R51-14: normalise ONCE and derive every protocol decision from the
        # normalised form. The field's single-slash "udp:/@224.3.0.3:10003"
        # matched none of the tests below, so it kept the caller's label AND got
        # is_mc=False - which quietly removed the cold-group protections this
        # round exists to strengthen: socket_timeout_us() gave it 20 s instead of
        # MC_FIRST_GRACE, stall_grace() gave it the 12 s unicast leash instead of
        # 75 s, _restart() did not reset first_media, and playlist_for() waited
        # 15 s instead of 80 s. Same channel, two spellings, two behaviours.
        src = norm_media_url(source or "")
        if src.startswith(("udp://", "rtp://")):
            protocol = "udp"
        elif src.startswith("rtsp://"):
            protocol = "rtsp"
        elif re.match(r"https?://", src, re.I):
            # External review item ب‑۵ (round 50): the correction above is
            # one-directional, and the gap is the same outage M2 was written to
            # prevent, reached from the other side. A label of "udp"/"rtp"/"rtsp"
            # on an http source survives it, and start() then hands ffmpeg
            # -buffer_size/-fifo_size/-overrun_nonfatal/-timeout (or
            # -rtsp_transport) for an http input.
            # MEASURED, not assumed - a real TS (tools/mock_media/safe.ts) served
            # over http to ffmpeg 9.0.2, `-c copy -f mpegts /dev/null`:
            #   no extra options      -> exit 0 (clean)
            #   + the udp option set  -> exit 8, "Option buffer_size not found."
            #   + -rtsp_transport tcp -> exit 8, "Option rtsp_transport not found."
            #   + the http reconnect opts -> exit 0 (clean)
            # So a mislabel is a total failure to open the input: no picture, and
            # an error string no viewer can act on.
            # The page cannot produce this: beanSources() pairs every url with
            # classify(url) (`out.push([u, classify(u)])`), so proto always
            # agrees with src. /stream/play takes proto from the query string
            # though, so a hand-crafted request to this 127.0.0.1 listener can,
            # which is the same confused-deputy shape round 49 gated. classify()
            # returns hls/mpegts/http here, none of which select a udp or rtsp
            # option, so for any label the page can send this line is a no-op.
            protocol = classify(src)
        self.protocol = protocol
        self.mode = mode if mode in ("copy", "transcode") else "copy"
        self.escalated = False
        self.is_mc = src.startswith(("udp://", "rtp://"))
        # multicast joins (IGMP + head-end transmit start) are slower than
        # any unicast hop: give them a longer stall leash
        self.stall_secs = STALL_SECS_MC if self.is_mc else STALL_SECS
        self.dir = os.path.join(data_dir(), "hls", key)
        self.playlist = os.path.join(self.dir, "index.m3u8")
        # P5 (round 46): playlist_for() stops waiting the moment index.m3u8
        # EXISTS, and a session dir survives the process that wrote it - so
        # after a restart the first request for a previously watched channel was
        # served the PREVIOUS run's playlist without waiting for ffmpeg at all.
        # Measured, not inferred: dir 155d10c94a1de5fb held a playlist 478 s
        # older than the serving process and answered in 0.02 s. hls.js then
        # requests segments delete_segments removed long ago, 404s, and the page
        # walks its error ladder - one more way a VLC window appeared "for no
        # reason" and one more way a channel that works looked broken. Purge a
        # dir this process did not write. The in-process cases are untouched: a
        # watchdog live restart and the reaper's kept VOD sessions reuse the
        # session OBJECT, so they never construct one over a dir they own.
        inherited = False
        try:
            inherited = (os.path.exists(self.playlist)
                         and os.path.getmtime(self.playlist) < PROCESS_START)
        except Exception:
            inherited = False
        if clean or inherited:
            # P4 (round 46): a retry must not inherit the failed attempt's
            # playlist either. ffmpeg runs with -hls_flags
            # delete_segments+append_list+independent_segments, so an index.m3u8
            # left behind is APPENDED to: the new attempt opens on a media
            # sequence whose early segments delete_segments already removed and
            # the player 404s on the first fragment of a channel that is
            # actually working now.
            shutil.rmtree(self.dir, ignore_errors=True)
        os.makedirs(self.dir, exist_ok=True)
        self.proc = None
        self.started = time.time()
        self.last_use = time.time()
        self.error_at = None        # when `error` was first recorded (P4)
        self.error = None
        self.restarting = False
        self.restarts = 0
        # R51-2: when the budget was last spent, so it can decay (see
        # RESTART_DECAY_SECS). None until the first automatic restart.
        self.last_restart_at = None
        # R51 suggestion 3: ffmpeg's own loss counters, read from the stderr
        # this process already drains. "Circular buffer overrun" is the udp ring
        # (-fifo_size) overflowing and "Continuity check failed" is the demuxer
        # seeing a gap in a PID's counter - the two numbers that separate "the
        # feed is arriving damaged" from "the feed is not arriving". They were
        # in the log tail and therefore lost after 40 lines; now they survive
        # for the whole session and /api/streams reports them, which is what a
        # field capture needs to settle the buffer and -discardcorrupt questions
        # instead of arguing about them.
        self.overruns = 0
        self.continuity = 0
        # R52: cumulative MEDIA bytes this session delivered, counted from the
        # HLS directory because ffmpeg's stdout is DEVNULL - the directory IS
        # the byte counter. It is the one number that separates the three
        # field cases that look identical on a black screen: 0 = the head-end
        # sends nothing for this group (or the path drops it), >0 with
        # continuity_errors = the feed arrives damaged, >0 clean = the feed is
        # fine and the death was a decode/MSE question whose answer is VLC.
        # overruns/continuity come from stderr text and are both 0 in the
        # first AND the third case, which is exactly why the 2026-12-05 field
        # capture could not settle Persiana Sport / Afagh / IRIB sub-channels.
        self.bytes_in = 0
        self._seg_seen = set()
        self.first_media = None     # set once the playlist first appears
        self.announced = False      # P3: the death note is written once
        self.rcvbuf = None          # P2: {"want":N,"got":M} if the OS capped us
        self.codec = ""                    # probed: "hevc (main10)" / "h264 ..."
        self.log = collections.deque(maxlen=40)   # ffmpeg stderr tail
        # R58: corrupt-frame line counters (see CORRUPT_LINE_RES) and the
        # transcode speed governor state. speed_last is the newest speed=
        # sample from ffmpeg's own stats; slow_since is when it first went
        # under SPEED_FLOOR; tier indexes TRANSCODE_TIERS.
        self.corrupt = dict((k, 0) for k, _ in CORRUPT_LINE_RES)
        self.speed_last = None
        self.slow_since = None
        self.tier = 0
        # R60: field order as read out of ffmpeg's own stream banner (None
        # until the banner arrives), whether the RUNNING recipe carries a
        # deinterlacer and under which filter name, and the one-shot guard
        # for the relaunch that adds one when a live transcode turns out to
        # be interlaced after its recipe was already built.
        self.interlaced = None
        self.deint_on = False
        self.deint_name = ""
        self.deint_fixed = False

    @property
    def error(self):
        return self._error

    @error.setter
    def error(self, v):
        """P4 (round 46): stamp WHEN a failure was first recorded. A property
        rather than a new assignment at each site because `error` is set from
        five places (start(), _drain(), check(), playlist_for() and the
        watchdog) and a retry rule that misses one of them silently keeps that
        failure cached forever - which is the bug this exists to remove."""
        prev = getattr(self, "_error", None)
        if v and not prev:
            self.error_at = time.time()
        elif not v:
            self.error_at = None
        self._error = v

    def socket_timeout_us(self):
        """How long ffmpeg may hear NOTHING before it gives up on this join.

        P3 (round 46): 20 s is right for a source that already delivered media
        and then went quiet (fail and restart fast), and right on a machine
        where no multicast has ever arrived. It is wrong for a FIRST join on a
        machine that does receive multicast, because this head-end starts
        transmitting ~45-60 s after the join: ffmpeg died at 20 s, the ladder
        re-joined and died again - three waits, 80.24 s measured, each rejoin
        risking to step over the moment the group went warm. Held out as a
        method so tools/smoke/test_p2_hd_dropout.py can assert the decision for
        every state instead of trusting a comment.

        R53-1 (external review of 0a4f115, round 53): the fail-fast 20 s first
        join now has a narrower population. "ever" is persisted in
        settings.json (mark_multicast_ever) so an evening of good picture
        survives the reboot, and a head-end handshake this process answered
        (CONNECTION.connected) counts as evidence that the box is not the
        structurally-broken population either. Only no-history AND
        no-answered-handshake keeps 20 s. The round-52 dead-flip regression
        that made "ever" wrong after every boot in 0a4f115 is fixed here and
        ast-pinned in test_r51_review.py.

        R51-1 (external review, round 51) - CONFIRMED by reading, and it is P3's
        own argument left half-applied. This returned 20 s for every state except
        a patient first join, so MC_RESUME_GRACE never reached ffmpeg at all:
        stall_grace() handed the WATCHDOG 60 s of patience for a multicast
        session that had already played, while ffmpeg's own socket fuse was 20 s.
        ffmpeg therefore exited first, the IGMP membership went with it, and on
        this head-end a dropped group goes cold again for 45-60 s - a transient
        cable glitch turned into a minute-long outage by the very leash written
        to prevent that. P3's comment says the same thing about MC_FIRST_GRACE
        ("could never be reached, because the socket timeout killed the process
        first") and fixed the first join only. Mid-playback multicast now gets
        the 60 s the watchdog already allowed, so the two agree; a first join
        keeps its ever-gated choice and unicast keeps 20 s.
        """
        if self.is_mc and self.first_media is None:
            # R53: the 20 s fail-fast first join was written for the box where
            # multicast is structurally impossible (firewall, a VPN adapter
            # swallowing the membership) - waiting 75 s there only delays the
            # error page. But "nothing has arrived YET in this process" is not
            # that population: after every reboot ever=False until the first
            # byte, so a healthy box restarted at night died at 20 s while the
            # group warmed for 45-60 s (external review of 0a4f115, item 1).
            # Two measured signals now separate the populations: multicast has
            # ever arrived on this box (persisted since R53), or the head-end
            # control plane answered THIS process - ConnectionEngine.connected,
            # the same four calls the APK ties its connected flag to. Either
            # one earns the patient first join; only a box with no multicast
            # history AND no answered handshake fails fast.
            patient = MULTICAST.get("ever") or CONNECTION.connected
            return int((MC_FIRST_GRACE if patient else 20) * 1000000)
        if self.is_mc:
            return int(MC_RESUME_GRACE * 1000000)
        return 20 * 1000000

    def stall_grace(self):
        """How long a session may go without NEW media before it is killed.

        Three states, three leashes: a first join on multicast gets the cold-group
        warm-up grace; a multicast session that already played gets the longer
        resume grace (P2 - killing it drops the membership and makes the group
        cold again); anything else keeps the short unicast leash."""
        if self.is_mc and self.first_media is None:
            return MC_FIRST_GRACE
        if self.is_mc:
            return MC_RESUME_GRACE
        return self.stall_secs

    def restart_cap(self):
        """R55 (field 2026-12-06): how many in-place restarts a WATCHED session
        that already delivered media may spend. Unicast keeps the original two:
        a flaky hop or a dead VOD answers fast and a long ladder only delays
        the honest error. Multicast gets six, and the reason is measured, not
        tasteful: on this head-end every re-join is a COLD one (the group goes
        quiet when our membership leaves and re-warms 45-60 s later), so each
        restart of a lossy HD feed costs a minute of spinner - and the 14 IRIB
        SAT HD channels that cut on upstream bursts spent their whole budget of
        two inside a few minutes, died, and handed the page a full recovery
        cycle (the cold-group hint on a channel that had just played). A dead
        group can never reach this ladder (the had_media gate plus the
        first-join path name it earlier), so a bigger budget cannot mask a
        dead channel - it only rides out bursts on a channel that IS playing.
        RESTART_DECAY_SECS still gives every spent restart back after five
        healthy minutes."""
        return 6 if self.is_mc else 2

    def rcvbuf_note(self):
        """P2: name the OS socket-buffer cap in the failure the resident sees,
        because "no data" on a machine that was granted 425 KB of an 8 MB
        request is a different problem from a weak cable - and only one of the
        two is fixed by replacing the cable."""
        if not self.rcvbuf:
            return ""
        want, got = self.rcvbuf.get("want", 0), self.rcvbuf.get("got", 0)
        if not want or got >= want:
            return ""
        # R55: name the knob per platform. The 425984-byte grant this note
        # was born with is the LINUX cap (rmem_max 212992, doubled by the
        # kernel on setsockopt - measured in this sandbox); on Windows the
        # grant is whatever AFD's receive window allows, and the two have
        # different registry/sysctl levers, so a note that names one on the
        # other sends the technician to a key that does not exist.
        knob = ("Linux net.core.rmem_max" if os.name != "nt"
                else "Windows AFD receive window")
        return (" | udp receive buffer capped by the OS at %d of %d bytes"
                " (%s): HD feeds overrun it and drop" % (got, want, knob))

    def start(self):
        ff = find_ffmpeg()
        if not ff:
            self.error = "ffmpeg-missing"
            return False
        # -loglevel info: the banner carries "Video: h264 / Audio: mp2" -
        # _drain parses it, so no SECOND ffmpeg session has to probe the
        # stream (an RTSP head-end may allow only one session per client,
        # and two ffmpegs on one multicast group doubles the loss).
        # -nostats: ffmpeg's progress block ends with \r, which readline()
        # never sees as a line ending - one "line" would grow without bound.
        if self.protocol in ("udp", "rtp"):
            # the player overlay's multicast line used to read "not run yet"
            # exactly in the photo the resident sent (external review): the
            # probe only ran at channel-list load. Probe THIS group now, in
            # parallel with ffmpeg, so the error screen carries a real count.
            # P3 (round 46): probe only on the FIRST attempt. Every restart used
            # to re-probe the group ffmpeg is about to join plus two neighbours
            # - three probe passes for one channel, each up to 6 s per group
            # (blind pass, then group-bind) of socket reads on the same NIC and
            # the same group we are trying to receive. That is our own
            # contribution to an HD feed dropping out on a weak cable, and the
            # restart gains nothing from it: the first pass already told us
            # whether this machine sees the group at all.
            if self.restarts == 0:
                # R51-14: compare normalised, or a single-slash spelling of the
                # channel's own group fails to match itself and gets probed twice
                # as its own neighbour.
                neigh = [{"url": u} for u in MC_SEEN
                         if norm_media_url(u) != norm_media_url(self.source)][:2]
                schedule_multicast_probe([{"url": self.source}] + neigh,
                                         force=True)
        args = [ff, "-hide_banner", "-loglevel", "info", "-nostats", "-y"]
        if self.protocol == "rtsp":
            # TCP-interleaved plus a 10 s socket timeout: an RTSP server that
            # accepts the connection and then sends nothing must kill ffmpeg,
            # not park it. The option NAME differs between ffmpeg generations
            # and picking wrong breaks playback, so the binary itself is asked.
            args += ["-rtsp_transport", "tcp", rtsp_timeout_opt(), "10000000"]
        if self.protocol in ("udp", "rtp"):
            # Windows drops high-bitrate multicast without a bigger socket
            # buffer and ffmpeg's ring; overrun_nonfatal keeps it alive
            # instead of aborting mid-stream. -timeout (us) is what turns a
            # totally silent group into an ffmpeg EXIT after 5 s instead of
            # an eternal block: the session dies, the watchdog names it and
            # the player overlay finally says "no data" instead of spinning.
            # R51-1: the fuse is socket_timeout_us() - 20 s unicast, 20 s or
            # MC_FIRST_GRACE on a first multicast join, MC_RESUME_GRACE once the
            # group has delivered media. This line used to say "after 5 s",
            # which had been wrong since P3 moved it to 20 s.
            # P3 (round 46): 20 s is the right leash for a source that already
            # delivered media and then went quiet (weak cable, flaky hop - fail
            # and restart fast), and the right short fuse on a machine where no
            # multicast has EVER arrived. It is the wrong leash for a FIRST join
            # on a machine that does receive multicast: this head-end starts
            # transmitting ~45-60 s after the first IGMP join, so ffmpeg died at
            # 20 s, the ladder re-joined, died again, re-joined - three 20 s
            # waits, 80.24 s measured, and each rejoin risked stepping over the
            # exact moment the group went warm (which is why "retry" and VLC
            # then appeared to work at once). MC_FIRST_GRACE on the alive branch
            # was written for this warm-up and could never be reached, because
            # the socket timeout killed the process first. Hold ONE join for the
            # grace the warm-up needs instead: the picture appears the instant
            # the head-end starts sending, with no gap and no rejoin.
            # External review item ب‑۴ (round 50): -fifo_size is NOT bytes. Its
            # own help line reads "set the UDP circular buffer size (in 188-byte
            # packets) (default 28672)", so the 1000000 this line has carried
            # since commit 649a7cf - whose message announced "-fifo_size 1M" -
            # asked for 188 MB, not 1 MB. Measured here on 9.0.2, sampling
            # /proc/<pid>/status while ffmpeg sat on a silent udp group:
            # VmSize 200860 kB -> 379188 kB, i.e. ~174 MB of address space
            # reserved per udp session, while VmRSS stayed flat at ~25 MB
            # (identical to the default), because the ring is only committed as
            # data flows. Two reasons this is safe to shrink rather than a
            # tuning knob someone measured: the ring can never have been filling
            # - 188 MB is ~150 s of a 10 Mbit/s feed, and live TV here is not
            # two minutes behind, which is itself the proof it stays near-empty;
            # and the socket buffer above (-buffer_size, raised on P2's measured
            # 425984-byte grant) is what actually absorbs network bursts. 65536
            # packets = 12.3 MB, still 2.3x ffmpeg's own default, bounded, and a
            # power of two. It also caps how far a stalled muxer can let live
            # playback drift (seconds, not minutes). -overrun_nonfatal 1 still
            # means an overrun degrades instead of aborting the session.
            # NOT verified in-sandbox: whether ffmpeg 4.2.2 (the field build,
            # shipped as vendor/ffmpeg.exe) documents the same unit - only
            # 9.0.2's help was read here, and a Windows binary cannot run in
            # this Linux sandbox. The value chosen is inside both versions'
            # documented range either way. Measured with the new value: VmSize
            # 207628 kB, i.e. +6.6 MB over ffmpeg's default and a 167.5 MB
            # reduction per udp session; VmRSS moved by <=52 kB across all three
            # values (25044/25056/25096 kB), which is noise. The deltas track
            # fifo_size x 188 to within 0.2 MB, and that agreement is what
            # settles the unit beyond argument.
            args += ["-buffer_size", "8388608",   # HD feeds burst; 2 MB dropped
                     "-fifo_size", "65536",
                     "-overrun_nonfatal", "1",
                     "-timeout", str(self.socket_timeout_us())]
        if re.match(r"https?://", self.source or "", re.I):
            # M2 (round 48): http-protocol options must only reach an http
            # input. On a udp/rtsp/file source ffmpeg rejects the unknown
            # option and refuses to start, which is how a reliability fix
            # becomes an outage - so the gate is the URL scheme, not the
            # caller's idea of the protocol.
            args += http_reconnect_opts()
        # IRIB and satellite feeds carry MP2/AC3 audio and sometimes MPEG-2
        # video; Edge's MSE plays none of those from a copied TS. Video is
        # usually H.264 and stays copied (transcoding it would need a GPU
        # budget a hotel PC does not have); audio is always re-encoded to
        # AAC, which every MSE implementation decodes.
        args += ["-analyzeduration", "3000000", "-probesize", "4000000",
                 "-fflags", ts_input_fflags(),
                 "-i", udp_bind_url(self.source),
                 "-map", "0:v:0?", "-map", "0:a:0?", "-sn", "-dn"]
        if self.mode == "transcode" and ffmpeg_has_x264():
            # MSE-safe video: Main profile, yuv420p, deinterlaced (IRIB 1080i)
            # at tier 0 only, capped width for weak PCs, forced keyframes so
            # hls.js can join mid-stream; without libx264 the session falls
            # back to copy. R58: the settings are TRANSCODE_TIERS[self.tier] -
            # the speed governor (_speed_note) steps a starving box down.
            # The governor's input is -progress pipe:1: newline-separated
            # key=value blocks on stdout, immune to -nostats and to the \r
            # problem that made stderr stats unreadable, and present in every
            # ffmpeg generation (NOT -stats_period: that option is 4.4+ and an
            # unknown option is a fatal "ffmpeg will not start" on the 4.2.x
            # build some field bundles carry - M2's lesson, same shape).
            t = TRANSCODE_TIERS[min(self.tier, TRANSCODE_TIER_MAX)]
            # R60: the deinterlacer follows the FEED, not the tier. The
            # banner's field order ("(top first)" / "(progressive)") is what
            # decides; tier 0 keeps yadif for the pre-banner half-second and
            # as the fallback for a banner that says neither. bwdif first
            # because it is the cheaper deinterlacer on a box measured at
            # 171% of 400% CPU, yadif when the build lacks it, and never
            # "no deinterlacer at all" on a source that is interlaced -
            # that is exactly what combed the GEM channels in the field
            # photos of 2026-12-08.
            self.deint_name = ""
            if self.interlaced or t["yadif"]:
                self.deint_name = ("bwdif" if ffmpeg_has_bwdif()
                                   else "yadif")
            vf = (self.deint_name + "=0:-1:1,") if self.deint_name else ""
            self.deint_on = bool(self.deint_name)
            # R59: the frame-rate cap goes in the FILTER chain, ahead of
            # scale, never as the output "-r" option. Field measurement on
            # the box that greyed out (ffmpeg 4.2.x, Lavf58.29.100): with
            # "-r 25" the tier-1 bench still ENCODED 1473 frames for 29.5 s
            # of 50 fps input - identical to the 50 fps tier-0 run, so the
            # lighter tier bought no CPU at all - and the muxer logged 736
            # "non monotonically increasing dts" lines, i.e. it also emitted
            # colliding timestamps (the single A/V corruption the resident
            # reported after round 58). Dropping frames with `fps=25` before
            # scale halves the work of BOTH scale and x264 and keeps the
            # timestamps monotonic on every ffmpeg generation: on one
            # 1080p50 HEVC-Main10 clip, 250 frames encoded at speed=2.79x
            # with the filter vs 1.93x with "-r 25" (and 252 frames plus
            # zero warnings is the best case "-r" ever produced, on ffmpeg
            # 9 - the 4.2 behaviour above is the one this box has).
            if t["fps"]:
                vf += "fps=%d," % t["fps"]
            args += ["-progress", "pipe:1",
                     "-c:v", "libx264", "-preset", t["preset"],
                     "-tune", "zerolatency", "-profile:v", "main",
                     "-pix_fmt", "yuv420p", "-crf", "23",
                     "-vf", vf + "scale='min(%d,iw)':-2" % t["width"],
                     "-g", "50", "-keyint_min", "50", "-sc_threshold", "0",
                     "-force_key_frames", "expr:gte(t,n_forced*2)"]
        else:
            self.mode = "copy"
            self.deint_on = False
            self.deint_name = ""
            args += ["-c:v", "copy"]
        args += ["-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
                 "-af", "aresample=async=1:first_pts=0",
                 "-f", "hls",
                 "-hls_time", "2",
                 "-hls_list_size", "6",
                 "-hls_flags",
                 "delete_segments+append_list+independent_segments",
                 "-hls_segment_filename", os.path.join(self.dir, "seg%05d.ts"),
                 self.playlist]
        # R58: a transcode session reports speed= through -progress on
        # stdout; everything else keeps stdout at DEVNULL (R52: the HLS
        # directory is the byte counter).
        want_progress = ("-progress" in args)
        try:
            self.proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE if want_progress else subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                # external review item ج‑۱b (round 50): see direct_env() - an
                # inherited http_proxy makes ffmpeg tunnel the head-end request
                # through it and every remuxed channel dies with exit 145.
                env=direct_env(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as e:
            self.error = str(e)
            return False
        # Nobody reading a PIPE lets it fill up (64 KB) and then ffmpeg blocks
        # forever mid-remux - which on a chatty stream looks exactly like
        # "Decoding video failed!" in the browser. Drain it, keep the tail.
        threading.Thread(target=self._drain, daemon=True, name="ff-stderr").start()
        if want_progress:
            threading.Thread(target=self._drain_progress, daemon=True,
                             name="ff-progress").start()
        return True

    def _drain_progress(self):
        """R58: read ffmpeg's -progress pipe:1 blocks (key=value per line,
        'progress=continue|end' terminating each). Only speed= matters - it
        feeds the transcode governor. Everything else is dropped so a
        0.5 s cadence cannot flood anything."""
        try:
            for raw in iter(self.proc.stdout.readline, b""):
                try:
                    txt = raw.decode("utf-8", "replace").strip()
                except Exception:
                    continue
                if txt.startswith("speed="):
                    self._speed_note(txt)
        except Exception:
            pass

    def _drain(self):
        """Keep the stderr tail for diagnostics AND read the real codec out
        of ffmpeg's own banner (an H.265/MPEG-2 head-end cannot be decoded
        by Edge's MSE - the player must say so and hand over to VLC). The
        banner arrives on the remux process itself, so no second ffmpeg
        session is opened against the head-end."""
        try:
            v = a = ""
            for line in iter(self.proc.stderr.readline, b""):
                txt = line.decode("utf-8", "replace").strip()
                if not txt:
                    continue
                if not v:
                    m = re.search(r"Video: ([^,\r\n]+)", txt)
                    if m:
                        v = m.group(1).strip()
                        self.codec = " / ".join(x for x in (v, a) if x)
                        # R60: the field order sits in the pixel-format
                        # parenthesis of this same banner line - read it
                        # BEFORE the escalation decision, because an
                        # interlaced feed is a second reason a copied
                        # stream can never look right in a browser.
                        if INTERLACED_RE.search(txt):
                            self.interlaced = True
                        elif PROGRESSIVE_RE.search(txt):
                            self.interlaced = False
                        self._maybe_escalate(txt)
                        self._maybe_deint_fix()
                        continue
                if not a:
                    m = re.search(r"Audio: ([^,\r\n]+)", txt)
                    if m:
                        a = m.group(1).strip()
                        self.codec = " / ".join(x for x in (v, a) if x)
                        continue
                if txt.startswith("frame="):
                    # R58: progress spam stays out of the tail, but speed= is
                    # the transcode governor's ONLY input - sample it first.
                    self._speed_note(txt)
                    continue          # progress spam: keep the tail readable
                if self.rcvbuf is None:
                    mb = RCVBUF_RE.search(txt)
                    if mb:
                        want, got = int(mb.group(1)), int(mb.group(2))
                        self.rcvbuf = {"want": want, "got": got}
                        if got < want:
                            CONNECTION.note(
                                "udp receive buffer CAPPED by the OS: asked %d, "
                                "got %d bytes - an HD feed overruns this and "
                                "drops packets" % (want, got))
                low = txt.lower()
                if "circular buffer overrun" in low:
                    self.overruns += 1
                # R59: DTS collisions moved to corrupt["dts"] - the page's
                # loss monitor sums continuity_errors + overruns +
                # corrupt_lines, so counting one line in two places would
                # have doubled it.
                if "continuity check failed" in low or "packet corrupt" in low:
                    self.continuity += 1
                for _ck, _cr in CORRUPT_LINE_RES:
                    if _cr.search(txt):
                        self.corrupt[_ck] += 1
                if HLS_OPEN_RE.match(txt):
                    continue          # R59: hls muxer chatter (see HLS_OPEN_RE)
                self.log.append(txt)
        except Exception:
            pass

    def _speed_note(self, txt):
        """R58: one ffmpeg stats line ("frame= ... speed=0.8x"). A LIVE
        transcode under 1.0x is losing ground against real time; the kernel
        socket buffer absorbs the difference until it overflows, and on the
        field box that overflow WAS the grey-frame incident (91 UDP
        InErrors / 90 s, corrupt NALs, NIC counters clean). Sustained
        SPEED_LOW_SECS under SPEED_FLOOR steps the session one
        TRANSCODE_TIERS rung lighter - measured, not guessed."""
        m = SPEED_RE.search(txt)
        if not m:
            return
        try:
            v = float(m.group(1))
        except ValueError:
            return
        self.speed_last = v
        now = time.time()
        if v >= SPEED_FLOOR:
            self.slow_since = None
            return
        if self.slow_since is None:
            self.slow_since = now
        elif (now - self.slow_since) >= SPEED_LOW_SECS:
            self.slow_since = None
            self._tier_relaunch(v)

    def _tier_relaunch(self, speed):
        if self.mode != "transcode" or self.tier >= TRANSCODE_TIER_MAX:
            return
        self.tier += 1
        t = TRANSCODE_TIERS[min(self.tier, TRANSCODE_TIER_MAX)]
        extra = (" - this channel is too heavy for this PC; play its SD "
                 "version if the light tier is still not real-time"
                 if self.tier >= TRANSCODE_TIER_MAX else "")
        fps = ", %dfps" % t["fps"] if t["fps"] else ""
        CONNECTION.note("stream %s: transcode speed=%.2fx under %.2f for "
                        "%ds - stepping down to tier %s (preset %s%s)%s"
                        % (self.key, speed, SPEED_FLOOR, SPEED_LOW_SECS,
                           t["name"], t["preset"], fps, extra))
        try:
            STREAMS.tier_hint[self.source] = self.tier
        except Exception:
            pass
        threading.Thread(target=self._relaunch, daemon=True,
                         name="ff-tier").start()

    def _relaunch(self):
        """Shared body of the copy->transcode escalation and the R58 tier
        step-down: stop, clear the half-built segments (append_list would
        otherwise resume a playlist whose early segments were deleted), and
        start() again with the session's CURRENT mode/tier. Deliberately not
        counted in restarts: the budget is for FAILURE restarts, and a
        quality step on a slow box must not starve a later real recovery."""
        self.restarting = True
        self.stop()
        try:
            for ent in os.listdir(self.dir):
                if ent == "index.m3u8" or ent.endswith(".ts"):
                    try:
                        os.remove(os.path.join(self.dir, ent))
                    except OSError:
                        pass
        except OSError:
            pass
        time.sleep(0.5)
        self.proc = None
        self.restarting = False
        self.error = None
        self.started = time.time()
        self.start()

    def _maybe_escalate(self, banner):
        """The banner says the video codec can never ride MSE from a copied
        TS (HEVC / MPEG-2 / 10-bit): restart THIS session in transcode mode
        instead of leaving the browser to die on error 3. R60 adds the
        second reason a copied stream cannot be watched: the banner says
        the feed is INTERLACED. MSE does not deinterlace, so a copied 1080i
        feed reaches the video element as interlaced frames and every
        moving edge shows both fields at once (the combing in the field
        photos of 2026-12-08); a field-coded H.264 feed can even fail
        decode outright, which is a channel that 'never plays'."""
        if self.mode != "copy" or self.escalated:
            return
        bad = BAD_VIDEO_RE.search(banner or "")
        if not bad and self.interlaced is not True:
            return
        if not ffmpeg_has_x264():
            CONNECTION.note("escalation skipped: no libx264 in ffmpeg")
            return
        self.escalated = True
        self.mode = "transcode"
        if bad:
            CONNECTION.note("stream %s: codec %r not MSE-safe - restarting in "
                            "transcode mode" % (self.key, banner[:60]))
        else:
            CONNECTION.note("stream %s: banner says interlaced (%r) - a "
                            "copied stream reaches MSE combed, or dies on "
                            "field-coded H.264; restarting in transcode "
                            "mode with a deinterlacer"
                            % (self.key, banner[:60]))
        threading.Thread(target=self._restart_transcode, daemon=True,
                         name="ff-escalate").start()

    def _maybe_deint_fix(self):
        """R60: a session whose transcode recipe was built BEFORE its banner
        arrived - tier 1/2 on a box the governor already stepped down, or a
        direct mode=transcode replay - carries no deinterlacer in -vf. If
        the banner then says interlaced, rebuild ONCE: a relaunch at the
        banner (before the first segment, most of the time) costs a
        fraction of a second, combing costs the whole session."""
        if self.mode != "transcode" or self.interlaced is not True:
            return
        if self.deint_on or self.deint_fixed:
            return
        if not self.alive() or not ffmpeg_has_x264():
            return
        self.deint_fixed = True
        CONNECTION.note("stream %s: banner says interlaced but the running "
                        "tier-%d recipe has no deinterlacer - relaunching "
                        "once with %s"
                        % (self.key, self.tier,
                           "bwdif" if ffmpeg_has_bwdif() else "yadif"))
        threading.Thread(target=self._relaunch, daemon=True,
                         name="ff-deint").start()

    def _restart_transcode(self):
        # R58: inherit the box's measured tier - a replaced session on a PC
        # already proven too slow for tier 0 must not re-pay the 20 s probe.
        try:
            self.tier = max(self.tier, STREAMS.tier_hint.get(self.source, 0))
        except Exception:
            pass
        self._relaunch()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def finalise_playlist(self):
        """H7 (round 44): append #EXT-X-ENDLIST once the source really is over.

        ffmpeg's HLS muxer only writes ENDLIST when *it* finishes the file
        cleanly; when the session dies underneath it the playlist stays
        open-ended, and an HLS client then treats a dead session as a live
        stream that is merely slow - it keeps polling a manifest that can never
        advance. Marking the end lets a player that already holds the playlist
        stop on a clean "ended" instead of spinning forever."""
        try:
            with open(self.playlist, "rb") as f:
                data = f.read()
            if b"#EXT-X-ENDLIST" in data:
                return
            if data and not data.endswith(b"\n"):
                data += b"\n"
            with open(self.playlist, "wb") as f:
                f.write(data + b"#EXT-X-ENDLIST\n")
        except OSError:
            pass

    def newest_media(self):
        """mtime of the freshest playlist/segment - the heartbeat of a
        session. No file at all -> None."""
        newest = None
        try:
            for ent in os.listdir(self.dir):
                if ent == "index.m3u8" or (ent.endswith(".ts")):
                    try:
                        mt = os.path.getmtime(os.path.join(self.dir, ent))
                    except OSError:
                        continue
                    if newest is None or mt > newest:
                        newest = mt
        except OSError:
            pass
        return newest

    def check(self):
        """Record a hard failure when ffmpeg exited non-zero (bad source), and
        give a session that died mid-watch one automatic restart (a flaky
        RTSP hop must not strand the viewer on an error banner)."""
        rc = self.proc.poll() if self.proc is not None else None
        if rc is not None:
            # ffmpeg has exited. H7 (round 44): this branch used to be guarded by
            # `poll() not in (None, 0)`, i.e. it only ever looked at NON-ZERO
            # exits. A CLEAN exit - code 0, which is what a head-end that stops
            # transmitting produces, and what any finite source produces - then
            # fell through BOTH branches: this one was skipped by the `!= 0`
            # test and the `elif self.alive()` stall watchdog was skipped
            # because alive() is false once poll() returns anything. The result
            # was a session sitting alive=false / error=null / restarts=0 with
            # an open-ended playlist, so the viewer got a frozen picture and an
            # endless spinner with nothing to explain it - exactly the field
            # complaint this watchdog exists to prevent.
            watching = time.time() - self.last_use < 60
            # P3 (round 46): the ladder exists for a source that STOPPED
            # mid-watch (a flaky hop, a weak cable). Applied to a source that
            # never delivered a single byte it only pays the same failure again:
            # on multicast, three attempts x the udp socket timeout is exactly
            # what made a dead channel take 80.24 s to name itself (measured,
            # tools/smoke/test_p3_start_latency.py) while MC_FIRST_GRACE=75 on
            # the alive branch never got a chance to apply. A session with no
            # media has already served its whole first-join grace - name the
            # failure now and let the player's own ladder decide what next.
            had_media = self.first_media is not None or os.path.exists(self.playlist)
            if (not self.restarting and self.restarts < self.restart_cap()
                    and watching and had_media):
                self.restarts += 1
                self.last_restart_at = time.time()
                self.restarting = True
                threading.Thread(target=self._restart, daemon=True,
                                 name="ff-restart").start()
            elif watching:
                if rc == 0 and os.path.exists(self.playlist):
                    self.finalise_playlist()
                if not self.error:
                    if rc == 0:
                        self.error = ("source ended: the stream reached "
                                      "end-of-file (ffmpeg exit 0) - the "
                                      "head-end stopped sending this channel")
                    elif not os.path.exists(self.playlist):
                        # P2 (round 46): this is the branch a udp source that
                        # never delivered a byte lands in, so it is exactly where
                        # an OS-capped receive buffer has to be named - the raw
                        # ffmpeg exit reads the same whether the cable is weak or
                        # the socket could not cushion the feed.
                        self.error = "ffmpeg exit %s %s%s" % (
                            rc, " | ".join(list(self.log)[-4:]),
                            self.rcvbuf_note())
                    else:
                        self.error = ("ffmpeg exited %s after playing: the "
                                      "source stopped mid-watch%s"
                                      % (rc, self.rcvbuf_note()))
                # P3 (round 46): this ran on EVERY 5 s maintenance tick for as
                # long as the session stayed "watched", so one dead channel
                # wrote the same line to the connection log and to stdout
                # forever - minutes of identical notes were captured while
                # measuring the start-up latency below. Announce once.
                if not self.announced:
                    self.announced = True
                    CONNECTION.note("stream %s: dead (exit %s) bytes_in=%d "
                                    "overruns=%d continuity=%d - %s"
                                    % (self.key, rc, self.bytes_in,
                                       self.overruns, self.continuity,
                                       self.error or "no restart left"))
        elif self.alive():
            # field 2026-11-30: a cold multicast group on this head-end can
            # take ~45-60 s after the FIRST join before it flows; the 25 s
            # leash killed and re-joined ffmpeg twice and landed the error
            # page exactly when the group went warm (which is why "retry"
            # and VLC then played at once). The first join gets a long
            # grace; a session that already delivered media keeps the short
            # mid-stream leash.
            if self.first_media is None and os.path.exists(self.playlist):
                self.first_media = time.time()
                if self.is_mc:
                    # P3 (round 46): a SECOND, independent source of truth for
                    # "this machine does receive multicast". The channel-list
                    # probe only ever visits three groups, so three cold or dead
                    # ones could otherwise leave MULTICAST["ever"] false and
                    # withhold the patient first join from every later channel -
                    # the exact machine that most needs it. Media actually
                    # arriving beats any probe.
                    # R53: in 0a4f115 this block was DEAD. The R52 segment-scan
                    # insert landed between the first_media stamp and this
                    # `if`, dropping it under the scan's `except OSError:
                    # pass`, where nothing after the `pass` could ever run -
                    # media arriving never flipped "ever", exactly the symptom
                    # the external review of 0a4f115 measured ("ever is wrong
                    # after every boot"). Restored at its own indentation, and
                    # test_r51_review.py now pins the CLASS of the bug with an
                    # ast walk: no MULTICAST["ever"] assignment may live inside
                    # an except handler.
                    mark_multicast_ever()
            # R52: count each segment file once, the first check() that sees
            # it. ffmpeg deletes segments outside the sliding window, so a
            # directory-size snapshot would forget them; the seen-set makes
            # bytes_in cumulative for the whole session. A segment still
            # being written can be counted a little short - harmless, because
            # the verdict this serves is zero versus non-zero.
            try:
                for fn in os.listdir(self.dir):
                    if fn in self._seg_seen or not fn.endswith(".ts"):
                        continue
                    self._seg_seen.add(fn)
                    try:
                        self.bytes_in += os.path.getsize(
                            os.path.join(self.dir, fn))
                    except OSError:
                        pass
            except OSError:
                pass
            # R51-2: give the budget back once the source has been healthy for
            # a while. Both conditions are required - time since the last
            # restart AND media flowing now - so a source that keeps failing can
            # never decay its way into an endless restart loop, while an evening
            # of good picture is no longer charged for two glitches at teatime.
            if (self.restarts and self.last_restart_at
                    and (time.time() - self.last_restart_at) > RESTART_DECAY_SECS):
                fresh = self.newest_media()
                if fresh and (time.time() - fresh) < 30:
                    CONNECTION.note("stream %s: %d automatic restart(s) forgotten "
                                    "after %ds of healthy playback"
                                    % (self.key, self.restarts,
                                       int(time.time() - self.last_restart_at)))
                    self.restarts = 0
                    self.last_restart_at = None
            grace = self.stall_grace()
            if time.time() - self.started > grace:
                # ALIVE but producing nothing: the source delivers 0 bytes and
                # ffmpeg parks on the read. Before this watchdog that state had
                # no name, no error and no picture - the exact field complaint
                # "no image and no error message". Kill it so the dead-path
                # above restarts (twice) and then reports honestly.
                newest = self.newest_media()
                idle_for = time.time() - (newest or self.started)
                if idle_for > grace and not self.restarting:
                    verdict = self.probe_verdict()
                    self.error = ("no-data: source delivered nothing for %d s "
                                  "(stalled ffmpeg killed by watchdog)%s%s"
                                  % (int(idle_for), verdict, self.rcvbuf_note()))
                    # R55: the kill line is the one a field log is grepped
                    # for, so it carries the loss counters too: continuity>0
                    # with bytes_in>0 names upstream bursts (the HD cuts),
                    # bytes_in 0 names a group that never flowed, and the
                    # difference is exactly what the next report must not
                    # have to guess.
                    CONNECTION.note("stream watchdog: %s stalled %ds - killing"
                                    "%s bytes_in=%d overruns=%d continuity=%d"
                                    % (self.key, int(idle_for),
                                       " (group dead per probe)" if verdict
                                       else "", self.bytes_in, self.overruns,
                                       self.continuity))
                    self.stop()

    def probe_verdict(self):
        """What the multicast probe says about THIS group - a message suffix, "".

        External review item ب‑۲ (round 50). This evidence used to be a KILL at
        ~10 s ("0 B here while a neighbour flows, so the head-end is not
        transmitting it"), and that verdict is unsound on this head-end:
        _multicast_probe() counts bytes for 3 s per group, while the field
        captures behind MC_FIRST_GRACE show a group starting to flow 45-60 s
        after its FIRST IGMP join. A 3 s probe cannot tell a cold group from a
        dead one, so zapping from a warm channel to a never-watched one presented
        exactly that signature for the whole warm-up and the early fail killed
        the one join MC_FIRST_GRACE=75 exists to hold - then _restart() dropped
        the membership and re-joined, which P3 already recorded as risking to
        step over the moment the group goes warm. Two further reasons the old
        evidence was weaker than it looked: schedule_multicast_probe() probes the
        FIRST THREE multicast urls of the channel list, so "mine" is often a
        different channel's result, and at t+10 s that probe may not have
        finished, leaving the previous probe's numbers in MULTICAST["groups"].

        Picking a bigger threshold cannot make an early kill safe either: 75 s IS
        the warm-up bound (60 s) plus margin, so any earlier kill eats that
        margin. The evidence is still worth having, so it now NAMES the cause
        when the grace itself expires instead of shortening the wait - a
        genuinely dead group (GEM SPORT 2 HD, the case this was written for)
        still reports "multicast group dead (probe 0 B while N neighbour
        group(s) flowed)" instead of the generic stall line, at 75 s rather than
        10 s, and no channel that would have played is killed early.
        """
        if not self.is_mc or self.first_media is not None:
            return ""
        key = mc_url_key(self.source)
        if not key:
            return ""
        groups = MULTICAST.get("groups") or []
        mine = next((g for g in groups if mc_url_key(g.get("url")) == key), None)
        flowed = [g for g in groups
                  if mc_url_key(g.get("url")) != key and (g.get("bytes") or 0) > 0]
        if mine is None or (mine.get("bytes") or 0) or not flowed:
            return ""
        return ("; multicast group dead per probe (0 B while %d neighbour "
                "group(s) flowed)" % len(flowed))

    def _restart(self):
        time.sleep(1.0)
        self.proc = None
        self.restarting = False
        self.error = None
        # P2 (round 46): for multicast this IS a fresh join - the kill that got
        # us here dropped the IGMP membership, so the group may well be cold
        # again. Leaving first_media set made the rejoin take the 20 s socket
        # timeout and the 25 s leash of an already-warm source, which is how a
        # recoverable dropout became three fast failures and a dead channel.
        # `had_media` in check() still sees the playlist on disk, so the restart
        # ladder itself is unaffected.
        if self.is_mc:
            self.first_media = None
        self.started = time.time()
        self.start()

    def stop(self):
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                self.proc.wait(timeout=3)
        except Exception:
            pass


class StreamEngine(object):
    def __init__(self):
        self.sessions = {}
        self.lock = threading.RLock()
        # R58: per-source transcode tier memory + the UDP InErrors sampler
        # state (see udp_in_errors / _udp_track).
        self.tier_hint = {}
        self._udp_last = None      # (ts, in_errors)
        self._udp_delta = None
        self._udp_rate = None
        self._udp_at = None
        threading.Thread(target=self._reaper, daemon=True).start()

    def _apply_tier_hint(self, s):
        """R58: a REPLACED session inherits the tier its source escalated
        to, so a watchdog restart on a weak box does not spend another
        20 s rediscovering what was already measured."""
        try:
            t = self.tier_hint.get(s.source, 0)
            if t and s.mode == "transcode":
                s.tier = t
        except Exception:
            pass

    def _udp_track(self):
        """R58: kernel UDP InErrors total plus delta/rate since the previous
        /api/streams poll. On Windows this is the ONLY counter that sees the
        drops a starving transcode causes (the pthread-less bundled ffmpeg
        reports no fifo overruns there), which is what made the field
        capture's 91-drops-in-90-s visible at all."""
        now = time.time()
        val = udp_in_errors()
        if val is None:
            return None
        if self._udp_last is not None:
            ts0, v0 = self._udp_last
            self._udp_delta = max(0, val - v0)
            dt = now - ts0
            self._udp_rate = (round(self._udp_delta / dt * 60.0, 1)
                              if dt > 0.5 else None)
            self._udp_at = int(dt)
        self._udp_last = (now, val)
        return {"in_errors": val, "delta": self._udp_delta,
                "rate_per_min": self._udp_rate, "window_s": self._udp_at}

    def _reaper(self):
        while True:
            time.sleep(20)
            now = time.time()
            with self.lock:
                # keep finished (finite/VOD) sessions so their segments stay
                # playable; drop only sessions idle for >2 minutes.
                dead = [k for k, s in self.sessions.items()
                        if now - s.last_use > 120]
                for k in dead:
                    s = self.sessions.pop(k, None)
                    if s:
                        s.stop()

    def _evict_lru(self, keep):
        """R51-4: keep at most MAX_LIVE_SESSIONS ffmpeg processes alive.

        Returns the sessions the CALLER must stop, so the engine lock is never
        held across terminate()+wait() (up to 3 s each) - a zap must not be able
        to block every other request behind a dying process. Only alive sessions
        count and only alive sessions are evicted: a finished VOD session is
        left exactly as _reaper() leaves it, segments on disk and playable.
        The evicted session is popped here and marked restarting so neither
        check() nor the watchdog can resurrect a process we chose to kill.
        """
        live = sorted([(s.last_use, k, s) for k, s in self.sessions.items()
                       if k != keep and s.alive()], key=lambda t: t[0])
        extra = len(live) + 1 - MAX_LIVE_SESSIONS
        if extra <= 0:
            return []
        out = []
        for _, k, s in live[:extra]:
            self.sessions.pop(k, None)
            s.restarting = True
            out.append(s)
        return out

    def stop_source(self, source, mode="copy"):
        """R51-4: stop the session for one source on the page's say-so.

        Without this the page had no way to tell the backend it stopped
        watching: stopVideo() tears down hls.js and the media element, and the
        ffmpeg process kept pulling the multicast group until _reaper() noticed
        120 s of no use. The case that costs the most is a VLC hand-off - VLC
        joins the SAME group natively, so for up to two minutes the box ran two
        receivers on one HD feed, and start()'s own comment says two ffmpegs on
        one group double the loss. The page calls this when a hand-off SUCCEEDS
        (VLC owns the channel) and deliberately not when it merely re-arms for
        the next item, so a zap keeps its warm spare and a failed hand-off keeps
        the internal session alive for an instant retry.
        """
        key = self.key_for(source, mode if mode in ("copy", "transcode") else "copy")
        with self.lock:
            s = self.sessions.pop(key, None)
            if s is None:
                other = "transcode" if key == self.key_for(source, "copy") else "copy"
                s = self.sessions.pop(self.key_for(source, other), None)
            if s is None:
                # R51-4: last resort, match the NORMALISED url. The page sends
                # the source exactly as /stream/play received it, so the md5 key
                # normally agrees - but a single-slash spelling (the reason
                # norm_media_url exists) or any other harmless variance would
                # produce a different key, and "no session for that source"
                # would then leave two receivers on one multicast group, which
                # is the exact thing this endpoint was added to prevent. A
                # lookup that can only find a session for the SAME url cannot
                # stop the wrong one.
                want = norm_media_url(source or "")
                for k, cand in list(self.sessions.items()):
                    if norm_media_url(cand.source or "") == want:
                        s = self.sessions.pop(k, None)
                        break
        if s is None:
            return {"ok": False, "stopped": 0, "reason": "no session for that source"}
        was_alive = s.alive()
        s.restarting = True
        s.stop()
        CONNECTION.note("stream %s: stopped on the page's request (VLC owns it "
                        "or the guest left) - alive=%s bytes_in=%d overruns=%d "
                        "continuity=%d age=%.0fs"
                        % (source, was_alive, s.bytes_in, s.overruns,
                           s.continuity, time.time() - s.started))
        return {"ok": True, "stopped": 1, "was_alive": was_alive,
                "overruns": s.overruns, "continuity_errors": s.continuity,
                "bytes_in": s.bytes_in,
                "age_s": int(time.time() - s.started)}

    def key_for(self, source, mode="copy"):
        return hashlib.md5((source + ("|t" if mode == "transcode" else "")
                            ).encode("utf-8")).hexdigest()[:16]

    def ensure(self, source, protocol, mode="copy"):
        if mode == "transcode" and not ffmpeg_has_x264():
            mode = "copy"
        key = self.key_for(source, mode)
        with self.lock:
            if mode == "transcode":
                old = self.sessions.get(self.key_for(source, "copy"))
                if old is not None:
                    old.restarting = True
                    old.stop()
                    self.sessions.pop(self.key_for(source, "copy"), None)
            s = self.sessions.get(key)
            # R51-12: derived from the URL by the same function the session uses,
            # not from the caller's label (see session_protocol()).
            live = session_protocol(source, protocol) in ("rtsp", "udp")
            # P4 (round 46) - field report: "some channels still do not run".
            # The replacement test required `s.error is None`, so a session that
            # had recorded ANY error was cached for the rest of the process: the
            # same source answered the same HTTP 500 forever and the only way
            # back was restarting the app. On this head-end that is not a corner
            # case. A channel selected during the 45-60 s cold-group warm-up
            # records no-data; an HD feed that glitches on a weak cable records
            # a stall; both stayed dead afterwards even once the group flowed.
            # It also feeds P1: a permanently-500 channel drives the page's
            # error ladder on every attempt, which is what kept asking for VLC.
            # Verified by tools/smoke/test_p4_stale_error.py.
            stale = (s is not None and not s.alive() and s.error is not None
                     and s.error_at is not None
                     and (time.time() - s.error_at) > ERROR_RETRY_SECS)
            if (s is None or stale
                    or (live and not s.alive() and s.error is None
                        and not s.restarting)):
                # the age of the failure being replaced, taken BEFORE the
                # reassignment: the new session has no error_at of its own.
                aged = (time.time() - s.error_at) if stale else 0.0
                if s is not None:
                    s.restarting = True
                    s.stop()
                # clean=stale ONLY: the live watchdog restart keeps its playlist
                # continuity (hls.js would stall on a media-sequence reset), the
                # retry after a recorded failure must start from an empty dir.
                s = StreamSession(key, source, protocol, mode, clean=stale)
                self._apply_tier_hint(s)
                self.sessions[key] = s
                if stale:
                    append_log("STREAM retry %s: stale failure replaced after "
                               "%.0fs" % (source, aged))
                if not s.start():
                    return s
            s.last_use = time.time()
            victims = self._evict_lru(key)
        for v in victims:
            try:
                was = v.alive()
                v.stop()
                CONNECTION.note("stream %s: evicted to hold the live-session cap "
                                "at %d (alive=%s)" % (v.source, MAX_LIVE_SESSIONS, was))
            except Exception:
                pass
        return s

    def playlist_for(self, source, protocol, mode="copy"):
        s = self.ensure(source, protocol, mode)
        # wait briefly for the first playlist - but a session that already
        # failed (ffmpeg missing / exited) must answer at ONCE, not spin the
        # player for 15 more seconds before the overlay appears. Multicast
        # gets 80 s: a COLD group on the field head-end starts flowing ~45-60 s
        # after the first join (2026-11-30 captures), and the honest loader is
        # cheaper than an error page that lands exactly when the group warms.
        # A dead group answers in ~10 s anyway via the probe early-fail.
        waits = 320 if s.is_mc else 60
        for _ in range(waits):
            if os.path.exists(s.playlist) or s.error:
                break
            time.sleep(0.25)
        if not os.path.exists(s.playlist) and s.error is None:
            # 15 s and not one byte of media: give the failure a NAME so the
            # handler answers 500 and the player overlay appears at once -
            # an endless 404 "waiting" is what kept the screen silently black.
            rc = s.proc.poll() if s.proc is not None else None
            if rc is not None:
                # R53: name the OS cap HERE too. This handler-side writer and
                # check()'s death branch race to set the first error, and the
                # `if not self.error` guard means the winner is the only one
                # the resident ever reads - so a writer that forgets
                # rcvbuf_note() silently deletes the P2 diagnosis (measured:
                # test_p2 part 5 failed on exactly this race). The no-data
                # branch below already appended it; the exit branch now does.
                s.error = ("ffmpeg exited (%s) before any media: %s%s"
                           % (rc, " | ".join(list(s.log)[-3:]) or "no output",
                              s.rcvbuf_note()))
            else:
                s.error = ("no-data: nothing arrived from the source in %d s "
                           "(ffmpeg still waiting on it)%s"
                           % (waits // 4, s.rcvbuf_note()))
        return s

    def maintain(self):
        """Called by the APK's 5 s maintenance loop (app_loop). check() used
        to have NO caller at all - sessions died or stalled and nothing ever
        looked at them again."""
        with self.lock:
            sessions = list(self.sessions.values())
        for s in sessions:
            try:
                s.check()
            except Exception:
                pass

    def status(self):
        with self.lock:
            return [{
                "key": s.key, "source": s.source, "protocol": s.protocol,
                "alive": s.alive(), "error": s.error,
                "age": int(time.time() - s.started),
                "codec": s.codec, "restarts": s.restarts,
                "restart_budget": s.restart_cap(),
                "restart_decay_secs": RESTART_DECAY_SECS,
                "secs_since_restart": (int(time.time() - s.last_restart_at)
                                       if s.last_restart_at else None),
                "overruns": s.overruns, "continuity_errors": s.continuity,
                "corrupt_lines": sum(s.corrupt.values()),
                "corrupt_detail": dict(s.corrupt),
                "transcode_tier": s.tier,
                "transcode_tier_name": TRANSCODE_TIERS[
                    min(s.tier, TRANSCODE_TIER_MAX)]["name"],
                "speed_last": s.speed_last,
                "bytes_in": s.bytes_in,
                "socket_timeout_s": s.socket_timeout_us() // 1000000,
                "stall_grace_s": s.stall_grace(),
                "idle_s": int(time.time() - s.last_use),
                "mode": s.mode, "escalated": s.escalated,
                "interlaced": s.interlaced, "deint": s.deint_name,
                "rcvbuf": s.rcvbuf,
                "log": list(s.log)[-6:],
            } for s in self.sessions.values()]


STREAMS = StreamEngine()


# A5 (round 39): choose_play_source() used to live here - a second,
# contradictory copy of the source-ordering rule with NO callers, reading a
# `_server_protocol` key that nothing ever wrote (so it always answered
# "rtsp"). The single implementation is pickSourceAll() in app/web/app.js,
# which now mirrors StyleOneTvLiveFragment$1.getPlayAddress() case by case:
# mscore/udp -> getUrl(), hls -> getHlsUrl(), http -> getHttpUrl().


def norm_media_url(u):
    """The field head-end once sent "udp:/@224.3.0.3:10003" - ONE slash.
    Left as-is it classifies as http and the channel can never play
    (external review of the 22:4x capture). Normalize the scheme."""
    if not u:
        return u
    return re.sub(r"^(udp|rtp):/+", lambda m: m.group(1) + "://", u)


# N1 (round 49 audit): /proxy?url= and /stream/play?src= hand a caller-supplied
# URL straight to urllib, and Python's default opener ships FileHandler,
# DataHandler and FTPHandler alongside the HTTP one. classify() has no file://
# branch, so it falls through to "http" and the URL is fetched anyway.
# Proven in-sandbox against a live backend: "file:///tmp/canary.m3u8" came back
# status 200 with the file's own bytes (the .m3u8 path), and "data:text/plain,x"
# echoed its payload; a non-.m3u8 file:// URL reached the reader too and only
# failed later on N2 below. The listener is loopback-only by default
# (launch.ps1:330 pins IPTV_HOST=127.0.0.1), so this is not LAN-exposed - but
# the kiosk browser renders head-end-pushed ad content, which makes an
# unrestricted fetch a confused deputy able to read the local disk (settings,
# MAC, backend.log) on the box's behalf. Nothing legitimate is lost: the app has
# ZERO file:// references, iptvUrl() always yields http(s), and local assets go
# through the separate /assets/img/ route.
PROXY_SCHEMES = ("http://", "https://")
PLAYBACK_SCHEMES = ("http://", "https://", "udp://", "rtp://", "rtsp://")


def playable_scheme(url, allow=PLAYBACK_SCHEMES):
    """True when `url` names a network source we may fetch or hand to ffmpeg.

    norm_media_url() runs FIRST: the field head-end once sent the single-slash
    "udp:/@224.3.0.3:10003", and gating the raw string would reject exactly the
    channel that normalisation was written to rescue.
    """
    u = norm_media_url(url or "").strip().lower()
    return u.startswith(allow)


def classify(url):
    u = norm_media_url(url or "").lower()
    if u.startswith("rtsp://"):
        return "rtsp"
    if u.startswith("udp://") or u.startswith("rtp://"):
        return "udp"
    if ".m3u8" in u:
        return "hls"
    if u.endswith(".ts") or "/ts" in u or u.startswith("http") and ".ts?" in u:
        return "mpegts"
    return "http"


def session_protocol(source, label=""):
    """The protocol a StreamSession will actually run with.

    A6 (round 39) made the URL the fact and the caller's label a hint inside
    StreamSession.__init__. R51-12 (external review, round 51) found the hint
    still driving ONE decision outside it: StreamEngine.ensure()'s `live` flag,
    which decides whether a dead session with no recorded error is replaced.
    /stream/play takes proto from the query string, so a hand-crafted request
    could keep a dead multicast session cached - the exact failure P4 was
    written to remove, reachable from the side nobody derived. One function now
    answers for both call sites, so the rule cannot drift again; for a source
    that is not a network URL it returns the label unchanged, which is what the
    session has always done.
    """
    s = norm_media_url(source or "")
    if s.startswith(("udp://", "rtp://")):
        return "udp"
    if s.startswith("rtsp://"):
        return "rtsp"
    if re.match(r"https?://", s, re.I):
        return classify(s)
    return label


def ts_url(rel):
    """C9/F3 (round 39): absolute URL on the head-end's timeshift server.

        "http://" + Settings.timeshiftServerIp + ":" + timeshiftServerPort
                  + "/" + <relative path from the bean>

    The APK builds this twice from the same pair of settings:
      RecPlayerActivity.playRecProg():307   -> RecordType.getUrl()   (playback)
      RecRecordListAdapter.convert():20-25  -> RecordType.getBgImg() (cover art,
      StyleThreeProgramRecAdapter:10-11        loaded by Glide)
    The port used to probe a list of guessed path templates instead
    (TS_PATH_CANDIDATES); the head-end already publishes host and port in
    GetSettings, so build it the way the APK does and keep the probe only as
    the fallback for deployments that publish nothing."""
    rel = str(rel or "").strip()
    if not rel:
        return ""
    if rel.startswith(("http://", "https://", "rtsp://", "udp://", "rtp://")):
        return rel
    ss = CONNECTION.state().get("server_settings") or {}
    ip = str(ss.get("timeshiftServerIp")
             or SETTINGS.get("_srv_timeshiftServerIp")
             or SETTINGS.get("server_ip") or "")
    if not ip:
        return ""
    try:
        port = int(ss.get("timeshiftServerPort")
                   or SETTINGS.get("_srv_timeshiftServerPort") or 8060)
    except Exception:
        port = 8060
    return "http://%s:%d/%s" % (ip, port, rel.lstrip("/"))


def rec_url(item):
    """Play URL of a recorded / timeshift programme (RecordType.url)."""
    if not isinstance(item, dict):
        return ""
    return ts_url(item.get("url"))


def enrich_rec(res):
    """Attach playUrl (RecordType.url) and bgImgUrl (RecordType.bgImg) to every
    bean of a GetRecTV / GetRecProgram / GetEpgRecProgram answer, both built
    from the head-end's own timeshiftServerIp:Port, so the UI can play records
    and show their cover art without guessing."""
    if isinstance(res, dict):
        if res.get("url") and not res.get("playUrl"):
            u = rec_url(res)
            if u:
                res["playUrl"] = u
        if res.get("bgImg") and not res.get("bgImgUrl"):
            b = ts_url(res.get("bgImg"))
            if b:
                res["bgImgUrl"] = b
        for v in list(res.values()):
            if isinstance(v, (dict, list)):
                enrich_rec(v)
    elif isinstance(res, list):
        for b in res:
            if isinstance(b, (dict, list)):
                enrich_rec(b)
    return res


# C8 (round 39): /api/call could only reach Api.get_* methods, so the endpoints
# whose APK call sites are NOT "getters" were unreachable from the UI -
# UpdateRoomInfo (SettingsActivity:294) above all. The APK's own HttpUtil
# exposes every tag from every Activity, so resolve `ep` as get_<ep> first and
# then as a bare Api method - but only one from this allow-list, which is
# exactly the set of non-getter WebTag calls in the decompiled app. Anything
# else (`mac`, `_m`, future helpers) is not an endpoint and stays unreachable.
API_WRITE_EPS = frozenset({
    "update_room_info", "update_client", "add_vod_record", "update_vod_click",
    "add_adv_history", "add_food_order", "add_goods_order",
    "add_checkout_order", "add_consume",
})


def dispatch_api_call(ep, params):
    """Returns (status, payload). status 200 on success, 404 unknown, 502 error."""
    ep = str(ep or "")
    params = {(PARAM_ALIAS.get(k, k) if k not in ("ep",) else k): v
              for k, v in (params or {}).items()}
    params.pop("ep", None)
    fn = getattr(API, "get_" + ep, None)
    if not callable(fn) and ep in API_WRITE_EPS:
        fn = getattr(API, ep, None)
    if not callable(fn):
        return 404, {"error": "unknown endpoint"}
    try:
        res = fn(**params) if params else fn()
    except Exception as e:
        return 502, {"error": str(e)}
    if ep == "live_tv" and isinstance(res, list):
        schedule_multicast_probe(res)
        if time.time() - TIMESHIFT["at"] > 300:
            probe_timeshift_background()
        if TIMESHIFT["tmpl"]:
            for b in res:
                if isinstance(b, dict) and not b.get("hlsUrl"):
                    n = b.get("number") or b.get("id")
                    if n is not None:
                        b["hlsUrl"] = TIMESHIFT["tmpl"].replace("{n}", str(n))
    if ep in ("rec_tv", "rec_program", "epg_rec_program"):
        enrich_rec(res)
    return 200, res


# --------------------------------------------------------------------------- #
# Minimal RFC-6455 WebSocket client (volume + program control channels)
# --------------------------------------------------------------------------- #
class WsClient(threading.Thread):
    def __init__(self, url, on_message=None, headers=None, heartbeat=20.0,
                 name="ws", on_open=None):
        super(WsClient, self).__init__(daemon=True)
        self.url = url
        self.on_message = on_message
        # G7: WebSocketService$1.onOpen():33-40 calls sendMsg() the moment the
        # handshake succeeds, so the manager needs an open hook to ack with.
        self.on_open = on_open
        self.headers = headers or {}
        self.heartbeat = heartbeat
        self.name = name
        self.sock = None
        self.connected = False
        self.stop_flag = False
        self._rbuf = b""        # G11: bytes read past the handshake terminator

    def _connect(self):
        p = urllib.parse.urlsplit(self.url)
        host = p.hostname
        port = p.port or 80
        self.sock = socket.create_connection((host, port), timeout=8)
        key = base64.b64encode(os.urandom(16)).decode()
        path = p.path or "/"
        if p.query:
            path += "?" + p.query
        req = ["GET %s HTTP/1.1" % path,
               "Host: %s:%d" % (host, port),
               "Upgrade: websocket",
               "Connection: Upgrade",
               "Sec-WebSocket-Key: %s" % key,
               "Sec-WebSocket-Version: 13"]
        for k, v in self.headers.items():
            req.append("%s: %s" % (k, v))
        self.sock.sendall(("\r\n".join(req) + "\r\n\r\n").encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise IOError("ws handshake closed")
            resp += chunk
        if b"101" not in resp.split(b"\r\n")[0]:
            raise IOError("ws handshake refused")
        # G11: recv(4096) can return the 101 response AND the first WebSocket
        # frame in one read - a head-end that pushes a command straight after
        # the upgrade does exactly that. Those trailing bytes used to be thrown
        # away, silently losing the first control message; carry them into the
        # frame reader instead.
        self._rbuf = resp.split(b"\r\n\r\n", 1)[1]
        self.connected = True
        if self.on_open:
            try:
                self.on_open()
            except Exception:
                pass

    def _recv_exact(self, n):
        buf = b""
        # G11: drain whatever the handshake read over-consumed first.
        if self._rbuf:
            take = self._rbuf[:n]
            self._rbuf = self._rbuf[len(take):]
            buf += take
        while len(buf) < n:
            c = self.sock.recv(n - len(buf))
            if not c:
                raise IOError("ws closed")
            buf += c
        return buf

    def _read_frame(self):
        h = self._recv_exact(2)
        op = h[0] & 0x0F
        masked = h[1] & 0x80
        ln = h[1] & 0x7F
        if ln == 126:
            ln = struct.unpack(">H", self._recv_exact(2))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", self._recv_exact(8))[0]
        mask = self._recv_exact(4) if masked else None
        payload = self._recv_exact(ln) if ln else b""
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        return op, payload

    def send_text(self, text):
        if not self.connected:
            return
        data = text.encode("utf-8")
        self._send_frame(0x81, data)

    def _send_frame(self, first, data):
        """G9: a ping must be answered with a PONG (opcode 0xA), not with an
        empty TEXT frame - the previous code replied to every server ping with
        a zero-length text message, which a strict head-end reads as garbage."""
        if not self.connected:
            return
        header = bytearray([first])
        n = len(data)
        mask = os.urandom(4)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        try:
            self.sock.sendall(bytes(header) + body)
        except Exception:
            self.connected = False

    def run(self):
        while not self.stop_flag:
            try:
                self._connect()
                last_hb = time.time()
                while not self.stop_flag:
                    self.sock.settimeout(1.0)
                    try:
                        op, payload = self._read_frame()
                    except socket.timeout:
                        if time.time() - last_hb > self.heartbeat:
                            self.send_text('{"type":"ping"}')
                            last_hb = time.time()
                        continue
                    if op == 0x8:
                        break
                    if op == 0x9:  # ping -> pong
                        self._send_frame(0x8A, b"")
                        continue
                    if op == 0xA:  # pong: no heartbeat owed
                        last_hb = time.time()
                        continue
                    if op in (0x1, 0x0) and payload:
                        last_hb = time.time()
                        if self.on_message:
                            try:
                                self.on_message(payload.decode("utf-8", "replace"))
                            except Exception:
                                pass
            except Exception:
                self.connected = False
            self.connected = False
            if not self.stop_flag:
                time.sleep(5)

    def stop(self):
        self.stop_flag = True
        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass


class WsManager(object):
    """Runs both Android WebSocket services.

    Round 39 (G7-G10) rewrote this class against the decompiled sources:
      WebSocketService.initSocketClient():138-153  ws://{serAddress}/dx-admin/websocket/{mac}
        headers hotel_id=1001, room_number=1001 (both LITERAL, :150-151)
        schema  WebSocketRecvDataBean{control_type:int, type:String, value:String}
        onOpen  -> sendMsg() (:37); onMessage -> sendMsg() then dealPrgData()
                  (WebSocketService$1:19-28)
        ack     WebSocketSendDataBean{status:200, msg:"成功",
                  hotelId:"201", roomNumber:"8688"} (:187-197)
        dealPrgData():68-102 dispatches on getType() COMPARED WITH
                  contentEquals("1")/"2"/"3" - i.e. a STRING, not an int.
                  "1" live channel change, "2" VOD (logged only), "3" volume.
      VolumeWebSocketService.initSocketClient():81-95
        ws://{serAddress}/iptv2/websocket/{URLEncoder.encode(roomNumber)}
        schema  VolWebSocketBean{mute:boolean, roomNumber:String, type:int}
        onMessage applies the value ONLY when it differs from the current mute
                  flag (VolumeWebSocketService$1:24-29).
    """

    ACK = json.dumps({"status": 200, "msg": "\u6210\u529f",
                      "hotelId": "201", "roomNumber": "8688"},
                     ensure_ascii=False)

    def __init__(self):
        self.prg = None
        self.vol = None
        self.volume = 45
        self.muted = False
        # dealVolumeData():122-124 keeps the pre-mute level so that "off"
        # restores it instead of unmuting to whatever was last set.
        self._pre_mute_volume = 45
        self.listeners = []
        # G10: the browser cannot hold a socket to the head-end, so control
        # messages are queued here and drained through /api/ws/events.
        self.events = collections.deque(maxlen=100)
        self.event_seq = 0
        self.lock = threading.RLock()

    def add_listener(self, fn):
        self.listeners.append(fn)

    def _emit(self, kind, payload):
        for fn in list(self.listeners):
            try:
                fn(kind, payload)
            except Exception:
                pass
        try:
            with self.lock:
                self.event_seq += 1
                payload = dict(payload) if isinstance(payload, dict) else {"raw": payload}
                payload["kind"] = kind
                payload["seq"] = self.event_seq
                self.events.append(payload)
        except Exception:
            pass

    def drain_events(self, after=0):
        """/api/ws/events?after=N -> every queued control message with seq > N."""
        with self.lock:
            out = [e for e in self.events if e.get("seq", 0) > (after or 0)]
            return {"events": out, "seq": self.event_seq}

    def _ack(self, client):
        """G7: sendMsg() is called on open AND after every inbound frame."""
        try:
            if client is not None:
                client.send_text(self.ACK)
        except Exception:
            pass

    def _on_prg(self, text):
        """WebSocketService$1.onMessage():13-31 -> dealPrgData():68-102."""
        self._ack(self.prg)
        try:
            msg = json.loads(text)
        except Exception:
            return
        if not isinstance(msg, dict):
            return
        # getType() is a String in the bean, so compare as a string; a numeric
        # JSON value is normalised rather than dropped.
        t = str(msg.get("type", ""))
        ctl = msg.get("control_type", 0)
        try:
            ctl = int(ctl)
        except Exception:
            ctl = 0
        val = msg.get("value", "")
        if t == "1":
            # "语音控制直播" - force a channel change. LivePlayerActivity:774-791
            # reads value as dest_prg_info: an integer means channel NUMBER
            # (1-based, converted to a 0-based position, with -1 clamped to 0),
            # anything else is a channel NAME.
            num = None
            try:
                num = int(str(val).strip())
            except Exception:
                num = None
            ev = {"control_type": ctl, "value": val,
                  "channel_number": None if num is None else max(0, num - 1),
                  "channel_name": None if num is not None else str(val)}
            self._emit("prg", ev)
        elif t == "3":
            # "语音控制音量" -> dealVolumeData():104-134, dispatched by
            # control_type (NOT by type, which is always "3" here).
            self._apply_volume(ctl, val)
        else:
            # t == "2" is VOD control and the APK only logs it (:76-78); every
            # other value is unhandled there too. Surface it for diagnostics
            # instead of swallowing it silently.
            self._emit("prg_other", {"type": t, "control_type": ctl, "value": val})

    def _apply_volume(self, ctl, val):
        """dealVolumeData():104-134. value is a String; isIntegerValue() gates
        the arithmetic cases, and case 3 compares against "on"/"off"."""
        s = "" if val is None else str(val).strip()
        try:
            n = int(s)
            numeric = True
        except Exception:
            n = 0
            numeric = False
        v = self.volume
        if ctl == 1 and numeric:
            v = v + n
        elif ctl == 2:
            v = v - n
        elif ctl == 3:
            if s == "on":
                self._pre_mute_volume = v
                v = 0
                self.muted = True
            elif s == "off":
                v = self._pre_mute_volume
                self.muted = False
        elif ctl == 4 and numeric:
            v = n
        self.volume = max(0, min(100, v))
        # G12: dealVolumeData() ends with setStreamVolume(..., currentVolume)
        # and keeps no separate mute flag - muting IS volume 0 with the old
        # level remembered. So an explicit non-zero level arriving while the
        # room is muted must make it audible again; leaving muted=True here
        # reported "volume 55" to the UI while the player stayed silent.
        if ctl != 3 and self.volume > 0:
            self.muted = False
            self._pre_mute_volume = self.volume
        self._emit("vol", {"volume": self.volume, "muted": self.muted,
                           "control_type": ctl})

    def _on_vol(self, text):
        """VolumeWebSocketService$1.onMessage():13-31 - a DIFFERENT schema from
        the program channel: VolWebSocketBean{mute, roomNumber, type}. G8: the
        port used to parse control_type/value here, which never matched, so the
        whole room-volume socket was inert."""
        try:
            msg = json.loads(text)
        except Exception:
            return
        if not isinstance(msg, dict) or "mute" not in msg:
            return
        try:
            m = bool(msg.get("mute"))
        except Exception:
            return
        # :24 - "if (mute == current) return": a repeated state is ignored.
        if m == self.muted:
            return
        self.muted = m
        if m:
            self._pre_mute_volume = self.volume
            self.volume = 0
        else:
            self.volume = self._pre_mute_volume
        self._emit("vol", {"volume": self.volume, "muted": self.muted,
                           "room": msg.get("roomNumber", ""),
                           "type": msg.get("type", 0)})

    def start(self):
        with self.lock:
            if self.prg is None or not self.prg.is_alive():
                url = "ws://%s/dx-admin/websocket/%s" % (
                    SETTINGS.ser_address(), SETTINGS.get("device_mac"))
                self.prg = WsClient(url, on_message=self._on_prg, headers={
                    "hotel_id": "1001", "room_number": "1001"}, name="prg",
                    on_open=lambda: self._ack(self.prg))
                self.prg.start()
            room = SETTINGS.get("iptv_room_number")
            if room and (self.vol is None or not self.vol.is_alive()):
                url = "ws://%s/iptv2/websocket/%s" % (
                    SETTINGS.ser_address(), urllib.parse.quote(str(room)))
                self.vol = WsClient(url, on_message=self._on_vol, name="vol")
                self.vol.start()

    def stop(self):
        with self.lock:
            for c in (self.prg, self.vol):
                if c:
                    c.stop()
            self.prg = self.vol = None


WS = WsManager()

# --------------------------------------------------------------------------- #
# Local HTTP server (web UI + API proxy + stream proxy/remux)
# --------------------------------------------------------------------------- #
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".m3u8": "application/vnd.apple.mpegurl",
    ".ts": "video/mp2t",
    ".mp4": "video/mp4",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "PARDIK-IPTV-Win"

    def log_message(self, *a):
        pass

    # ---- helpers ----
    def _send(self, code, body, ctype="application/json; charset=utf-8",
              extra=None, stream=None, length=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if stream is not None:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self._pump(stream)
            return
        if length is not None:
            self.send_header("Content-Length", str(length))
        else:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _pump(self, gen):
        try:
            for chunk in gen:
                if not chunk:
                    continue
                self.wfile.write(("%x\r\n" % len(chunk)).encode())
                self.wfile.write(chunk)
                self.wfile.write(b"\r\n")
        except Exception:
            pass
        finally:
            try:
                self.wfile.write(b"0\r\n\r\n")
            except Exception:
                pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    # ---- local-API origin gate (external review item د‑۱, round 50) ----
    def _host_name(self):
        """The Host header's host, without any port, IPv6 brackets stripped."""
        h = (self.headers.get("Host") or "").strip().lower()
        if h.startswith("["):
            return h.split("]", 1)[0].lstrip("[")
        return h.rsplit(":", 1)[0] if ":" in h else h

    def _origin_refusal(self):
        """Why this request's Origin is not ours - "" when it is acceptable.

        This listener is loopback-only (IPTV_HOST defaults to 127.0.0.1 and
        install/launch.ps1:330 pins it), which stops the LAN but not the browser
        on the same machine - and that browser is a guest's, pointed at the open
        internet. Any page it visits can address 127.0.0.1:8787 directly.

        Two facts made that worse than a plain CSRF. do_OPTIONS answered every
        preflight with Access-Control-Allow-Origin: * plus Allow-Headers: *, so
        a cross-origin page was actively GRANTED permission to POST
        application/json here; and do_POST parses the body with json.loads
        whatever the Content-Type, so even a "simple" text/plain POST - no
        preflight at all - reached every state-changing route, /api/settings
        included. A guest page could therefore move the box to a rogue head-end.
        Reading responses was already impossible: _send() sets no
        Access-Control-Allow-Origin, so only the write half was open - which is
        the half that can take the picture away.

        The rule is the narrow one this deployment can prove. The page is served
        by this same listener (do_GET routes "/" and "/web/"), the launcher opens
        it as http://127.0.0.1:<port>/ in Edge --app mode, so a real request has
        either no Origin (a same-origin GET, a media element, VLC, PowerShell's
        Invoke-LocalApi, curl) or a loopback Origin. Anything else is refused.
        An Origin whose host equals the Host we were reached by is also accepted,
        so a reverse-proxied or previewed deployment keeps working - that clause
        is why this is not a plain loopback allowlist.

        Deliberately NOT done: a Host-header allowlist, which is the only thing
        that would also close DNS rebinding (a page whose domain resolves to
        127.0.0.1 arrives with matching Host and Origin, so it passes every rule
        above and is same-origin for CORS purposes). A wrong Host verdict returns
        403 for the CHANNEL LIST as well, i.e. it would take the whole app down
        rather than one request, so it is recorded in the register as an open
        item with its safe shape instead of being guessed at here.
        """
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return ""                       # not a browser, or a same-origin GET
        if origin.lower() == "null":
            # A sandboxed iframe on any website sends exactly this, so accepting
            # it would leave the hole open. Nothing in this deployment produces
            # it: the launcher opens an http:// URL, never file://.
            return "Origin: null (sandboxed or file:// context)"
        try:
            oh = (urllib.parse.urlsplit(origin).hostname or "").lower()
        except Exception:
            oh = ""
        if not oh:
            return "Origin without a host: %r" % origin[:80]
        if oh in ("127.0.0.1", "localhost", "::1"):
            return ""
        if oh == self._host_name():
            return ""                       # same-origin behind a proxy/preview
        return "cross-origin request from %r" % origin[:120]

    def _refuse_origin(self, why):
        append_log("blocked %s %s: %s" % (self.command, self.path[:120], why))
        self._json({"ok": False, "error": "forbidden", "reason": why}, code=403)

    # ---- routing ----
    def do_GET(self):
        why = self._origin_refusal()
        if why:
            return self._refuse_origin(why)
        u = urllib.parse.urlsplit(self.path)
        path = u.path
        q = urllib.parse.parse_qs(u.query)
        try:
            if path == "/" or path == "/index.html":
                return self._static_file(os.path.join(WEB_DIR, "index.html"))
            if path.startswith("/web/"):
                return self._static_file(os.path.join(WEB_DIR, path[5:]))
            if path.startswith("/assets/img/"):
                return self._app_image(path[len("/assets/img/"):])
            if path == "/api/build":
                # Identity probe for the launcher: three keys, zero machine
                # state. The field photo of 2026-11-21 21:10 proved why this
                # must exist: /api/config below 500s when ANY one of its
                # fifteen live sections throws on an odd machine (registry
                # autostart query, exotic adapter, half-loaded m3u ...), and
                # PowerShell's suppressed error then reads as build '' -
                # after which the launcher killed its OWN healthy backend
                # and ended in a FATAL that named the wrong suspect.
                return self._json({"build": BUILD_STAMP,
                                   "version": APP_VERSION_NAME,
                                   "mode": APP_MODE})
            if path == "/api/config":
                ss = CONNECTION.state().get("server_settings") or {}
                cfg = {"version": APP_VERSION_NAME,
                       "version_code": APP_VERSION_CODE,
                       "build": BUILD_STAMP,
                       "mode": APP_MODE,
                       "branding": BRANDING[APP_MODE]}

                def _sec(key, fn, default):
                    # One broken section must never take the whole response
                    # down: the UI and the launcher both read config partly,
                    # and a 500 here used to look identical to "no backend".
                    try:
                        cfg[key] = fn()
                    except Exception as e:
                        cfg[key] = default
                        cfg.setdefault("_config_errors", {})[key] = repr(e)
                _sec("settings",
                     lambda: {k: v for k, v in SETTINGS.d.items()
                              if k != "password"}, {})
                # P4 (round 46): how long a recorded stream failure blocks a
                # retry of the same source. Published so the diagnose overlay
                # and tools/smoke/test_p4_stale_error.py follow the shipped
                # constant instead of hardcoding a number that can drift.
                _sec("error_retry_secs", lambda: int(ERROR_RETRY_SECS), 20)
                _sec("server", lambda: {
                    "address": SETTINGS.address(),
                    # A1 (round 39): report what the head-end ORDERED in
                    # GetSettings instead of the bean default "rtsp" - the
                    # pickers, the loader hint and the overlay all read this.
                    "protocol": str(ss.get("protocol")
                                    or SETTINGS.get("_server_protocol")
                                    or "").strip().lower(),
                    "traffic_save_mode": bool(ss.get("trafficSaveMode")),
                    "player_flag": ss.get("playerFlag"),
                    "tf_player_flag": ss.get("tfPlayerFlag"),
                    "timeout": ss.get("timeout"),
                    "stream_media": "%s:%s" % (ss.get("streamMediaIp") or "?",
                                               ss.get("streamMediaPort") or "?"),
                    "timeshift_server": "%s:%s" % (
                        ss.get("timeshiftServerIp") or "?",
                        ss.get("timeshiftServerPort") or "?"),
                    "epg": bool(ss.get("epg")),
                    "show_package": bool(ss.get("showPackage")),
                    "settings_keys": len(ss)}, {})
                _sec("local_ip", detect_local_ip, "")
                _sec("mac", lambda: {
                    # R51-9/R51-10: the value in use, what detection saw, which
                    # strategy named the adapter, and whether a human overrode
                    # it. "The MAC is wrong" is otherwise unanswerable from the
                    # field, because the box reports one value and the adapter
                    # list another with nothing connecting them.
                    "in_use": SETTINGS.get("device_mac"),
                    "detected": SETTINGS.get("device_mac_detected"),
                    "manual_override": bool(SETTINGS.get("device_mac_manual")),
                    "source": SETTINGS.get("device_mac_source") or "",
                    "iface": NETWORK.get("iface", ""),
                    "iface_kind": NETWORK.get("kind", ""),
                    "ip": NETWORK.get("ip", ""),
                    "adapters": [{"name": a.get("name"), "mac": a.get("mac"),
                                  "kind": a.get("kind"), "up": a.get("up"),
                                  "ips": a.get("ips") or []}
                                 for a in (NETWORK.get("interfaces") or [])]},
                    "")
                _sec("ffmpeg", lambda: bool(find_ffmpeg()), False)
                _sec("ffmpeg_fetch", ffmpeg_fetch_state, {})
                _sec("streams", STREAMS.status, {})
                _sec("ws", lambda: {
                    "prg": bool(WS.prg and WS.prg.connected),
                    "vol": bool(WS.vol and WS.vol.connected),
                    "volume": WS.volume, "muted": WS.muted}, {})
                # v2.7.2.06 additions
                _sec("vlc_installed", lambda: bool(find_vlc()), False)
                _sec("vlc_fetch", vlc_fetch_state, {})
                _sec("multicast", lambda: dict(MULTICAST), {})
                _sec("autostart", autostart_state, False)
                _sec("apps_selected",
                     lambda: load_apps().get("selected", []), [])
                # residential deployment (Pardik / Ronika Palace Kahak)
                _sec("network", lambda: {k: NETWORK.get(k) for k in
                                         ("mac", "iface", "kind", "ip",
                                          "wired", "mac_source")}, {})
                _sec("m3u", lambda: {k: v for k, v in
                                     m3u_public(load_m3u()).items()
                                     if k != "channels"}, {})
                # connection handshake (BaseApplication / PingServerActivity)
                _sec("connection", lambda: {
                    k: v for k, v in CONNECTION.state().items()
                    if k not in ("log", "sweep_log", "client",
                                 "server_settings")}, {})
                # mscore transmit handshake state (2026-11-29): the player
                # overlay reads this to show "mscore handshake: ready=… polls=…"
                _sec("mscore", lambda: dict(MSCORE), {})
                return self._json(cfg)
            if path == "/api/mcast":
                # A4 (round 39): tiny and always fresh. /api/config is fetched
                # at boot, but the multicast probe only runs when a channel
                # list loads - so the player asks HERE, immediately before it
                # orders its candidate sources, and the ordering sees the
                # liveness of this minute instead of the one at boot.
                ss = CONNECTION.state().get("server_settings") or {}
                return self._json({
                    "multicast": dict(MULTICAST),
                    "protocol": str(ss.get("protocol")
                                    or SETTINGS.get("_server_protocol")
                                    or "").strip().lower(),
                    "traffic_save_mode": bool(ss.get("trafficSaveMode")),
                    "mscore": dict(MSCORE),
                    "ffmpeg": bool(find_ffmpeg()),
                    "vlc_installed": bool(find_vlc()),
                    "ts": time.time()})
            if path == "/api/network":
                global NETWORK
                NETWORK = detect_network()
                # R51-10: the same override-respecting write as at startup. This
                # route recomputes the identity synchronously, so it was the
                # second place a technician's explicit MAC could be silently
                # overwritten - one implementation, two call sites.
                apply_detected_mac(SETTINGS.d, NETWORK.get("mac"))
                SETTINGS.d["device_iface"] = NETWORK.get("iface", "")
                SETTINGS.d["device_iface_kind"] = NETWORK.get("kind", "unknown")
                SETTINGS.d["device_mac_source"] = NETWORK.get("mac_source", "")
                SETTINGS.save()
                return self._json({"ok": True, "network": NETWORK})
            if path == "/api/update/check":
                return self._json(update_check())
            if path == "/api/vlc/status":
                return self._json(vlc_fetch_state())
            if path == "/api/ffmpeg/status":
                return self._json(ffmpeg_fetch_state())
            if path == "/api/ws/events":
                # G10: the browser polls this to receive the head-end's remote
                # control (force channel change / room volume). after = last seq.
                # NOTE: this must live in do_GET - the UI fetches it, and a copy
                # accidentally placed in do_POST answers 404 to every poll.
                try:
                    after = int((q.get("after") or ["0"])[0])
                except Exception:
                    after = 0
                return self._json(WS.drain_events(after))
            if path == "/api/connection":
                # BaseApplication.isConnected() + PingServerActivity state: the
                # UI reads this to know whether the live-TV menu may open.
                return self._json(CONNECTION.state())
            if path == "/api/fw_state":
                return self._json(fw_state())
            if path == "/api/diagnose":
                return self._json(diagnose())
            if path == "/api/streams":
                # the player overlay reads session error/codec/restarts/log
                # from here; without this route every diagnosis line in the
                # overlay was silently empty.
                return self._json(STREAMS.status())
            if path == "/api/udpstats":
                # R58: kernel UDP InErrors total + delta since the previous
                # poll (null off Windows). /api/streams keeps its list shape
                # on purpose - this counter is box-wide, not per-session, so
                # it gets its own route instead of breaking every consumer
                # of the array (app.js loss monitor, FIELD_DIAG, test_r51).
                return self._json(STREAMS._udp_track() or {})
            if path == "/api/m3u":
                d = load_m3u()
                if q.get("refresh", ["0"])[0] in ("1", "true"):
                    d = refresh_m3u(d)
                return self._json(m3u_public(d))
            if path == "/api/apps":
                store = load_apps()
                return self._json({
                    "installed": installed_apps(),
                    "selected": store.get("selected", []),
                    "custom": store.get("custom", []),
                })
            if path == "/api/autostart":
                return self._json({"enabled": autostart_state()})
            if path == "/api/call":
                ep = q.get("ep", [""])[0]
                params = {PARAM_ALIAS.get(k, k): v[0] for k, v in q.items() if k != "ep"}
                st, payload = dispatch_api_call(ep, params)
                return self._json(payload, st)
            if path == "/api/raw":
                rp = q.get("path", [""])[0]
                # N7: a raw head-end diagnostic. Nothing in the product calls it
                # (its only reference in the whole tree is this route), so it is
                # kept because a field technician may still want it - but it no
                # longer accepts a string that reinterprets the address it is
                # appended to. Query strings stay legal here: fetching
                # /iptv2/GetLiveTV?mac=... is the point of the endpoint.
                safe, why = safe_headend_path(rp, allow_query=True)
                if safe is None:
                    append_log("RAW blocked path %r: %s" % (rp[:80], why))
                    return self._json({"error": "blocked path: " + why}, 400)
                try:
                    data, ctype, st = api_get_raw(safe, timeout=15)
                    return self._send(st, data, ctype or "application/octet-stream")
                except Exception as e:
                    return self._json({"error": str(e)}, 502)
            if path == "/api/img":
                rel = q.get("path", [""])[0]
                # N7: the page's imgUrl() only ever passes an asset path like
                # "res/adv/a113.png", so a query string is never legitimate here.
                safe, why = safe_headend_path(rel)
                if safe is None:
                    append_log("IMG blocked path %r: %s" % (rel[:80], why))
                    return self._send(404, b"", "text/plain")
                try:
                    data, ctype, st = api_get_raw("/iptv2/manager" + safe, timeout=15)
                    return self._send(st, data, ctype or "image/jpeg")
                except Exception:
                    return self._send(404, b"", "text/plain")
            if path.startswith("/stream/"):
                return self._stream(path, q)
            if path == "/proxy":
                return self._proxy(q)
            return self._send(404, b'{"error":"not found"}')
        except BrokenPipeError:
            pass
        except Exception as e:
            try:
                self._json({"error": str(e)}, 500)
            except Exception:
                pass

    def do_POST(self):
        why = self._origin_refusal()
        if why:
            return self._refuse_origin(why)
        u = urllib.parse.urlsplit(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            data = {}
        if u.path == "/api/ffmpeg/ensure":
            # the player's "needs FFmpeg" banner asks the backend to fetch the
            # static build in the background (Python TLS, not PowerShell).
            return self._json(ensure_ffmpeg("player banner"))
        if u.path == "/api/stream/stop":
            # R51-4: the page says "I am no longer watching this source" - VLC
            # took it over, or the guest left the player. The scheme is checked
            # even though the value is only used as a dictionary key, because an
            # endpoint that accepts an arbitrary string as an identity is how
            # round 49's confused-deputy findings started.
            src = str((data or {}).get("src") or "")
            if not playable_scheme(src):
                return self._json({"ok": False, "error": "unplayable source"}, 400)
            mode = str((data or {}).get("mode") or "copy")
            resp = STREAMS.stop_source(src, mode)
            # R54: bytes_in 0 alone named the head-end as the culprit, but the
            # 2026-12-06 field proved a session can read nothing on a group the
            # diagnostic probe flows on (a join/path fault of this session, not
            # a silent head-end). Carry the probe's own number for the SAME
            # group so the guest-facing verdict can tell the two apart.
            if isinstance(resp, dict):
                pb = None
                for g in MULTICAST.get("groups") or []:
                    gu = g.get("url") or ""
                    if gu == src or norm_media_url(gu) == norm_media_url(src):
                        pb = g.get("bytes")
                        break
                resp["probe_bytes"] = pb
                resp["probe_at"] = MULTICAST.get("at") or 0.0
            return self._json(resp)
        if u.path == "/api/vlc/ensure":
            # the decode-failure panel offers portable VLC as the recovery
            # path for streams MSE cannot decode (HEVC above all).
            return self._json(ensure_vlc("player banner"))
        if u.path == "/api/update/apply":
            return self._json(update_apply())
        if u.path == "/api/call":
            # C8: POST twin of GET /api/call, for endpoints whose APK call site
            # sends a body - UpdateRoomInfo (SettingsActivity:294), AddFoodOrder,
            # AddGoodsOrder, AddCheckoutOrder, AddConsume, AddVodRecord...
            ep = str((data or {}).get("ep") or "")
            params = {k: v for k, v in (data or {}).items() if k != "ep"}
            st, payload = dispatch_api_call(ep, params)
            return self._json(payload, st)
        if u.path == "/api/live/start":
            name = str((data or {}).get("name") or "")
            rec = mscore_call("start", name)
            return self._json({"ready": rec["ready"], "raw": rec["raw"],
                               "error": rec["error"]})
        if u.path == "/api/live/status":
            name = str((data or {}).get("name") or "")
            rec = mscore_call("status", name)
            return self._json({"ready": rec["ready"], "raw": rec["raw"],
                               "error": rec["error"]})
        if u.path == "/api/register_firewall":
            return self._json(fw_spawn_uac())
        if u.path == "/api/player_report":
            append_log("PLAYER " + str(data.get("text") or "")[:300])
            return self._json({"ok": True})
        if u.path == "/api/settings":
            # SettingsActivity.onClick(): an IP field that contains letters is
            # checked as a domain, otherwise it must be a dotted quad; either
            # way a rejected value is not written and the caller is told why.
            bad = ""
            if "server_ip" in data:
                ip = str(data.get("server_ip") or "").strip()
                if has_letter(ip):
                    if not is_valid_domain(ip):
                        bad = "invalid_domain"
                elif not check_ipaddress(ip):
                    bad = "invalid_ip"
                if not bad:
                    data["other_server_ip"] = ip
            if bad:
                return self._json({"ok": False, "error": bad})
            changed_addr = any(k in data for k in ("server_ip", "server_port"))
            for k, v in data.items():
                SETTINGS.set(k, v)
            WS.start()
            if changed_addr:
                # a new address means a new handshake, exactly as after an announce
                CONNECTION.retry()
                return self._json({"ok": True, "connection": CONNECTION.state()})
            return self._json({"ok": True})
        if u.path == "/api/ws/start":
            WS.start()
            return self._json({"ok": True})

        if u.path == "/api/connection/retry":
            # Settings -> "reconnect": run the whole boot handshake again.
            return self._json({"ok": True, "connection": CONNECTION.retry()})
        if u.path == "/api/connection/skip":
            # PingServerActivity.onKeyDown(): any key leaves the boot screen and
            # calls openWelcomeActivity() with whatever the handshake produced.
            w = CONNECTION.skip_ping()
            return self._json({"ok": True, "welcome": w, "connection": CONNECTION.state()})
        if u.path == "/api/connection/sweep":
            threading.Thread(target=CONNECTION.sweep_for_head_end, daemon=True,
                             name="iptv-sweep-manual").start()
            return self._json({"ok": True, "connection": CONNECTION.state()})
        if u.path == "/api/connection/playing":
            # BaseApplication.curPlayingLiveProgramName - UpdateClient?name=...
            CONNECTION.cur_playing = str(data.get("name") or "")[:120]
            return self._json({"ok": True, "name": CONNECTION.cur_playing})
        if u.path == "/api/connection/announce":
            # The same adoption path as the UDP announce, for a head-end that
            # cannot broadcast (or an installer that already knows the address).
            ok = CONNECTION.discovery.adopt(data, "manual", "api")
            return self._json({"ok": bool(ok), "connection": CONNECTION.state()})
        if u.path == "/api/m3u":
            d = load_m3u()
            for k in ("url", "path", "text"):
                if k in data:
                    d[k] = str(data.get(k) or "").strip()
            if "enabled" in data:
                d["enabled"] = bool(data.get("enabled"))
            d = refresh_m3u(d)
            return self._json({"ok": True, "m3u": m3u_public(d)})
        if u.path == "/api/volume":
            if "volume" in data:
                WS.volume = max(0, min(100, int(data["volume"])))
            if "muted" in data:
                WS.muted = bool(data["muted"])
            return self._json({"volume": WS.volume, "muted": WS.muted})
        if u.path == "/api/apps":
            store = load_apps()
            if "select" in data:
                sel = [str(x) for x in (data.get("select") or [])]
                known = set(a["name"] for a in installed_apps())
                store["selected"] = [s for s in sel if s in known]
                save_apps(store)
                return self._json({"ok": True, "selected": store["selected"]})
            if "toggle" in data:
                name = str(data.get("toggle") or "")
                sel = store.get("selected", [])
                if name in sel:
                    sel.remove(name)
                else:
                    sel.append(name)
                store["selected"] = sel
                save_apps(store)
                return self._json({"ok": True, "selected": sel})
            if "add" in data:
                a = data.get("add") or {}
                name = (a.get("name") or "").strip()
                p = (a.get("path") or "").strip()
                if name and p:
                    custom = [c for c in store.get("custom", [])
                              if c.get("name") != name]
                    custom.append({"name": name, "path": p})
                    store["custom"] = custom
                    save_apps(store)
                    return self._json({"ok": True, "custom": custom})
                return self._json({"ok": False, "error": "name and path required"})
            if "remove" in data:
                name = str(data.get("remove") or "")
                store["custom"] = [c for c in store.get("custom", [])
                                   if c.get("name") != name]
                if name in store.get("selected", []):
                    store["selected"].remove(name)
                save_apps(store)
                return self._json({"ok": True})
            return self._json({"ok": False, "error": "nothing to do"})
        if u.path == "/api/launch":
            try:
                return self._json(launch_app(str(data.get("app") or "")))
            except Exception as e:
                return self._json({"ok": False, "error": str(e)})
        if u.path == "/api/external_player":
            # R52: eight page triggers reach this route and until now the log
            # could not say WHICH one opened a VLC window - the 2026-12-05
            # field saw "it cuts and VLC runs" with no way to tell an
            # automatic MSE-death hand-off from a pressed button. The page
            # now names its trigger in the body.
            CONNECTION.note("vlc hand-off requested: trigger=%s force=%s "
                            "url=%.80r"
                            % (str(data.get("trigger") or "?"),
                               bool(data.get("force")),
                               data.get("url") or ""))
            trig = str(data.get("trigger") or "")
            hurl = str(data.get("url") or "")
            # R54: an AUTOMATIC hand-off on multicast must not fire on a box
            # where VLC's own join would be blind - the page's fall-through
            # (transcode replay for an MSE death, the kept session behind a
            # stall panel) is the path that played the field's IRIB groups on
            # the ac6c76e control build. Deliberate triggers (the overlay
            # button, the panel button, the up-front setting, a freshly
            # installed VLC) stay unconditional: that is the resident asking.
            if trig in VLC_AUTO_TRIGGERS and hurl.startswith(("udp://", "rtp://")):
                blind, egress, flowed = vlc_mcast_blind()
                if blind:
                    CONNECTION.note("vlc hand-off DECLINED (trigger=%s): the OS "
                                    "routes unpinned multicast joins via %s "
                                    "while this box's multicast flows on %s - "
                                    "VLC would join blind, the internal player "
                                    "keeps the stream" % (trig, egress, flowed))
                    return self._json({
                        "ok": False, "installed": True,
                        "reason": "vlc_mcast_blind",
                        "egress": egress, "flowed": flowed,
                        "hint": "به VLC سپرده نشد: join مولتی‌کستِ VLC در این "
                                "ویندوز از رابطِ %s می‌گذرد ولی جریانِ این هداند "
                                "روی %s است؛ پخشِ داخلی ادامه می‌کند."
                                % (egress, flowed)})
            return self._json(play_with_vlc(hurl,
                                            data.get("title") or "",
                                            force=bool(data.get("force"))))
        # P1 (round 46): the page must be able to close the player it handed
        # the stream to. Without this, handing a channel to VLC and then zapping
        # to one that plays internally left VLC running behind the new channel.
        if u.path == "/api/external_player_stop":
            return self._json(vlc_stop(str(data.get("reason") or "")))
        if u.path == "/api/autostart":
            return self._json(set_autostart(bool(data.get("enabled"))))
        if u.path == "/api/post":
            ep = data.pop("ep", "")
            # F1c (round 39): this route resolved ANY Api attribute, so
            # ?ep=mac / ep=_m were callable from the page. Same allow-list as
            # /api/call now: get_<ep> first, then an API_WRITE_EPS member.
            st, payload = dispatch_api_call(ep, data)
            return self._json(payload, st)
        return self._send(404, b'{"error":"not found"}')

    # ---- static / images ----
    def _safe(self, base, rel):
        p = os.path.normpath(os.path.join(base, rel))
        if not p.startswith(os.path.normpath(base)):
            return None
        return p

    def _static_file(self, fp):
        fp = os.path.normpath(fp)
        if not fp.startswith(os.path.normpath(WEB_DIR)):
            return self._send(403, b"")
        if not os.path.isfile(fp):
            return self._send(404, b"")
        ext = os.path.splitext(fp)[1].lower()
        with open(fp, "rb") as f:
            data = f.read()
        return self._send(200, data, MIME.get(ext, "application/octet-stream"))

    def _app_image(self, name):
        idx = os.path.join(os.path.dirname(HERE), "app_assets", "img")
        fp = self._safe(idx, name)
        if not fp or not os.path.isfile(fp):
            return self._send(404, b"")
        ext = os.path.splitext(fp)[1].lower()
        with open(fp, "rb") as f:
            data = f.read()
        return self._send(200, data, MIME.get(ext, "image/png"))

    # ---- streams ----
    def _stream(self, path, q):
        m = re.match(r"^/stream/seg/([0-9a-f]{16})/(.+)$", path)
        if m:
            key, seg = m.group(1), m.group(2)
            with STREAMS.lock:
                s = STREAMS.sessions.get(key)
            if not s:
                return self._send(404, b"gone", "text/plain")
            s.last_use = time.time()
            fp = os.path.join(s.dir, os.path.basename(seg))
            if not os.path.isfile(fp):
                return self._send(404, b"gone", "text/plain")
            with open(fp, "rb") as f:
                data = f.read()
            return self._send(200, data, MIME[".ts"])
        # /stream/play?src=<url>&proto=<rtsp|hls|http|udp>
        src = q.get("src", [""])[0]
        if not playable_scheme(src):
            # N1 here too: this branch feeds ffmpeg as well as urllib, and
            # ffmpeg reads file:// just as happily. It also turns an empty src
            # into an honest 400 instead of a confusing 502 from urlopen("").
            append_log("STREAM blocked non-playable source: %.80r" % (src,))
            return self._json(
                {"error": "blocked: only http(s), udp, rtp and rtsp sources may "
                          "be played"}, 400)
        proto = (q.get("proto", [""])[0] or classify(src)).lower()
        kind = classify(src)
        if kind == "hls":
            return self._proxy_hls(src)
        if kind == "http" and not src.lower().endswith(".ts"):
            return self._proxy_http(src, self.headers.get("Range"))
        if kind in ("rtsp", "udp", "mpegts"):
            mode = (q.get("mode", [""])[0] or "copy").lower()
            s = STREAMS.playlist_for(src, proto,
                                     "transcode" if mode == "transcode"
                                     else "copy")
            if s.error:
                return self._json({"error": s.error}, 500)
            return self._serve_local_hls(s)
        return self._proxy_http(src, self.headers.get("Range"))

    def _serve_local_hls(self, session):
        fp = session.playlist
        if not os.path.isfile(fp):
            return self._send(404, b"waiting", "text/plain")
        with open(fp, "rb") as f:
            data = f.read()
        data = re.sub(rb"(seg\d+\.ts)",
                      lambda mm: b"/stream/seg/" + session.key.encode() + b"/" + mm.group(1),
                      data)
        return self._send(200, data, MIME[".m3u8"])

    def _proxy_hls(self, src):
        try:
            data, ctype, st = http_get(src, timeout=15, binary=True)
        except Exception as e:
            return self._json({"error": str(e)}, 502)
        base = src.rsplit("/", 1)[0] + "/"
        text = data.decode("utf-8", "replace")
        out = []
        for line in text.splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                out.append("/proxy?url=" + urllib.parse.quote(
                    urllib.parse.urljoin(base, s), safe=""))
            elif s.startswith("#EXT-X-KEY") or s.startswith("#EXT-X-MAP"):
                m = re.search(r'URI="([^"]+)"', s)
                if m:
                    absu = urllib.parse.urljoin(base, m.group(1))
                    s = s.replace(m.group(1), "/proxy?url=" +
                                  urllib.parse.quote(absu, safe=""))
                out.append(s)
            else:
                out.append(s)
        body = "\n".join(out).encode("utf-8")
        return self._send(200, body, MIME[".m3u8"])

    def _proxy_http(self, src, range_header):
        headers = {"User-Agent": "PARDIK-SMART-IPTV-Win"}
        if range_header:
            headers["Range"] = range_header
        try:
            req = urllib.request.Request(src, headers=headers)
            # External review item ج‑۱ (round 50): this is the ONLY media path
            # that used a raw urlopen(), and a raw urlopen consults the Windows
            # system proxy/PAC. Measured with a recording proxy in front of a
            # live origin: urlopen() sent the request to the proxy as an
            # absolute-URI GET and came back 502, while _NO_PROXY.open() reached
            # the origin directly and returned the bytes. The failure mode is the
            # worst kind for this product - every head-end API call goes through
            # _NO_PROXY and succeeds, so the app looks connected, lists channels
            # and shows EPG, while the picture never arrives. The module's own
            # policy comment above _NO_PROXY already said "pin the opener to
            # direct"; this site simply never followed it. The APK's OkHttp does
            # not consult a proxy for any of it either, so direct is also the
            # faithful behaviour.
            r = _NO_PROXY.open(req, timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        except Exception as e:
            return self._json({"error": str(e)}, 502)
        ctype = r.headers.get("Content-Type", "application/octet-stream")
        # N2: same None-status trap as http_get(). The body below is sent
        # chunked, so Content-Length must NOT be forwarded (RFC 7230 forbids
        # both) - the old `clen` read was dead code that only implied
        # otherwise. HTTPError carries .code, addinfourl may carry .status,
        # and a file:// handler carries neither with a value.
        code = int(getattr(r, "status", None) or getattr(r, "code", None) or 200)
        extra = {}
        if r.headers.get("Accept-Ranges"):
            extra["Accept-Ranges"] = r.headers.get("Accept-Ranges")
        if r.headers.get("Content-Range"):
            extra["Content-Range"] = r.headers.get("Content-Range")

        def gen():
            while True:
                chunk = r.read(128 * 1024)
                if not chunk:
                    break
                yield chunk
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        for k, v in extra.items():
            self.send_header(k, v)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        self._pump(gen())
        return None

    def _proxy(self, q):
        src = q.get("url", [""])[0]
        if not playable_scheme(src, PROXY_SCHEMES):
            # 403, not 502: the fetch was refused, not failed. A caller who is
            # probing for local files should get one unambiguous answer.
            append_log("PROXY blocked non-http(s) source: %.80r" % (src,))
            return self._json({"error": "blocked: /proxy fetches http(s) sources only"}, 403)
        kind = classify(src)
        if kind == "hls":
            return self._proxy_hls(src)
        return self._proxy_http(src, self.headers.get("Range"))

    def do_OPTIONS(self):
        # External review item د‑۱ (round 50): this used to answer EVERY
        # preflight with Access-Control-Allow-Origin: * and Allow-Headers: *,
        # which is a grant, not a courtesy - it is what let a cross-origin page
        # POST application/json to a loopback listener that has no other
        # authentication. The page this API belongs to is served by this same
        # listener, so its requests are same-origin and never preflight; nothing
        # legitimate needs a CORS grant here. A stranger's preflight now gets no
        # Access-Control-Allow-Origin at all, so the browser stops the request
        # before it is sent, and the refusal is logged like any other.
        why = self._origin_refusal()
        if why:
            return self._refuse_origin(why)
        self._send(204, b"", extra={"Allow": "GET,POST,OPTIONS"})


def _pid_identity(pid):
    """(image name, command line) of a pid via CIM - used to NEVER taskkill
    an innocent process that merely happens to hold our port."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "$p = Get-CimInstance Win32_Process -Filter \"ProcessId=%s\";"
             "if ($p) { $p.Name + '|' + $p.CommandLine }" % pid],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.decode("utf-8", "replace").strip()
        if "|" in out:
            n, c = out.split("|", 1)
            return n.strip().lower(), c.strip()
        return out.strip().lower(), ""
    except Exception:
        return "", ""


def _kill_port_owner(port):
    """The field failure this exists for: an OLD backend (an install from
    rounds ago, auto-started at logon) holds 8787, the new one cannot bind,
    and the freshly opened Edge window is served by the OLD code - the user
    sees "the same old messages" and concludes nothing was updated. The
    launcher kills stale processes too, but when that misses (fast re-launch,
    permission timing) the backend must take its own port: find the LISTENING
    owner via netstat and taskkill it. Same-user processes need no elevation.
    """
    if os.name != "nt":
        return False
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "tcp"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             timeout=15).stdout.decode("utf-8", "replace")
    except Exception as e:
        CONNECTION.note("port-kill: netstat failed %r" % (e,))
        return False
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3] == "LISTENING" \
                and parts[1].endswith(":%d" % port):
            pids.add(parts[4])
    pids.discard(str(os.getpid()))
    killed = False
    for pid in pids:
        # only a PARDIK backend may be killed for holding OUR port: a python
        # running iptv_backend.py. Anything else is logged and left alone -
        # taskkilling an unknown application would be worse than the failure.
        name, cmd = _pid_identity(pid)
        if not (name.startswith("python") and "iptv_backend" in cmd.lower()):
            CONNECTION.note("port-kill: PID %s (%s) is NOT a PARDIK backend - "
                            "left running" % (pid, name or "unknown"))
            append_log("PORT-KILL skipped pid=%s name=%s" % (pid, name))
            continue
        try:
            r = subprocess.run(["taskkill", "/F", "/PID", pid],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                               timeout=15)
            CONNECTION.note("port-kill: PID %s holding :%d -> taskkill rc=%d"
                            % (pid, port, r.returncode))
            append_log("PORT-KILL pid=%s rc=%d" % (pid, r.returncode))
            killed = killed or r.returncode == 0
        except Exception as e:
            CONNECTION.note("port-kill: PID %s failed %r" % (pid, e))
    return killed


def main():
    port = int(os.environ.get("IPTV_PORT", "8787"))
    host = os.environ.get("IPTV_HOST", "127.0.0.1")
    # Bind FIRST, then run BaseApplication.onCreate() in the background.
    # Field photo 2026-11-21 proved why: on a head-end that silently drops
    # packets (not refuses - the VLAN pattern), every synchronous handshake
    # step eats its full 8 s timeout, so the HTTP server bound ~40 s in -
    # long after the launcher's patience ran out, and the resident saw
    # "launch failed" on a machine where the backend was merely slow.
    # The APK's own boot screen is a poll of connection state; serving the
    # API instantly and letting the UI watch the handshake progress IS the
    # ported behaviour ("attempt N of 20" while ping_loop runs).
    refresh_network(background=True)
    threading.Thread(target=CONNECTION.on_create, daemon=True,
                     name="on-create").start()
    srv = None
    for attempt in range(1, 11):
        try:
            srv = ThreadingHTTPServer((host, port), Handler)
            break
        except OSError as e:
            # An older install that is still running holds the port; serving
            # nothing is better than exiting silently and leaving the OLD code
            # (which has no /api/connection) answering the NEW web UI.
            CONNECTION.note("port %d busy (%s) - retry %d/10" % (port, e, attempt))
            if attempt == 2:
                # second failure: stop waiting politely and take the port
                _kill_port_owner(port)
            time.sleep(1.0)
    if srv is None:
        msg = ("FATAL: port %d is held by another process (an older PARDIK IPTV "
               "instance?). Close it (Task Manager) or reboot, then start again."
               % port)
        CONNECTION.note(msg)
        append_log(msg)
        try:
            print(msg)
        except Exception:
            pass
        return
    srv.daemon_threads = True
    print("%s backend on http://%s:%d/ (mode=%s)" % (BRANDING[APP_MODE]["install_name"], host, port, APP_MODE))
    sys.stdout.flush()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
