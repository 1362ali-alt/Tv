#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Round-39 G7-G10 verification: the head-end remote-control WebSockets.

Two layers, no ffmpeg and no real head-end needed:

  1. UNIT  - WsManager._on_prg / _on_vol / _apply_volume are fed the exact JSON
     shapes the decompiled beans define, and the decoded events are asserted.
     WebSocketRecvDataBean{control_type:int, type:STRING, value:String}
     VolWebSocketBean{mute:boolean, roomNumber:String, type:int}

  2. WIRE  - a real TCP server completes the RFC6455 handshake, and the client
     is asserted to (a) ack on open, (b) ack after every inbound frame,
     (c) answer a server ping with a PONG frame (opcode 0xA) rather than an
     empty TEXT frame.

Run:  python3 tools/smoke/test_ws.py
"""
import base64
import hashlib
import importlib.util
import json
import os
import socket
import struct
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))


def _find(rels):
    """Locate a file in BOTH layouts this harness ships in:
         repository      tools/smoke/      -> ../../windows_app/app/<rel>
         source bundle   PARDIK-SOURCE/smoke/ -> ../app/<rel>
    Walking up and trying each shape keeps the bundle's own TESTING.txt honest
    - a reviewer who unzips the bundle must be able to run these unchanged."""
    tried = []
    d = HERE
    for _ in range(5):
        for rel in rels:
            c = os.path.join(d, *rel)
            tried.append(c)
            if os.path.isfile(c):
                return c
        nd = os.path.dirname(d)
        if nd == d:
            break
        d = nd
    raise SystemExit("cannot find %s; looked in:\n  %s"
                     % (rels[0][-1], "\n  ".join(tried)))


BACKEND = _find([("windows_app", "app", "iptv_backend.py"),
                 ("app", "iptv_backend.py")])

PASS = FAIL = 0
FAILED = []


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS  %s" % name)
    else:
        FAIL += 1
        FAILED.append(name)
        print("  FAIL  %s %s" % (name, ("-> " + str(detail)) if detail else ""))


def load_backend():
    """Import iptv_backend.py without running main(): module level only builds
    SETTINGS/CONNECTION/STREAMS/WS objects, which is what we want to test."""
    os.environ.setdefault("IPTV_SWEEP", "0")
    os.environ.setdefault("IPTV_VLC_FETCH", "0")
    os.environ.setdefault("IPTV_FFMPEG_FETCH", "0")
    spec = importlib.util.spec_from_file_location("iptv_backend_t", BACKEND)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["iptv_backend_t"] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------- wire helpers
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def ws_accept(conn):
    """Complete the server side of the handshake; return the request headers."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = conn.recv(4096)
        if not chunk:
            raise IOError("client closed during handshake")
        buf += chunk
    head, _, _ = buf.partition(b"\r\n\r\n")
    lines = head.decode("utf-8", "replace").split("\r\n")
    hdrs = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            hdrs[k.strip().lower()] = v.strip()
    key = hdrs.get("sec-websocket-key", "")
    acc = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    conn.sendall(("HTTP/1.1 101 Switching Protocols\r\n"
                  "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                  "Sec-WebSocket-Accept: %s\r\n\r\n" % acc).encode())
    return lines[0], hdrs


def ws_send(conn, text):
    """Server -> client frames are UNMASKED per RFC6455."""
    data = text.encode("utf-8")
    n = len(data)
    if n < 126:
        hdr = struct.pack(">BB", 0x81, n)
    elif n < 65536:
        hdr = struct.pack(">BBH", 0x81, 126, n)
    else:
        hdr = struct.pack(">BBQ", 0x81, 127, n)
    conn.sendall(hdr + data)


def ws_send_ping(conn):
    conn.sendall(struct.pack(">BB", 0x89, 0))


def ws_read_frame(conn, timeout=6.0):
    conn.settimeout(timeout)
    b1 = conn.recv(1)
    if not b1:
        return None, None
    b2 = conn.recv(1)
    op = b1[0] & 0x0F
    ln = b2[0] & 0x7F
    masked = bool(b2[0] & 0x80)
    if ln == 126:
        ln = struct.unpack(">H", _rx(conn, 2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", _rx(conn, 8))[0]
    mask = _rx(conn, 4) if masked else b"\0\0\0\0"
    body = _rx(conn, ln) if ln else b""
    if masked and body:
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(body))
    return op, body.decode("utf-8", "replace")


def _rx(conn, n):
    buf = b""
    while len(buf) < n:
        c = conn.recv(n - len(buf))
        if not c:
            break
        buf += c
    return buf


def read_text_frame(conn, timeout=6.0):
    """Skip control frames; return the next TEXT payload."""
    end = time.time() + timeout
    while time.time() < end:
        op, body = ws_read_frame(conn, timeout=max(0.5, end - time.time()))
        if op is None:
            return None
        if op == 0x1:
            return body
    return None


# ------------------------------------------------------------------- 1. UNIT
def unit_tests(M):
    print("\n[1] WsManager message decoding (bean schemas)")
    ws = M.WsManager()
    got = []
    ws.add_listener(lambda kind, payload: got.append((kind, payload)))

    # --- type is a STRING in WebSocketRecvDataBean; "1" = force channel change
    ws._on_prg(json.dumps({"control_type": 1, "type": "1", "value": "25"}))
    ev = got[-1][1] if got else {}
    check("prg type=\"1\" emits a channel event", got and got[-1][0] == "prg", got)
    check("value 25 -> 0-based index 24 (LivePlayerActivity:783)",
          ev.get("channel_number") == 24, ev)
    check("integer value is not treated as a name",
          ev.get("channel_name") is None, ev)

    ws._on_prg(json.dumps({"control_type": 1, "type": "1", "value": "1"}))
    ev = got[-1][1]
    check("value 1 -> index 0 (not -1)", ev.get("channel_number") == 0, ev)

    ws._on_prg(json.dumps({"control_type": 1, "type": "1", "value": "GEM SPORT HD"}))
    ev = got[-1][1]
    check("non-integer value -> channel_name (isEnterPrgStr=1)",
          ev.get("channel_name") == "GEM SPORT HD", ev)
    check("non-integer value leaves channel_number unset",
          ev.get("channel_number") is None, ev)

    # --- "3" = volume, dispatched by control_type
    ws.volume, ws.muted = 45, False
    ws._on_prg(json.dumps({"control_type": 1, "type": "3", "value": "10"}))
    check("vol ctl=1 adds value", ws.volume == 55, ws.volume)
    ws._on_prg(json.dumps({"control_type": 2, "type": "3", "value": "20"}))
    check("vol ctl=2 subtracts value", ws.volume == 35, ws.volume)
    ws._on_prg(json.dumps({"control_type": 4, "type": "3", "value": "80"}))
    check("vol ctl=4 sets absolute", ws.volume == 80, ws.volume)
    ws._on_prg(json.dumps({"control_type": 4, "type": "3", "value": "500"}))
    check("volume clamps to 100", ws.volume == 100, ws.volume)
    ws._on_prg(json.dumps({"control_type": 4, "type": "3", "value": "-5"}))
    check("volume clamps to 0", ws.volume == 0, ws.volume)

    # mute "on" stores the level, "off" restores it (dealVolumeData:120-124)
    ws.volume, ws.muted = 62, False
    ws._on_prg(json.dumps({"control_type": 3, "type": "3", "value": "on"}))
    check("ctl=3 value=on mutes and zeroes", ws.muted is True and ws.volume == 0,
          (ws.muted, ws.volume))
    ws._on_prg(json.dumps({"control_type": 3, "type": "3", "value": "off"}))
    check("ctl=3 value=off restores the pre-mute level",
          ws.muted is False and ws.volume == 62, (ws.muted, ws.volume))

    # non-numeric value on an arithmetic case must be ignored, not crash
    ws.volume = 30
    ws._on_prg(json.dumps({"control_type": 1, "type": "3", "value": "loud"}))
    check("non-integer value ignored by ctl=1 (isIntegerValue gate)",
          ws.volume == 30, ws.volume)

    # --- G12: an explicit level must un-mute, or the room reports a volume it
    #     cannot actually hear (dealVolumeData ends in setStreamVolume)
    ws.volume, ws.muted, ws._pre_mute_volume = 0, True, 40
    ws._on_prg(json.dumps({"control_type": 4, "type": "3", "value": "55"}))
    check("G12 ctl=4 while muted makes the room audible",
          ws.volume == 55 and ws.muted is False, (ws.volume, ws.muted))
    ws.volume, ws.muted, ws._pre_mute_volume = 0, True, 40
    ws._on_prg(json.dumps({"control_type": 1, "type": "3", "value": "10"}))
    check("G12 ctl=1 while muted makes the room audible",
          ws.volume == 10 and ws.muted is False, (ws.volume, ws.muted))
    ws.volume, ws.muted, ws._pre_mute_volume = 62, False, 62
    ws._on_prg(json.dumps({"control_type": 3, "type": "3", "value": "on"}))
    check("G12 ctl=3 on still mutes (the un-mute rule must not override it)",
          ws.muted is True and ws.volume == 0, (ws.muted, ws.volume))
    ws.volume, ws.muted, ws._pre_mute_volume = 0, True, 30
    ws._on_prg(json.dumps({"control_type": 4, "type": "3", "value": "0"}))
    check("G12 an explicit 0 stays muted", ws.volume == 0 and ws.muted is True,
          (ws.volume, ws.muted))
    ws.volume, ws.muted, ws._pre_mute_volume = 20, False, 20
    ws._on_prg(json.dumps({"control_type": 2, "type": "3", "value": "50"}))
    check("G12 clamping to 0 leaves the mute flag alone",
          ws.volume == 0 and ws.muted is False, (ws.volume, ws.muted))

    # --- "2" = VOD control: the APK only logs it, we must not invent a channel
    n0 = len(got)
    ws._on_prg(json.dumps({"control_type": 9, "type": "2", "value": "abc"}))
    check("type \"2\" does not create a channel/volume event",
          got[-1][0] == "prg_other", got[n0:])

    # --- a numeric JSON type (not the bean's String) must still dispatch
    got[:] = []
    ws._on_prg(json.dumps({"control_type": 1, "type": 1, "value": "7"}))
    check("numeric type 1 is normalised to \"1\"",
          bool(got) and got[-1][0] == "prg" and got[-1][1].get("channel_number") == 6, got)

    # --- malformed payloads must not raise
    for bad in ("not json", "[]", "null", "{}", '{"type":null,"value":null}'):
        try:
            ws._on_prg(bad)
            ok = True
        except Exception as e:
            ok = "raised %s" % e
        check("malformed prg payload %r survives" % bad[:18], ok is True, ok)

    # --- G8: the room socket uses a DIFFERENT bean (mute flag only)
    ws2 = M.WsManager()
    got2 = []
    ws2.add_listener(lambda k, p: got2.append((k, p)))
    ws2.volume, ws2.muted = 70, False
    ws2._on_vol(json.dumps({"mute": True, "roomNumber": "1001", "type": 3}))
    check("vol socket mute=true mutes", ws2.muted is True and ws2.volume == 0,
          (ws2.muted, ws2.volume))
    n = len(got2)
    ws2._on_vol(json.dumps({"mute": True, "roomNumber": "1001", "type": 3}))
    check("repeated identical mute is ignored (VolumeWebSocketService$1:24)",
          len(got2) == n, got2[n:])
    ws2._on_vol(json.dumps({"mute": False, "roomNumber": "1001", "type": 3}))
    check("vol socket mute=false restores the level",
          ws2.muted is False and ws2.volume == 70, (ws2.muted, ws2.volume))
    ws2._on_vol(json.dumps({"type": 1, "control_type": 1, "value": "10"}))
    check("prg-schema payload on the vol socket is ignored",
          ws2.volume == 70 and ws2.muted is False, (ws2.volume, ws2.muted))

    # --- G10: the queue the browser drains
    ws3 = M.WsManager()
    ws3._on_prg(json.dumps({"control_type": 1, "type": "1", "value": "3"}))
    ws3._on_prg(json.dumps({"control_type": 4, "type": "3", "value": "55"}))
    d = ws3.drain_events(0)
    check("drain_events returns both queued messages", len(d["events"]) == 2, d)
    check("events carry a monotonically increasing seq",
          [e["seq"] for e in d["events"]] == [1, 2], d["events"])
    check("drain_events(after=1) returns only the newer one",
          len(ws3.drain_events(1)["events"]) == 1, ws3.drain_events(1))
    check("drain_events(after=99) returns nothing new",
          len(ws3.drain_events(99)["events"]) == 0, ws3.drain_events(99))
    check("the queue is bounded (maxlen 100)", ws3.events.maxlen == 100, ws3.events.maxlen)

    # --- the ack payload matches WebSocketSendDataBean(200,"成功","201","8688")
    ack = json.loads(M.WsManager.ACK)
    check("ack status == 200", ack.get("status") == 200, ack)
    check("ack msg == 成功", ack.get("msg") == "\u6210\u529f", ack)
    check("ack hotelId == \"201\"", ack.get("hotelId") == "201", ack)
    check("ack roomNumber == \"8688\"", ack.get("roomNumber") == "8688", ack)


# ------------------------------------------------------------------- 2. WIRE
def wire_tests(M):
    """Drive the REAL code path: point SETTINGS at a fake head-end and let
    WsManager.start() build both sockets itself, so the assertions cover the
    on_open ack, the per-message ack, the PONG opcode and the event queue -
    not a hand-built WsClient that bypasses all of them."""
    print("\n[2] WsManager on a real socket (handshake, ack, pong, event queue)")
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    seen = {"prg": {"request": None, "headers": None, "frames": []},
            "vol": {"request": None, "headers": None, "frames": []},
            "error": None}
    done = threading.Event()

    def serve():
        try:
            srv.settimeout(20)
            # Both sockets are opened by WsManager.start() at the same moment,
            # so accept() order is NOT deterministic - identify each connection
            # by its request line instead of assuming prg arrives first.
            conns = {}
            for _ in range(2):
                c, _addr = srv.accept()
                req, hdr = ws_accept(c)
                which = "vol" if "/iptv2/websocket/" in req else "prg"
                seen[which]["request"] = req
                seen[which]["headers"] = hdr
                conns[which] = c

            conn = conns.get("prg")
            # (a) sendMsg() on open -> a TEXT ack must arrive unprompted
            op, body = ws_read_frame(conn)
            seen["prg"]["frames"].append((op, body))
            # (b) a server ping must be answered with PONG (0xA), not empty text
            ws_send_ping(conn)
            op, body = ws_read_frame(conn)
            seen["prg"]["frames"].append((op, body))
            # (c) an inbound message -> onMessage() calls sendMsg() again
            ws_send(conn, json.dumps({"control_type": 1, "type": "1", "value": "9"}))
            op, body = ws_read_frame(conn)
            seen["prg"]["frames"].append((op, body))
            # (d) G11: a frame pushed in the SAME read as the 101 response must
            # not be lost. Reconnect a second room socket and send immediately.
            vconn = conns.get("vol")
            if vconn is not None:
                ws_send(vconn, json.dumps({"mute": True, "roomNumber": "1001",
                                           "type": 3}))
            time.sleep(1.5)
            for c in conns.values():
                try:
                    c.close()
                except Exception:
                    pass
        except Exception as e:
            seen["error"] = "%s: %s" % (type(e).__name__, e)
        finally:
            done.set()

    t = threading.Thread(target=serve, daemon=True)
    t.start()

    # point the backend at the fake head-end
    M.SETTINGS.d["server_ip"] = "127.0.0.1"
    M.SETTINGS.d["server_port"] = port
    M.SETTINGS.d["device_mac"] = "AA:BB:CC:DD:EE:FF"
    M.SETTINGS.d["iptv_room_number"] = "1001"

    mgr = M.WsManager()
    mgr.start()
    done.wait(25)
    time.sleep(0.6)
    mgr.stop()

    prg = seen["prg"]
    check("the program socket completed its handshake",
          bool(prg.get("headers")), seen.get("error"))
    check("the request line targets /dx-admin/websocket/{mac}",
          prg.get("request", "").startswith("GET /dx-admin/websocket/"),
          prg.get("request"))
    check("hotel_id header is the APK's literal 1001",
          prg["headers"].get("hotel_id") == "1001", prg["headers"])
    check("room_number header is the APK's literal 1001",
          prg["headers"].get("room_number") == "1001", prg["headers"])

    frames = prg["frames"]
    acks = [b for op, b in frames if op == 0x1 and b]
    check("G7: an ack was sent on open (sendMsg() from onOpen)",
          len(acks) >= 1, frames)
    check("G7: a second ack followed the inbound message",
          len(acks) >= 2, frames)
    if acks:
        try:
            a = json.loads(acks[0])
            check("G7: the ack body is WebSocketSendDataBean JSON",
                  a.get("status") == 200 and a.get("hotelId") == "201"
                  and a.get("roomNumber") == "8688", a)
        except Exception as e:
            check("G7: the ack body is valid JSON", False, e)
    pongs = [op for op, _ in frames if op == 0xA]
    check("G9: a server ping was answered with a PONG frame (opcode 0xA)",
          len(pongs) >= 1, frames)
    empties = [b for op, b in frames if op == 0x1 and not b]
    check("G9: no empty TEXT frame was substituted for the pong",
          not empties, frames)

    ev = mgr.drain_events(0)
    kinds = [e.get("kind") for e in ev["events"]]
    check("G10: the channel-change message reached the browser-facing queue",
          "prg" in kinds, ev["events"])
    prg_ev = [e for e in ev["events"] if e.get("kind") == "prg"]
    check("G10: value \"9\" decoded to 0-based index 8",
          bool(prg_ev) and prg_ev[0].get("channel_number") == 8, prg_ev)

    vol = seen["vol"]
    check("G8: the room socket opened /iptv2/websocket/{room}",
          (vol.get("request") or "").startswith("GET /iptv2/websocket/"),
          vol.get("request"))
    vol_ev = [e for e in ev["events"] if e.get("kind") == "vol"]
    check("G8: VolWebSocketBean{mute:true} was decoded on the room socket",
          bool(vol_ev) and vol_ev[0].get("muted") is True, vol_ev)
    check("G8: mute=true zeroed the tracked volume",
          bool(vol_ev) and vol_ev[0].get("volume") == 0, vol_ev)


def g11_tests(M):
    """G11 regression, deterministic: a socket that returns the 101 response and
    the first frame in ONE recv() must not lose the frame. Timing on a real TCP
    connection decides whether the two coalesce, so this drives _connect() with
    a scripted socket instead."""
    print("\n[3] G11: handshake over-read must not swallow the first frame")

    frame = struct.pack(">BB", 0x81, 11) + b'{"a":"b"}  '[:11]
    payload = (b"HTTP/1.1 101 Switching Protocols\r\n"
               b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
               b"Sec-WebSocket-Accept: x\r\n\r\n" + frame)

    class OneShot(object):
        """Hands over everything on the first recv, like a coalesced segment."""
        def __init__(self, data):
            self.data = data
            self.calls = 0

        def sendall(self, b):
            return None

        def settimeout(self, t):
            return None

        def recv(self, n):
            self.calls += 1
            if self.calls == 1:
                out, self.data = self.data, b""
                return out
            return b""            # EOF afterwards

        def close(self):
            return None

    c = M.WsClient("ws://127.0.0.1:1/x", name="g11")
    # _connect() calls socket.create_connection() first, which would replace any
    # sock we assign, so hand it the scripted object instead.
    real_cc = M.socket.create_connection
    try:
        M.socket.create_connection = lambda *a, **k: OneShot(payload)
        c._connect()
    finally:
        M.socket.create_connection = real_cc
    check("the handshake still succeeds when the frame rides along",
          c.connected is True, c.connected)
    check("the over-read bytes were buffered, not discarded",
          len(c._rbuf) == len(frame), (len(c._rbuf), len(frame)))
    op, body = c._read_frame()
    check("the first frame survives the over-read (opcode)", op == 0x1, op)
    check("the first frame survives the over-read (payload)",
          body == b'{"a":"b"}  '[:11], body)

    # a partial frame split across the boundary must reassemble too
    part = (b"HTTP/1.1 101 Switching Protocols\r\n\r\n"
            + struct.pack(">BB", 0x81, 126) + struct.pack(">H", 200) + b"Z" * 90)

    class Split(object):
        def __init__(self, chunks):
            self.chunks = list(chunks)

        def sendall(self, b):
            return None

        def settimeout(self, t):
            return None

        def recv(self, n):
            return self.chunks.pop(0) if self.chunks else b""

        def close(self):
            return None

    c2 = M.WsClient("ws://127.0.0.1:1/x", name="g11b")
    real_cc2 = M.socket.create_connection
    try:
        M.socket.create_connection = lambda *a, **k: Split([part, b"Z" * 110])
        c2._connect()
    finally:
        M.socket.create_connection = real_cc2
    op2, body2 = c2._read_frame()
    check("a 126-length frame split across the handshake boundary reassembles",
          op2 == 0x1 and len(body2) == 200 and body2 == b"Z" * 200,
          (op2, len(body2 or b"")))


def main():
    print("=" * 70)
    print("ROUND-39 G7-G11: head-end remote-control WebSocket verification")
    print("=" * 70)
    M = load_backend()
    unit_tests(M)
    wire_tests(M)
    g11_tests(M)
    print("\n" + "=" * 70)
    print("%d PASS / %d FAIL" % (PASS, FAIL))
    if FAILED:
        for f in FAILED:
            print("   failed: %s" % f)
        sys.exit(1)
    print("ALL ROUND-39 WEBSOCKET TESTS PASS")
    sys.exit(0)


if __name__ == "__main__":
    main()
