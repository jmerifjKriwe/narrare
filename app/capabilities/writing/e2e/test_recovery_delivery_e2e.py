"""The recovery reader's built delivery, proven as committed nodes.

The reader is ONE worker-embedded document at the fixed address /recovery/,
carried entirely in the worker script's bytes. These nodes prove the built
output, not a dev server: the static server can die entirely and the reader
still answers; a corrupted worker script never activates (the refusal names
itself); a real second generation swaps in and serves different bytes; the
LAN shapes hold — untrusted HTTPS refused without any certificate bypass,
trusted HTTPS accepted with a profile-local certutil trust in a temporary
browser HOME, insecure LAN HTTP naming the limit. Each LAN face is served
by the application itself: the same uvicorn command the stack runs, started
twice more (one TLS listener, one plain) from the stack's own environment —
no test-side code parses or writes HTTP headers. The LAN hostname resolves
only inside the test browser; machine trust stays untouched.

The build output is required, never a silent skip: a missing web/dist
fails the nodes loudly and names `just build` (the E2E workflow builds it
before the writing suite). The optional tool prerequisites — the vendored
certutil, openssl — skip their node with an explicit reason. Handmade
browser contexts use locale de-DE.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from app.capabilities.writing.e2e.helpers import (
    DATABASE,
    complete_setup,
    create_chapter,
    create_novel,
    delete_novel,
    write_scene,
)
from app.kernel.testing.e2e_guard import (
    RUN_ID_ENV,
    RUN_OWNER_ENV,
    ProcessRecord,
    forget_process,
    record_process,
)
from app.kernel.testing.stack import acquire_stack

if TYPE_CHECKING:
    from collections.abc import Callable

    import uvicorn
    from playwright.sync_api import Page

    from app.kernel.testing.stack import Stack

pytestmark = [pytest.mark.e2e, pytest.mark.timeout(240)]

REPO = Path(__file__).resolve().parents[4]
DIST = REPO / "web" / "dist"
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


def _require_build() -> None:
    """The built recovery delivery proves web/dist; a missing build is a
    setup failure naming the command, never a silent skip."""
    if not (DIST / "recovery" / "index.html").is_file():
        pytest.fail(
            "the built recovery delivery needs web/dist — run `just build` first "
            "(the E2E workflow builds it before the writing suite)",
            pytrace=False,
        )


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
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    server._thread = thread  # type: ignore[attr-defined]  stopped with its thread
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return server
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("the static server never came up")


def _stop_static(server: uvicorn.Server) -> None:
    """Stop one static delivery server and wait for its serving thread to
    end: the listener is silent before this test leaves or rebinds the port,
    whether the assertions passed or failed."""
    server.should_exit = True
    thread = getattr(server, "_thread", None)
    if thread is not None:
        thread.join(timeout=15)
        if thread.is_alive():
            raise RuntimeError("the static delivery server thread never stopped")


def _wait_worker_active(page: Page, deadline_s: float = 20.0) -> None:
    end = time.monotonic() + deadline_s
    while time.monotonic() < end:
        if page.evaluate(
            "navigator.serviceWorker.getRegistration('/recovery/')"
            ".then(r => Boolean(r && r.active && r.active.state === 'activated'"
            " && navigator.serviceWorker.controller === r.active))"
        ):
            return
        page.wait_for_timeout(100)
    raise AssertionError("the recovery generation never activated")


UPDATE_AND_ACTIVATE = """async () => {
  const r = await navigator.serviceWorker.getRegistration('/recovery/');
  if (!r) return 'no registration';
  const previous = r.active;
  let updated = null;
  const onUpdate = () => { updated = r.installing || r.waiting || r.active; };
  r.addEventListener('updatefound', onUpdate);
  try {
    await r.update();
  } catch (error) {
    r.removeEventListener('updatefound', onUpdate);
    return String(error);
  }
  const deadline = performance.now() + 20000;
  while (performance.now() < deadline) {
    const candidate = updated || r.installing || r.waiting
      || (r.active !== previous ? r.active : null);
    if (candidate && candidate.state === 'activated'
        && r.active === candidate
        && navigator.serviceWorker.controller === candidate) {
      r.removeEventListener('updatefound', onUpdate);
      return 'active';
    }
    await new Promise(resolve => setTimeout(resolve, 25));
  }
  r.removeEventListener('updatefound', onUpdate);
  return 'not active';
}"""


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
    _require_build()
    from playwright.sync_api import sync_playwright

    port = _free_port(8941)
    server: uvicorn.Server | None = None
    restart: uvicorn.Server | None = None
    base = "http://127.0.0.1:" + str(port)
    work = tmp_path
    profile = work / "profile"
    gen_attribute = "document.querySelector('main.reader')?.dataset.generation"
    gen_attribute_or_one = gen_attribute + " ?? '1'"
    # The shared build output stays read-only: the worker upgrades write and
    # restore a private copy, so parallel tests and a killed run never see a
    # truncated or corrupt worker in web/dist.
    isolated = work / "dist"
    shutil.copytree(DIST / "recovery", isolated / "recovery")
    worker_copy = isolated / "recovery" / "recovery-worker.js"

    def interactions() -> None:
        nonlocal restart, server
        # Runs on a loop-free thread (the module's xdist note above).
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(str(profile), locale="de-DE")
            page = None
            events: list[str] = []

            def record(kind: str, detail: str) -> None:
                events.append(f"{kind}: {detail}")

            try:
                context.tracing.start(screenshots=True, snapshots=True, sources=True)
                page = context.pages[0]
                page.on("console", lambda message: record(f"console[{message.type}]", message.text))
                page.on("pageerror", lambda error: record("pageerror", str(error)))
                page.on(
                    "requestfailed",
                    lambda request: record(
                        "requestfailed", f"{request.method} {request.url} ({request.failure})"
                    ),
                )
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
                # Stop it deterministically (join its thread) before reloading
                # offline and before the restart binds the same port.
                assert server is not None
                _stop_static(server)
                server = None
                page.reload(wait_until="load", timeout=20000)
                assert page.locator("h1").text_content() == heading
                assert page.locator("article .draft__text").first.text_content() == draft

                # A corrupted script is the interrupted upgrade: update()
                # refuses with a named reason and the old generation stays.
                good = worker_copy.read_bytes()
                restart = _serve_static(isolated, port)
                try:
                    worker_copy.write_bytes(b"this is not a service worker script (((")
                    reason = page.evaluate(
                        "navigator.serviceWorker.getRegistration('/recovery/')"
                        ".then(r => r.update()).then("
                        "() => 'updated', error => String(error))"
                    )
                    assert "evaluation" in reason, reason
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
                    worker_copy.write_bytes(
                        good.replace(
                            b'<main class=\\"reader\\">',
                            b'<main class=\\"reader\\" data-generation=\\"2\\">',
                        )
                    )
                    outcome = page.evaluate(UPDATE_AND_ACTIVATE)
                    assert outcome == "active", outcome
                    page.reload(wait_until="load", timeout=20000)
                    assert page.evaluate(gen_attribute) == "2"
                    assert page.locator("article .draft__text").first.text_content() == draft

                    # Restoring the first bytes swaps back.
                    worker_copy.write_bytes(good)
                    restored = page.evaluate(UPDATE_AND_ACTIVATE)
                    assert restored == "active", restored
                    page.reload(wait_until="load", timeout=20000)
                    assert page.evaluate(gen_attribute_or_one) == "1"
                    assert page.locator("article .draft__text").first.text_content() == draft
                finally:
                    # Restore the private worker copy and stop the restarted
                    # listener unconditionally — even when an upgrade
                    # assertion failed — and wait for it to go silent
                    # before the context closes or the test leaves.
                    try:
                        worker_copy.write_bytes(good)
                    finally:
                        try:
                            _stop_static(restart)
                        finally:
                            restart = None
            except BaseException as error:
                diagnostics = list(events[-50:])
                try:
                    artifacts = Path("test-results")
                    artifacts.mkdir(parents=True, exist_ok=True)
                    screenshot = artifacts / "recovery-delivery-worker-upgrades.png"
                    assert page is not None
                    page.screenshot(path=str(screenshot), full_page=True)
                    diagnostics.append(f"screenshot: {screenshot}")
                except Exception as capture_error:
                    diagnostics.append(f"screenshot failed: {capture_error}")
                try:
                    artifacts = Path("test-results")
                    artifacts.mkdir(parents=True, exist_ok=True)
                    trace = artifacts / "recovery-delivery-worker-upgrades.zip"
                    trace.unlink(missing_ok=True)
                    context.tracing.stop(path=str(trace))
                    diagnostics.append(f"trace: {trace}")
                except Exception as capture_error:
                    diagnostics.append(f"trace failed: {capture_error}")
                message = "browser diagnostics:\n" + "\n".join(diagnostics)
                error.add_note(message)
                print(message, file=sys.stderr)
                raise
            else:
                with suppress(Exception):
                    context.tracing.stop()
            finally:
                context.close()

    try:
        server = _serve_static(isolated, port)
        _run_without_loop(interactions)
    finally:
        if restart is not None:
            _stop_static(restart)
        if server is not None:
            _stop_static(server)


def _skip_without_openssl() -> str | None:
    if shutil.which("openssl") is None:
        return "openssl is not on PATH: no test certificate for the LAN listener (needed: openssl)"
    return None


_LISTENER_GRACE = 15.0
"""The shutdown grace one LAN listener's process group gets, SIGTERM before
SIGKILL — the stack's own shutdown contract, so no listener stays on 8443
or 8081."""

_LISTENER_BOOT_BUDGET = 180.0
"""How long one LAN listener may take to answer: the stack's own boot budget
for the same application (`_wait_for`'s default in app/kernel/testing/stack.py)
— the LAN listener is that application, started twice more."""


def _group_alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    return True


def _listener_log(process: subprocess.Popen[bytes]) -> str:
    """Whatever the listener wrote, read back from the object that holds the
    open file — the stack's own log-reading shape (app/kernel/testing/stack.py,
    ``_read_log``), so a failure message carries the child's last words."""
    log_file = getattr(process, "_log_file", None)
    if log_file is None:
        return ""
    try:
        log_file.flush()
        log_file.seek(0)
        return log_file.read().decode(errors="replace")
    except OSError, ValueError:
        return ""


