"""The recovery reader's built delivery, proven as committed nodes.

The reader is ONE worker-embedded document at the fixed address /recovery/,
carried entirely in the worker script's bytes. These nodes prove the built
output, not a dev server: the static server can die entirely and the reader
still answers; a corrupted worker script never activates (the refusal names
itself); a real second generation swaps in and serves different bytes; the
LAN shapes hold — untrusted HTTPS refused without any certificate bypass,
trusted HTTPS accepted with a profile-local certutil trust in a temporary
browser HOME, insecure LAN HTTP naming the limit. The LAN hostname resolves
only inside the test browser; machine trust stays untouched.

Each part skips with an explicit reason when its prerequisite is absent:
no build output, or no vendored certutil. Handmade browser contexts use
locale de-DE.
"""

from __future__ import annotations

import http.client
import http.server
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import pytest

from app.capabilities.writing.e2e.helpers import (
    DATABASE,
    complete_setup,
    create_chapter,
    create_novel,
    delete_novel,
    write_scene,
)
from app.kernel.testing.stack import API_URL, acquire_stack

if TYPE_CHECKING:
    from collections.abc import Callable

    import uvicorn
    from playwright.sync_api import Page

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

REPO = Path(__file__).resolve().parents[4]
DIST = REPO / "web" / "dist"
WORKER = DIST / "recovery" / "recovery-worker.js"
LAN_HOST = "narrare-lan.test"
TLS_PORT = 8443
HTTP_PORT = 8081

SEED = """async () => {
  const db = await new Promise((res, rej) => {
    const q = indexedDB.open('narrare-writing-drafts');
    q.onupgradeneeded = () => {
      const d = q.result;
      d.createObjectStore('meta').put(
        {installationId: 'delivery', enabled: true, policyEpoch: 0}, 'policy');
      d.createObjectStore('writers', {keyPath: 'sessionId'}).createIndex('book', 'bookId');
      d.createObjectStore('drafts', {keyPath: 'sessionId'});
    };
    q.onsuccess = () => res(q.result); q.onerror = () => rej(q.error);
  });
  const tx = db.transaction(['drafts','writers'], 'readwrite');
  const session = {
    installationId: 'delivery', policyEpoch: 0, bookEpoch: 0,
    bookId: 'b1', sceneId: 's1', sessionId: 'x1',
  };
  tx.objectStore('writers').put({...session, watermark: 1});
  tx.objectStore('drafts').put({
    ...session, sequence: 1, capturedAt: 1766200000000,
    text: 'Der gebaute Entwurf.', baseRevision: null,
  });
  await new Promise(res => tx.oncomplete = res);
  db.close();
}"""


def _run_without_loop(work: Callable[[], None]) -> None:
    """Under xdist this worker may run pytest-asyncio's session-scoped
    asyncio loop before these sync nodes execute — the Playwright sync API
    refuses to start inside a running loop (measured: under xdist -n 2 the
    built node raised the sync-API-inside-asyncio-loop error, while the
    serial run passed). A dedicated thread has no running loop; the
    interaction runs there and its outcome — or its exception — is handed
    back to the test's thread."""
    outcome: dict[str, BaseException | None] = {}

    def runner() -> None:
        try:
            work()
        except BaseException as error:  # re-raised on the caller's thread
            outcome["error"] = error

    thread = threading.Thread(target=runner)
    thread.start()
    thread.join()
    error = outcome.get("error")
    if error is not None:
        raise error


def _skip_without_build() -> str | None:
    if not (DIST / "recovery" / "index.html").is_file():
        return "the built recovery delivery needs the build output (just build)"
    return None


def _skip_without_certutil() -> str | None:
    if shutil.which("certutil") is None:
        return "certutil is not on PATH: no LAN TLS evidence (needed: certutil)"
    return None


def _free_port(port: int) -> int:
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", port))
    return port


def _serve_static(dist: Path, port: int):
    import uvicorn
    from fastapi import FastAPI

    from app.api.static_delivery import mount

    app = FastAPI()
    mount(app, dist)  # static delivery only — no API process anywhere
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return server
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("the static server never came up")


