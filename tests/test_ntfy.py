"""Controle pelo celular contra um servidor ntfy local, sem internet."""
import json
import queue
import re
import threading
import time
from email.header import decode_header, make_header
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

from core.ntfy_client import Monitor, NtfyClient


class FakeServer:
    def __init__(self):
        self.messages, self.streams, self.posts, self.gets = [], [], [], []
        self.delay = 0
        self.lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                topic = self.path.split("/")[1]
                box = queue.Queue()
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")   # como o ntfy.sh
                self.end_headers()
                self._line({"event": "open"})
                with outer.lock:
                    outer.gets.append(self.path)
                    since = re.search(r"since=(\d+)s", self.path)
                    if since:
                        for m in outer.messages:
                            if m["topic"] == topic and time.time() - m["t"] <= int(since[1]):
                                self._line(m)
                    outer.streams.append((topic, box))
                while (item := box.get()) is not None:
                    try:
                        self._line(item)
                    except OSError:
                        break
                self.close_connection = True

            def _line(self, data):
                line = json.dumps(data).encode() + b"\n"
                self.wfile.write(b"%x\r\n%s\r\n" % (len(line), line))
                self.wfile.flush()

            def _publish(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                time.sleep(outer.delay)
                outer.posts.append((dict(self.headers), body))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_POST = do_PUT = _publish

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.http.daemon_threads = True
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.http.server_port}"

    def send(self, topic, text):
        msg = {"event": "message", "id": f"m{len(self.messages)}", "topic": topic,
               "message": text, "t": time.time()}
        with self.lock:
            self.messages.append(msg)
            for t, box in self.streams:
                if t == topic:
                    box.put(msg)

    def drop(self):
        with self.lock:
            for _, box in self.streams:
                box.put(None)
            self.streams.clear()

    def connected(self, topic):
        return sum(t == topic for t, _ in self.streams)


def wait_until(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def server():
    srv = FakeServer()
    yield srv
    srv.drop()
    srv.http.shutdown()


@pytest.fixture
def client(driver, server, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(NtfyClient, "SERVER", server.url)
    monkeypatch.setattr(NtfyClient, "RECONNECT_BACKOFF_INITIAL_S", 0.3)
    c = NtfyClient(driver)
    c.set_topic("velho")
    c.set_allowed_cmds({"run", "stop"})
    c.received = []
    c.on_command = lambda cmd, arg: c.received.append(cmd)
    yield c
    c.stop()


def test_new_pairing_revokes_the_old_one(client, server):
    client.start()
    assert wait_until(lambda: server.connected("autoclick-velho"))
    client.stop()
    client.set_topic("novo")
    client.start()
    assert wait_until(lambda: server.connected("autoclick-novo"))
    server.send("autoclick-velho", "/run")       # celular com o QR antigo
    time.sleep(0.6)
    assert client.received == []
    server.send("autoclick-novo", "/stop")
    assert wait_until(lambda: client.received)
    time.sleep(0.2)
    assert client.received == ["stop"]


def test_command_sent_while_reconnecting_is_not_lost(client, server):
    client.start()
    assert wait_until(lambda: server.connected("autoclick-velho"))
    server.send("autoclick-velho", "/run")
    assert wait_until(lambda: client.received == ["run"])
    server.drop()
    server.send("autoclick-velho", "/stop")      # chega com o PC desconectado
    assert wait_until(lambda: "stop" in client.received)
    time.sleep(0.3)
    assert client.received == ["run", "stop"]    # e nenhum comando repetido


def test_old_commands_are_ignored_when_starting(client, server):
    server.send("autoclick-velho", "/run")
    client.start()
    assert wait_until(lambda: server.connected("autoclick-velho"))
    time.sleep(0.3)
    assert client.received == []


def test_status_only_says_connected_when_it_is(client, server, monkeypatch):
    seen, online, real_get = [], threading.Event(), requests.get

    def get(*args, **kwargs):
        if not online.is_set():
            raise requests.ConnectionError("sem internet")
        return real_get(*args, **kwargs)

    monkeypatch.setattr(requests, "get", get)
    client.on_status_change = seen.append
    client.start()
    time.sleep(0.5)
    assert set(seen) == {"connecting"}
    online.set()
    assert wait_until(lambda: seen and seen[-1] == "connected")


def test_accents_and_line_breaks_survive_with_screenshot(client, server, monkeypatch):
    monkeypatch.setattr(client, "_capture_screenshot_jpeg", lambda: b"jpg")
    text = "📸 Não achei\nação"
    assert client.publish(text, title="AutoClick Pro — Alerta", attach_screenshot=True)
    headers, body = server.posts[0]
    assert body == b"jpg"
    assert str(make_header(decode_header(headers["Message"]))) == text
    assert str(make_header(decode_header(headers["Title"]))) == "AutoClick Pro — Alerta"


def test_events_do_not_wait_for_the_network(client, server):
    server.delay = 1.0
    client.set_monitors([Monitor(name="fim", trigger_type="event",
                                 event_name="macro_stopped", notify_pc=False)])
    client.start()
    begin = time.monotonic()
    client.fire_event("macro_stopped")
    assert time.monotonic() - begin < 0.3
    assert wait_until(lambda: server.posts)


def test_monitor_fires_right_after_windows_starts(client, monkeypatch):
    fired = []
    client.on_pc_notify = lambda msg, title: fired.append(msg)
    client.set_monitors([Monitor(name="fim", trigger_type="event", event_name="macro_stopped",
                                 cooldown_s=300, notify_phone=False)])
    client._running = True
    monkeypatch.setattr("core.ntfy_client.time.monotonic", lambda: 60.0)   # ligado há 1 min
    client.fire_event("macro_stopped")
    client.fire_event("macro_stopped")      # dentro do intervalo: não repete
    client._running = False
    assert len(fired) == 1