def _record_listener(stack: Stack, process: subprocess.Popen[bytes], port: int) -> None:
    """Register one LAN listener with the machine guard, the way the stack
    registers its own API (app/kernel/testing/stack.py, ``_spawn_api``): the
    run identity comes from the stack's environment under the public
    RUN_ID_ENV / RUN_OWNER_ENV constants, the child leads its own group, and
    kind and marker name what the reaper verifies on a uvicorn command line
    (``record_ownership``: run id in a member's environment, marker and port
    on its cmdline for kind ``api``). Without a run identity the listener
    proceeds unregistered, as the stack does; a registration failure ends the
    process before the error re-raises."""
    run_id = stack.environment.get(RUN_ID_ENV, "").strip()
    owner_raw = stack.environment.get(RUN_OWNER_ENV, "").strip()
    try:
        owner_pid = int(owner_raw)
    except ValueError:
        return
    if not run_id or owner_pid <= 0:
        return
    # Set before the registration: a failed or half-written registration is
    # still forgotten once the process has ended.
    process._record_run_id = run_id  # type: ignore[attr-defined]
    try:
        record_process(
            ProcessRecord(
                run_id=run_id,
                owner_pid=owner_pid,
                pid=process.pid,
                pgid=process.pid,
                port=port,
                kind="api",
                marker="uvicorn",
            )
        )
    except BaseException:
        # Cleanup must never mask the registration failure itself.
        with suppress(Exception):
            _end_listener(process)
        raise