def _wait_worker_active(page: Page, deadline_s: float = 20.0) -> None:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        if page.evaluate(
            "navigator.serviceWorker.getRegistration('/recovery/')"
            ".then(r => Boolean(r && r.active))"
        ):
            return
        page.wait_for_timeout(100)
    raise AssertionError("the recovery generation never activated")


REGISTER = """async () => {
  const r = await navigator.serviceWorker.register(
    '/recovery/recovery-worker.js', {scope: '/recovery/'},
  );
  const w = r.active ?? r.installing ?? r.waiting;
  if (!w) return false;
  if (w.state !== 'activated') {
    await new Promise((resolve, reject) => {
      w.addEventListener('statechange', () => w.state === 'activated' && resolve());
      setTimeout(reject, 8000);
    });
  }
  return true;
}"""


def test_recovery_built_delivery_and_worker_upgrades(tmp_path: Path) -> None:
    """The built /recovery/ is one worker-embedded document: with the static
    server dead the reader still answers; a corrupted worker script fails
    its install, names the refusal and leaves the previous generation
    serving; a real second generation then swaps in and serves its own
    bytes; restoring the first bytes swaps back."""
    skip = _skip_without_build()
    if skip:
        pytest.skip(skip)
    from playwright.sync_api import sync_playwright

    port = _free_port(8941)
    server: uvicorn.Server | None = None
    base = "http://127.0.0.1:" + str(port)
    work = tmp_path
    profile = work / "profile"
    gen_attribute = "document.querySelector('main.reader')?.dataset.generation"
    gen_attribute_or_one = gen_attribute + " ?? '1'"

    def interactions() -> None:
        # Runs on a loop-free thread (the module's xdist note above).
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(str(profile), locale="de-DE")
            try:
                page = context.pages[0]
                page.goto(base + "/recovery/", wait_until="load", timeout=20000)
                page.evaluate(REGISTER)
                _wait_worker_active(page)
                page.evaluate(SEED)
                page.reload(wait_until="load", timeout=20000)
                heading = page.locator("h1").text_content()
                draft = page.locator("article .draft__text").first.text_content()
                assert heading, heading
                assert draft == "Der gebaute Entwurf.", draft
                assert page.evaluate("Boolean(navigator.serviceWorker.controller)")

                # The server dies entirely: the worker carries the document.
                assert server is not None
                server.should_exit = True
                time.sleep(1.0)
                page.reload(wait_until="load", timeout=20000)
                assert page.locator("h1").text_content() == heading
                assert page.locator("article .draft__text").first.text_content() == draft

                # A corrupted script is the interrupted upgrade: update()
                # refuses with a named reason and the old generation stays.
                restart = _serve_static(DIST, port)
                good = WORKER.read_bytes()
                try:
                    WORKER.write_bytes(b"this is not a service worker script (((")
                    reason = page.evaluate(
                        "navigator.serviceWorker.getRegistration('/recovery/')"
                        ".then(r => r.update()).then("
                        "() => 'updated', error => String(error))"
                    )
                    assert "evaluation" in reason, reason
                    page.wait_for_timeout(1000)
                    state = page.evaluate(
                        "navigator.serviceWorker.getRegistration('/recovery/')"
                        ".then(r => r && r.active && r.active.state)"
                    )
                    assert state == "activated", state
                    page.reload(wait_until="load", timeout=20000)
                    assert page.locator("article .draft__text").first.text_content() == draft

                    # A real second generation: different bytes, still a
                    # complete document — installed, activated, served. The
                    # reader rewrites the title at boot, so the generation
                    # rides a data attribute on the document's main.
                    WORKER.write_bytes(
                        good.replace(
                            b'<main class=\\"reader\\">',
                            b'<main class=\\"reader\\" data-generation=\\"2\\">',
                        )
                    )
                    outcome = page.evaluate(
                        "navigator.serviceWorker.getRegistration('/recovery/')"
                        ".then(r => r.update()).then(() => 'updated', error => String(error))"
                    )
                    assert outcome == "updated", outcome
                    deadline = time.monotonic() + 20
                    while page.evaluate(gen_attribute) != "2":
                        if time.monotonic() > deadline:
                            raise AssertionError("generation 2 never served")
                        page.reload(wait_until="load", timeout=20000)
                        page.wait_for_timeout(200)
                    assert page.locator("article .draft__text").first.text_content() == draft

                    # Restoring the first bytes swaps back.
                    WORKER.write_bytes(good)
                    page.evaluate(
                        "navigator.serviceWorker.getRegistration('/recovery/')"
                        ".then(r => r.update())"
                    )
                    deadline = time.monotonic() + 20
                    while page.evaluate(gen_attribute_or_one) != "1":
                        if time.monotonic() > deadline:
                            raise AssertionError("generation 1 never returned")
                        page.reload(wait_until="load", timeout=20000)
                        page.wait_for_timeout(200)
                finally:
                    WORKER.write_bytes(good)
                restart.should_exit = True
            finally:
                context.close()

    try:
        server = _serve_static(DIST, port)
        _run_without_loop(interactions)
    finally:
        if server is not None:
            server.should_exit = True


