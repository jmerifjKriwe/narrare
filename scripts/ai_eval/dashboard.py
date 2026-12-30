"""Loopback HTTP server for the AI-eval review dashboard."""

from __future__ import annotations

import secrets
import sys
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import parse_qs, quote, urlsplit

from .dashboard_page import render_detail, render_index
from .github import (
    GitHubClient,
    GitHubSource,
    detect_repository,
    github_token,
)
from .report import FIXTURES
from .review import (
    DashboardState,
    ReviewError,
    build_state,
    detail_for,
    initial_form,
    promote,
    remove,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

MAX_FORM_BYTES = 16_384
CSP = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
_RESPONSE_HEADERS = (
    ("Cache-Control", "no-store"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "same-origin"),
    ("Content-Security-Policy", CSP),
)
_FORM_FIELDS = (
    "record",
    "level",
    "by",
    "on",
    "basis_record",
    "basis_pull_request",
    "record_pull_request",
)


@dataclass(frozen=True)
class DashboardConfig:
    root: Path
    repository: str | None = None
    port: int = 8765
    offline: bool = False


@dataclass(frozen=True)
class DashboardContext:
    root: Path
    token: str
    client: GitHubSource | None
    offline: bool
    datasets_root: Path = FIXTURES


class DashboardServer(HTTPServer):
    context: DashboardContext
    handler_timeout_s: float = 10.0

    def handle_error(self, request: Any, client_address: Any) -> None:
        # An idle or vanished browser connection must not spam a traceback;
        # the single-threaded server simply accepts the next connection.
        if isinstance(sys.exc_info()[1], (TimeoutError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


def create_server(
    config: DashboardConfig,
    *,
    token: str | None = None,
    client: GitHubSource | None = None,
    datasets_root: Path = FIXTURES,
) -> DashboardServer:
    """Bind the review dashboard to 127.0.0.1 only; the context rides on the server."""
    if not 0 <= config.port <= 65535:
        raise ValueError("invalid_arguments")
    if client is None and not config.offline:
        repository = config.repository or detect_repository()
        if repository is not None:
            client = GitHubClient(repository, token=github_token())
    server = DashboardServer(("127.0.0.1", config.port), _Handler)
    server.context = DashboardContext(
        root=config.root,
        token=token if token is not None else secrets.token_urlsafe(24),
        client=client,
        offline=config.offline,
        datasets_root=datasets_root,
    )
    return server


def run_dashboard(
    root: Path,
    *,
    repository: str | None = None,
    port: int = 8765,
    offline: bool = False,
    datasets_root: Path = FIXTURES,
) -> int:
    """Serve the review dashboard until interrupted."""
    try:
        server = create_server(
            DashboardConfig(root=root, repository=repository, port=port, offline=offline),
            datasets_root=datasets_root,
        )
    except OSError:
        raise ValueError("address_unavailable") from None
    client = server.context.client
    print(f"http://127.0.0.1:{server.server_address[1]}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if client is not None:
            client.close()
    return 0


class _Handler(BaseHTTPRequestHandler):
    def setup(self) -> None:
        # Bound every socket read (request line and POST body alike) so an
        # idle preconnection cannot block the single-threaded server forever.
        type(self).timeout = cast("DashboardServer", self.server).handler_timeout_s
        super().setup()

    def _port(self) -> int:
        return cast("DashboardServer", self.server).server_address[1]

    def _host_ok(self) -> bool:
        host = self.headers.get("Host", "")
        return host in (f"127.0.0.1:{self._port()}", f"localhost:{self._port()}")

    def _respond(
        self,
        status: int,
        body: str,
        *,
        content_type: str = "text/html; charset=utf-8",
        location: str | None = None,
    ) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        for name, value in _RESPONSE_HEADERS:
            self.send_header(name, value)
        if location is not None:
            self.send_header("Location", location)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _state(self, context: DashboardContext) -> DashboardState:
        return build_state(
            context.root,
            client=context.client,
            offline=context.offline,
            datasets_root=context.datasets_root,
        )

    def do_GET(self) -> None:
        if not self._host_ok():
            self._respond(403, "Forbidden")
            return
        parsed = urlsplit(self.path)
        if parsed.path != "/":
            self._respond(404, "Not found")
            return
        context = cast("DashboardServer", self.server).context
        query = parse_qs(parsed.query, keep_blank_values=True)
        if query.get("refresh", [""])[0] == "1" and context.client is not None:
            context.client.clear_cache()
        state = self._state(context)
        record = query.get("record", [None])[0]
        if record is None:
            self._respond(200, render_index(state))
            return
        raw_pr = query.get("pr", [None])[0]
        pull_request = (
            None if raw_pr is None else int(raw_pr) if raw_pr.isascii() and raw_pr.isdigit() else -1
        )
        detail = detail_for(state, record, pull_request=pull_request)
        if detail is None:
            document = render_detail(state, None, token=context.token, form={"record": record})
            self._respond(404, document)
            return
        notice = None
        if query.get("saved", [""])[0] == "1":
            notice = "Promotion saved."
        elif query.get("removed", [""])[0] == "1":
            notice = "Promotion removed."
        form = initial_form(detail, basis=query.get("basis", [None])[0])
        document = render_detail(state, detail, token=context.token, form=form, notice=notice)
        self._respond(200, document)

    def do_POST(self) -> None:
        if not self._host_ok():
            self._respond(403, "Forbidden")
            return
        path = urlsplit(self.path).path
        if path not in ("/promote", "/remove"):
            self._respond(404, "Not found")
            return
        origin = self.headers.get("Origin", "")
        host = self.headers.get("Host", "")
        if (
            origin != f"http://{host}"
        ):  # NOSONAR S5332 loopback-only plain-HTTP server; Origin must match its own http origin
            self._respond(403, "Cross-origin request refused")
            return
        media_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if media_type != "application/x-www-form-urlencoded":
            self._respond(403, "Unsupported content type")
            return
        length_value = self.headers.get("Content-Length")
        try:
            length = int(length_value) if length_value is not None else -1
        except ValueError:
            self._respond(400, "Bad request")
            return
        if length < 0:
            self._respond(400, "Bad request")
            return
        if length > MAX_FORM_BYTES:
            self._respond(413, "Payload too large")
            return
        body = self.rfile.read(length)
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError:
            self._respond(400, "Bad request")
            return
        fields = parse_qs(text, keep_blank_values=True)
        token = fields.get("token", [""])[0]
        expected = self._context().token
        if not secrets.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
            self._respond(403, "Forbidden")
            return
        values = {name: rows[0] for name, rows in fields.items()}
        if path == "/promote":
            self._promote(self._context(), values)
        else:
            self._remove(self._context(), values)

    def _context(self) -> DashboardContext:
        return cast("DashboardServer", self.server).context

    def _promote(self, context: DashboardContext, values: Mapping[str, str]) -> None:
        def number(name: str) -> int:
            raw = values.get(name, "")
            if not raw.isascii() or not raw.isdigit():
                return 0
            try:
                value = int(raw)
            except ValueError:
                return 0
            return value if value > 0 else 0

        submitted = {name: values.get(name, "") for name in _FORM_FIELDS}
        try:
            promote(
                context.root,
                record=submitted["record"],
                level=submitted["level"],
                by=submitted["by"],
                on=submitted["on"],
                basis_record=submitted["basis_record"],
                basis_pull_request=number("basis_pull_request"),
                record_pull_request=number("record_pull_request"),
                datasets_root=context.datasets_root,
            )
        except ReviewError as error:
            self._review_error(context, submitted, error)
            return
        location = f"/?record={quote(submitted['record'], safe='')}&saved=1"
        self._respond(303, "", location=location)

    def _remove(self, context: DashboardContext, values: Mapping[str, str]) -> None:
        record = values.get("record", "")
        try:
            remove(context.root, record=record, datasets_root=context.datasets_root)
        except ReviewError as error:
            self._review_error(context, {"record": record}, error)
            return
        location = f"/?record={quote(record, safe='')}&removed=1"
        self._respond(303, "", location=location)

    def _review_error(
        self, context: DashboardContext, form: Mapping[str, str], error: ReviewError
    ) -> None:
        # Rendering a refusal is a local-only page; POST handlers never call GitHub.
        state = build_state(
            context.root, client=None, offline=True, datasets_root=context.datasets_root
        )
        detail = detail_for(state, form.get("record", ""))
        document = render_detail(
            state, detail, token=context.token, form=form, errors=error.problems
        )
        self._respond(422, document)
