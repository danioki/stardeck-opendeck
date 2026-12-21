#!/usr/bin/env python3
"""StarDeck -> OpenDeck bridge.

OpenDeck launches this (manifest CodePathLin) instead of sc-streamdeck.exe.
It starts the real plugin under Wine pointed at a local proxy port and relays
the WebSocket traffic to OpenDeck unchanged, except for the Elgato
`switchToProfile` event (e.g. profile "profiles/StarDeck MK2", page N).
OpenDeck does not support that event, so the bridge drops it and instead sends
OpenDeck's own `switchProfile` event, naming the converted profile for page N
(see pages.json), over a second connection that OpenDeck allows to switch
profiles.
"""
import base64, ctypes, json, os, signal, socket, struct, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = os.path.dirname(HERE)
LOG = os.path.join(HERE, "bridge.log")
PAGES = json.load(open(os.path.join(HERE, "pages.json")))
# OpenDeck only honours switchProfile from these senders (events/inbound/mod.rs);
# the second is unused unless "disable Elgato" is on, so we borrow it.
SWITCH_UUID = "opendeck_alternative_elgato_implementation"
child = None
real_port = None
ctl = None
ctl_lock = threading.Lock()


def log(*a):
    if os.path.exists(LOG) and os.path.getsize(LOG) > 1_000_000:
        os.replace(LOG, LOG + ".1")
    with open(LOG, "a") as f:
        f.write(time.strftime("%H:%M:%S ") + " ".join(map(str, a)) + "\n")


def rewrite(msg):
    """Return replacement JSON text for a plugin->OpenDeck message, or None."""
    try:
        d = json.loads(msg)
    except Exception:
        return None
    if not isinstance(d, dict) or d.get("event") != "switchToProfile":
        return None
    p = d.get("payload") or {}
    name, page = p.get("profile", ""), p.get("page", 0) or 0
    pages = PAGES.get(name) or PAGES.get(os.path.basename(name))  # plugin sends "profiles/StarDeck MK2"
    target = pages[page] if pages and 0 <= page < len(pages) and pages[page] else (pages[0] if pages else name)
    log(f"switchToProfile {name!r} page {page} -> switchProfile {target!r} on {d.get('device')}")
    send_control(json.dumps({"event": "switchProfile", "device": d.get("device"), "profile": target}))
    return ""  # drop the original message


def ws_connect(port):
    s = socket.create_connection(("127.0.0.1", port))
    key = base64.b64encode(os.urandom(16))
    s.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
              b"Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n" % (port, key))
    buf = b""
    while b"\r\n\r\n" not in buf:
        c = s.recv(4096)
        if not c:
            raise EOFError
        buf += c
    if b" 101 " not in buf.split(b"\r\n", 1)[0]:
        raise OSError("handshake refused")
    return s


def drain(s):
    try:
        while s.recv(65536):
            pass
    except OSError:
        pass


def send_control(text):
    """Send on our own connection registered as SWITCH_UUID (reconnects if needed)."""
    global ctl
    with ctl_lock:
        for attempt in (1, 2):
            try:
                if ctl is None:
                    ctl = ws_connect(real_port)
                    ctl.sendall(frame(1, json.dumps({"event": "registerPlugin", "uuid": SWITCH_UUID}).encode()))
                    threading.Thread(target=drain, args=(ctl,), daemon=True).start()
                    time.sleep(0.1)
                ctl.sendall(frame(1, text.encode()))
                return
            except (OSError, EOFError) as e:
                log("control connection error:", e)
                try: ctl.close()
                except Exception: pass
                ctl = None


def recv_exact(s, n):
    b = b""
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c:
            raise EOFError
        b += c
    return b


def frame(opcode, data):
    """Build a masked client frame (FIN set)."""
    mask = os.urandom(4)
    n = len(data)
    hdr = bytes([0x80 | opcode])
    if n < 126:
        hdr += bytes([0x80 | n])
    elif n < 65536:
        hdr += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        hdr += bytes([0x80 | 127]) + struct.pack(">Q", n)
    return hdr + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data))


def pump_raw(src, dst):
    try:
        while True:
            b = src.recv(65536)
            if not b:
                break
            dst.sendall(b)
    except OSError:
        pass
    finally:
        for s in (src, dst):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass


def pump_client(src, dst):
    """Plugin -> OpenDeck: pass the HTTP upgrade, then parse/patch WS frames."""
    try:
        buf = b""
        while b"\r\n\r\n" not in buf:
            c = src.recv(4096)
            if not c:
                raise EOFError
            buf += c
        head, rest = buf.split(b"\r\n\r\n", 1)
        dst.sendall(head + b"\r\n\r\n")
        pending = rest

        def read(n):
            nonlocal pending
            if len(pending) >= n:
                out, pending = pending[:n], pending[n:]
                return out
            out = pending + recv_exact(src, n - len(pending))
            pending = b""
            return out

        while True:
            h = read(2)
            fin, opcode = h[0] & 0x80, h[0] & 0x0F
            masked, n = h[1] & 0x80, h[1] & 0x7F
            ext = b""
            if n == 126:
                ext = read(2); n = struct.unpack(">H", ext)[0]
            elif n == 127:
                ext = read(8); n = struct.unpack(">Q", ext)[0]
            key = read(4) if masked else b""
            body = read(n)
            raw = h + ext + key + body
            if fin and opcode == 1:
                data = bytes(b ^ key[i % 4] for i, b in enumerate(body)) if masked else body
                new = rewrite(data.decode("utf-8", "replace"))
                if new == "":
                    continue
                if new is not None:
                    raw = frame(1, new.encode())
            dst.sendall(raw)
    except (EOFError, OSError):
        pass
    finally:
        for s in (src, dst):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass


def set_pdeathsig():
    try:
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except Exception:
        pass


def stop(*_):
    if child and child.poll() is None:
        child.terminate()
    os._exit(0)


def main():
    global child, real_port
    args = sys.argv[1:]
    real_port = int(args[args.index("-port") + 1])
    lsock = socket.socket()
    lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    lsock.bind(("127.0.0.1", 0))
    lsock.listen(4)
    proxy_port = lsock.getsockname()[1]
    args[args.index("-port") + 1] = str(proxy_port)

    cmd = os.environ.get("STARDECK_BRIDGE_CHILD")
    cmd = cmd.split() if cmd else ["wine", os.path.join(PLUGIN_DIR, "sc-streamdeck.exe")]
    log(f"start: OpenDeck port {real_port}, proxy port {proxy_port}")
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    child = subprocess.Popen(cmd + args, cwd=PLUGIN_DIR, preexec_fn=set_pdeathsig)
    threading.Thread(target=lambda: (child.wait(), log("plugin exited", child.returncode), os._exit(0)),
                     daemon=True).start()

    while True:
        c, _ = lsock.accept()
        u = socket.create_connection(("127.0.0.1", real_port))
        threading.Thread(target=pump_client, args=(c, u), daemon=True).start()
        threading.Thread(target=pump_raw, args=(u, c), daemon=True).start()


if __name__ == "__main__":
    main()