class _Proxy(http.server.BaseHTTPRequestHandler):
    """One hop: TLS (or plain) terminates here, everything goes upstream."""

    protocol_version = "HTTP/1.1"
    upstream_port = 0

    def _forward(self) -> None:
        # A header name or value carrying CR or LF splits responses. Both
        # sides are validated — what the client sent and what the upstream
        # answered — and refused with a FIXED 400 that echoes nothing;
        # status lines are written from fixed strings alone.
        for name, value in self.headers.items():
            if _HEADER_INJECTION.search(name) or _HEADER_INJECTION.search(value):
                self.send_error(400, "bad header")
                return
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length) if length else None
        upstream = http.client.HTTPConnection("127.0.0.1", self.upstream_port, timeout=60)
        headers = {k: v for k, v in self.headers.items() if k.lower() != "host"}
        headers["Host"] = LAN_HOST
        try:
            upstream.request(self.command, self.path, body=body, headers=headers)
            response = upstream.getresponse()
            data = response.read()
        except Exception as error:  # the proxy reports, not crashes
            upstream.close()
            self.send_error(502, str(error))
            return
        upstream.close()
        try:
            for key, value in response.getheaders():
                if _HEADER_INJECTION.search(key) or _HEADER_INJECTION.search(value):
                    self.send_error(400, "bad upstream header")
                    return
            self.send_response(response.status)
            for key, value in response.getheaders():
                if key.lower() in (
                    "transfer-encoding",
                    "content-length",
                    "connection",
                    "keep-alive",
                ):
                    continue
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except BrokenPipeError:
            # The browser hung up mid-answer — nothing to report anywhere.
            pass

    # http.server's own contract names these attributes; the linter's
    # mixedCase rule does not know that.
    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_OPTIONS = _forward  # noqa: N815

    def log_message(self, format: str, *args: object) -> None:
        pass


_HEADER_INJECTION = re.compile("[\r\n]")


def _tls_context(cert_dir: Path) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    # The library default already refuses TLS 1.0/1.1 on this OpenSSL, and
    # the pin makes it explicit: no call path negotiates below TLS 1.2
    # (CodeQL py/insecure-protocol). The test trust never needs older TLS,
    # and Chromium does not use it.
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_dir / "cert.pem", cert_dir / "key.pem")
    return context


def _serve_proxy(port: int, *, tls: bool, upstream: int, cert_dir: Path):
    _free_port(port)
    handler = type("Bound", (_Proxy,), {"upstream_port": upstream})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    if tls:
        server.socket = _tls_context(cert_dir).wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _certificate(cert_dir: Path) -> None:
    subprocess.run(  # noqa: S603
        [  # noqa: S607
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-keyout",
            str(cert_dir / "key.pem"),
            "-out",
            str(cert_dir / "cert.pem"),
            "-days",
            "2",
            "-subj",
            "/CN=" + LAN_HOST,
            "-addext",
            "subjectAltName=DNS:" + LAN_HOST,
        ],
        check=True,
        capture_output=True,
    )


