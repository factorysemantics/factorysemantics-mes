"""A plant on this PC is asked directly, whatever proxy the PC is set to use.

On 2026-12-02 a work PC ran a fresh demo: the dashboard loaded in the
browser, five of five processes were alive, and `fsmes demo bottling status`
said "answering: unknown". That PC has a system proxy set. `urlopen` takes
the system's proxy settings, and a proxy elsewhere on the network cannot
reach this PC's loopback, so every question the fleet asked its own plant
went to the proxy and came back as silence - the likely cause, not yet
confirmed on that PC.

So a question to this PC's own address (localhost, loopback, the unspecified
address a plant may serve on) never goes through a proxy; any other address
keeps the system's settings. These set a proxy that answers nothing - an
invented address, port 9 on loopback, where nothing listens - and ask a plant
on this PC.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from fsmes import plant as plants
from fsmes.fleet import observe

DEAD_PROXY = "http://127.0.0.1:9"


class _Plant(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"plant": "bottling", "instance_id": "abc"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def a_plant_here():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Plant)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def a_dead_proxy(monkeypatch):
    for key in ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy",
                "ALL_PROXY"):
        monkeypatch.setenv(key, DEAD_PROXY)
    for key in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(key, raising=False)


def test_the_dead_proxy_is_one_a_plain_urlopen_would_take(a_dead_proxy):
    import urllib.request
    assert urllib.request.getproxies().get("http") == DEAD_PROXY


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_a_plant_on_this_pc_is_heard_with_a_dead_proxy_set(a_plant_here, a_dead_proxy, host):
    heard = observe.health(f"http://{host}:{a_plant_here}", timeout=5)
    assert heard.answered, heard.why
    assert heard.body["plant"] == "bottling"


def test_the_start_wait_hears_it_too(a_plant_here, a_dead_proxy):
    said, _body = plants.health_report({"api_host": "127.0.0.1", "api_port": a_plant_here})
    assert said == "healthy"


@pytest.mark.parametrize(("url", "here"), [
    ("http://127.0.0.1:8010", True), ("http://localhost:8010", True),
    ("http://[::1]:8010", True), ("http://0.0.0.0:8010", True), ("http://127.3.4.5:1", True),
    ("http://10.0.0.7:8010", False), ("http://plant.example:8010", False),
])
def test_only_this_pcs_own_addresses_skip_the_proxy(url, here):
    assert observe.is_this_pc(url) is here