def _serve_app(
    stack: Stack, port: int, *, cert_dir: Path | None, log_dir: Path
) -> subprocess.Popen[bytes]:
    """The application itself as a LAN listener: the same uvicorn command the
    stack spawns, on its own port with the stack's own environment (same
    database, secret, allowed origins with the LAN host, NARRE_WEB_DIST) —
    with uvicorn's TLS when a certificate is given, plain otherwise. No test
    code parses or writes HTTP headers: the listener receives the browser's
    own Host header, and OriginGuard drops the port itself. The child leads
    its own process group, writes its output to a file under ``log_dir`` and
    is recorded with the machine guard; the process returns once its listener
    answers. Every failure path — a child that exits early, one that never
    answers — ends the process group and forgets the record before the error
    raises, with the child's log tail in the message."""
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.api.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    if cert_dir is not None:
        command += [
            "--ssl-certfile",
            str(cert_dir / "cert.pem"),
            "--ssl-keyfile",
            str(cert_dir / "key.pem"),
        ]
    log_file = (log_dir / f"lan-{port}.log").open("w+b")
    process = subprocess.Popen(  # noqa: S603  fixed argument list, this interpreter
        command,
        cwd=REPO,
        env=stack.environment,
        start_new_session=True,
        stdout=log_file,
        stderr=subprocess.STDOUT,
    )
    process._log_file = log_file  # type: ignore[attr-defined]
    _record_listener(stack, process, port)
    try:
        deadline = time.monotonic() + _LISTENER_BOOT_BUDGET
        while True:
            if process.poll() is not None:
                output = _listener_log(process)
                raise RuntimeError(
                    f"the LAN listener on {port} exited {process.returncode}:\n{output[-2000:]}"
                )
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    return process
            except OSError:
                if time.monotonic() > deadline:
                    output = _listener_log(process)
                    raise RuntimeError(
                        f"the LAN listener on {port} never answered within "
                        f"{_LISTENER_BOOT_BUDGET:g} s:\n{output[-2000:]}"
                    ) from None
                time.sleep(0.1)
    except BaseException:
        # A listener that never became ready must not outlive this run —
        # neither on a raised readiness timeout nor on a cancelled job: end
        # the group (and forget its record) before the error spreads. The
        # orphan reaper can only act on what the registry still names.
        with suppress(Exception):
            _end_listener(process)
        raise