def _trust_profile_home(home: Path, cert_dir: Path) -> None:
    nss = home / ".pki" / "nssdb"
    nss.mkdir(parents=True, exist_ok=True)
    db = "sql:" + str(nss)
    # certutil comes from PATH (the skip above names it when absent); the
    # subprocess inherits this process's environment.
    subprocess.run(  # noqa: S603
        ["certutil", "-N", "-d", db, "--empty-password"],  # noqa: S607
        check=True,
        capture_output=True,
    )
    subprocess.run(  # noqa: S603
        [  # noqa: S607
            "certutil",
            "-A",
            "-d",
            db,
            "-t",
            "C,,",
            "-n",
            "narrare-test-ca",
            "-i",
            str(cert_dir / "cert.pem"),
        ],
        check=True,
        capture_output=True,
    )


def _lan_stack() -> Stack:
    stack = acquire_stack(
        "writing-recovery-lan",
        database=DATABASE,
        seed_user=False,
        env={
            "NARRE_WEB_DIST": str(DIST),
            "NARRE_ALLOWED_ORIGINS": ",".join(
                [
                    "https://" + LAN_HOST,
                    "http://" + LAN_HOST,
                ]
            ),
        },
    )
    stack.reset_database()
    setup_result = complete_setup()
    delete_novel(str(setup_result["novel_id"]))
    return stack


def test_recovery_lan_https_trust_boundary(tmp_path: Path) -> None:
    """One LAN hostname, three honest faces, all on the built reader:
    untrusted HTTPS is refused with no bypass; profile-local certutil trust
    in a temporary HOME lets the app and the offline reader work; insecure
    HTTP names the limit. The hostname resolves only inside the test
    browser, and machine trust stays untouched."""
    skip_build = _skip_without_build()
    if skip_build:
        pytest.skip(skip_build)
    skip_nss = _skip_without_certutil()
    if skip_nss:
        pytest.skip(skip_nss)
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright

    work = tmp_path
    cert_dir = work / "lan"
    cert_dir.mkdir()
    _certificate(cert_dir)
    stack = _lan_stack()
    rules = "MAP " + LAN_HOST + " 127.0.0.1:" + str(TLS_PORT)
    plain_rules = "MAP " + LAN_HOST + " 127.0.0.1:" + str(HTTP_PORT)
    tls_server = None
    plain_server = None
    try:
        api_port = urlparse(API_URL).port
        assert api_port is not None, "the API URL carries no port"
        tls_server = _serve_proxy(TLS_PORT, tls=True, upstream=api_port, cert_dir=cert_dir)
        plain_server = _serve_proxy(HTTP_PORT, tls=False, upstream=api_port, cert_dir=cert_dir)

        def lan_interactions() -> None:
            with sync_playwright() as playwright:
                chromium = playwright.chromium

                # --- Without trust the certificate is refused, no bypass.
                context_a = chromium.launch_persistent_context(
                    str(work / "profile-a"),
                    locale="de-DE",
                    args=["--host-resolver-rules=" + rules],
                )
                page_a = context_a.pages[0]
                try:
                    page_a.goto(
                        "https://" + LAN_HOST + "/recovery/", wait_until="load", timeout=15000
                    )
                    raise AssertionError("the untrusted origin loaded")
                except BrowserError as error:
                    assert "ERR_CERT_AUTHORITY_INVALID" in str(error), str(error)
                finally:
                    context_a.close()

                # --- Profile-local trust: the app and the offline reader work.
                home_b = work / "home-trusted"
                home_b.mkdir()
                _trust_profile_home(home_b, cert_dir)
                context_b = chromium.launch_persistent_context(
                    str(work / "profile-b"),
                    locale="de-DE",
                    args=["--host-resolver-rules=" + rules],
                    env={"HOME": str(home_b)},
                )
                page_b = context_b.pages[0]
                try:
                    novel = create_novel("Das LAN-Buch")
                    chapter = create_chapter(str(novel["id"]), "Kapitel")
                    write_scene(str(chapter["id"]), "", title="Szene")
                    page_b.goto(
                        "https://" + LAN_HOST + "/novels/" + str(novel["id"]),
                        wait_until="load",
                        timeout=30000,
                    )
                    page_b.wait_for_selector(
                        "[contenteditable='true'], [role='textbox']", timeout=30000
                    )
                    assert page_b.evaluate("window.isSecureContext") is True
                    deadline = time.monotonic() + 20
                    activated = False
                    while time.monotonic() < deadline:
                        if page_b.evaluate(
                            "navigator.serviceWorker.getRegistration('/recovery/')"
                            ".then(r => Boolean(r && r.active))"
                        ):
                            activated = True
                            break
                        page_b.wait_for_timeout(100)
                    assert activated, "the recovery worker never activated over trusted LAN HTTPS"
                    page_b.get_by_role("textbox").first.click()
                    page_b.keyboard.insert_text("Der LAN-Entwurf.")
                    page_b.wait_for_timeout(700)
                    context_b.set_offline(True)
                    page_b.goto(
                        "https://" + LAN_HOST + "/recovery/", wait_until="load", timeout=20000
                    )
                    assert (
                        page_b.locator("h1").first.text_content() == "Entwürfe retten — ohne Server"
                    )
                    assert (
                        page_b.locator("article .draft__text").first.text_content()
                        == "Der LAN-Entwurf."
                    )
                    assert page_b.evaluate("navigator.onLine") is False
                finally:
                    context_b.close()

                # --- Insecure HTTP on the LAN name: the honest limit.
                context_c = chromium.launch_persistent_context(
                    str(work / "profile-c"),
                    locale="de-DE",
                    args=["--host-resolver-rules=" + plain_rules],
                )
                page_c = context_c.pages[0]
                try:
                    page_c.goto(
                        "http://" + LAN_HOST + "/recovery/", wait_until="load", timeout=20000
                    )
                    note = page_c.locator("#reader-note")
                    note.wait_for(state="visible", timeout=10000)
                    assert page_c.evaluate("window.isSecureContext") is False
                    assert "HTTPS oder localhost" in (note.text_content() or "")
                finally:
                    context_c.close()

        _run_without_loop(lan_interactions)
    finally:
        if plain_server is not None:
            plain_server.shutdown()
            plain_server.server_close()
        if tls_server is not None:
            tls_server.shutdown()
            tls_server.server_close()
        stack.stop_api()
        if stack.web:
            stack.web.terminate()