def _end_listener(process: subprocess.Popen[bytes]) -> None:
    """End one LAN listener's whole process group and wait for the exit:
    SIGTERM, then SIGKILL when the group outlives the grace — the port falls
    silent, not just the leader. Once the process has ended, its machine
    guard record is forgotten: the registry never names a listener that is
    gone."""
    pgid = process.pid  # start_new_session=True: the child leads its own group
    with suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + _LISTENER_GRACE
    while _group_alive(pgid) and time.monotonic() < deadline:
        process.poll()  # reap a dead leader, or the zombie keeps the group
        time.sleep(0.1)
    if _group_alive(pgid):
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(pgid, signal.SIGKILL)
        deadline = time.monotonic() + _LISTENER_GRACE
        while _group_alive(pgid) and time.monotonic() < deadline:
            process.poll()
            time.sleep(0.1)
    if process.poll() is None:
        process.wait(timeout=_LISTENER_GRACE)
    run_id = getattr(process, "_record_run_id", None)
    if run_id:
        forget_process(run_id, process.pid)
    log_file = getattr(process, "_log_file", None)
    if log_file is not None:
        log_file.close()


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
    HTTP names the limit. The HTTPS and HTTP faces are the application
    itself — uvicorn's own TLS on one port, its plain listener on another —
    never a test-side proxy. The hostname resolves only inside the test
    browser, and machine trust stays untouched."""
    _require_build()
    skip_nss = _skip_without_certutil()
    if skip_nss:
        pytest.skip(skip_nss)
    skip_openssl = _skip_without_openssl()
    if skip_openssl:
        pytest.skip(skip_openssl)
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright

    work = tmp_path
    cert_dir = work / "lan"
    cert_dir.mkdir()
    _certificate(cert_dir)
    stack = _lan_stack()
    rules = "MAP " + LAN_HOST + " 127.0.0.1:" + str(TLS_PORT)
    plain_rules = "MAP " + LAN_HOST + " 127.0.0.1:" + str(HTTP_PORT)
    tls_listener: subprocess.Popen[bytes] | None = None
    plain_listener: subprocess.Popen[bytes] | None = None
    try:
        # The ports must be ours alone: a stale listener from an earlier run
        # would be the one thing the readiness probe cannot tell from the
        # application.
        _free_port(TLS_PORT)
        _free_port(HTTP_PORT)
        tls_listener = _serve_app(stack, TLS_PORT, cert_dir=cert_dir, log_dir=work)
        plain_listener = _serve_app(stack, HTTP_PORT, cert_dir=None, log_dir=work)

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
                    scene = write_scene(str(chapter["id"]), "", title="Szene")
                    scene_id = str(scene["id"])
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
                    # Offline first: a landed server save acknowledges and
                    # deletes the local draft, while the recovery reader only
                    # shows drafts the server never acknowledged. Then wait
                    # for the capture's own commit into the draft store, not
                    # a wall-clock window around its 500 ms write bound.
                    context_b.set_offline(True)
                    page_b.get_by_role("textbox").first.click()
                    page_b.keyboard.insert_text("Der LAN-Entwurf.")
                    page_b.wait_for_function(
                        """async ([sceneId, text]) => {
                          for (;;) {
                            const databases = await indexedDB.databases();
                            if (databases.some(
                              database => database.name === 'narrare-writing-drafts'
                            )) {
                              const db = await new Promise((resolve, reject) => {
                                const request = indexedDB.open('narrare-writing-drafts');
                                request.onsuccess = () => resolve(request.result);
                                request.onerror = () => reject(request.error);
                              });
                              try {
                                if (db.objectStoreNames.contains('drafts')) {
                                  const drafts = await new Promise((resolve, reject) => {
                                    const request = db.transaction('drafts')
                                      .objectStore('drafts').getAll();
                                    request.onsuccess = () => resolve(request.result);
                                    request.onerror = () => reject(request.error);
                                  });
                                  if (drafts.some(
                                    draft => draft.sceneId === sceneId && draft.text === text
                                  )) return true;
                                }
                              } finally {
                                db.close();
                              }
                            }
                            await new Promise(resolve => requestAnimationFrame(resolve));
                          }
                        }""",
                        arg=[scene_id, "Der LAN-Entwurf."],
                    )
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
        for listener in (plain_listener, tls_listener):
            if listener is not None:
                _end_listener(listener)
        stack.stop_api()
        if stack.web:
            stack.web.terminate()