def test_the_delivery_proxy_refuses_header_injection(tmp_path: Path) -> None:
    """A header name or value carrying CR or LF splits responses: the LAN
    proxy validates both sides — what the client sent and what the upstream
    answered — and refuses with a fixed 400, echoing nothing (CodeQL
    py/http-response-splitting)."""
    import socket

    class Echo(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            evil = self.headers.get("X-Evil", "")
            body = b"upstream"
            self.send_response(200)
            self.send_header("X-Evil-Seen", evil)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    _free_port(8947)
    upstream = http.server.ThreadingHTTPServer(("127.0.0.1", 8947), Echo)
    threading.Thread(target=upstream.serve_forever, daemon=True).start()
    proxy = _serve_proxy(8946, tls=False, upstream=8947, cert_dir=tmp_path)
    try:
        # The folded line keeps the newline inside ONE header value — the
        # raw spelling a split attempt would use.
        with socket.create_connection(("127.0.0.1", 8946), timeout=10) as client:
            client.sendall(
                b"GET / HTTP/1.1\r\n"
                b"Host: " + LAN_HOST.encode() + b"\r\n"
                b"X-Evil: a\n\tinjected-marker\r\n"
                b"Connection: close\r\n\r\n"
            )
            response = b""
            while True:
                part = client.recv(4096)
                if not part:
                    break
                response += part
        first_line = response.split(b"\r\n", 1)[0]
        assert b"400" in first_line, response[:200]
        assert b"injected-marker" not in response, response[:200]
    finally:
        proxy.shutdown()
        proxy.server_close()
        upstream.shutdown()
        upstream.server_close()


def test_the_delivery_tls_context_keeps_the_library_minimum(tmp_path: Path) -> None:
    """The proxy's TLS context never negotiates below TLS 1.2 (CodeQL
    py/insecure-protocol): the test trust never needs TLS 1.0/1.1 and
    Chromium does not use it."""
    cert_dir = tmp_path / "cert"
    cert_dir.mkdir()
    _certificate(cert_dir)
    context = _tls_context(cert_dir)
    assert context.minimum_version >= ssl.TLSVersion.TLSv1_2
