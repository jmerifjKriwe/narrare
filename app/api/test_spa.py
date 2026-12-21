"""The built web app, served by the API: deep links work, misses stay misses.

One process serves the product: FastAPI answers /api, the built SPA answers
every other path. The failures this pins, each of which reaches the user:

* a deep link (``/novels/<id>``) returns 404 because no file has that name;
* a missing bundle returns the shell with 200, so the browser reports a syntax
  error instead of a missing file;
* an unknown ``/api`` path returns HTML, so the client parses a page as JSON;
* the shell is cached, so the next release keeps loading the old bundle;
* the third-party notices 404, so the app serves bundled code whose licenses
  demand an accompanying notice;
* a build-root file from ``web/public/`` (a font, a favicon) 404s, so the brand
  typography and the tab icon never load in production;
* a traversal or NUL-byte path reaches a file outside the build root or raises
  instead of answering 404.
"""

from typing import TYPE_CHECKING

from httpx import ASGITransport, AsyncClient

from app.api.main import create_app

if TYPE_CHECKING:
    from pathlib import Path

SHELL = "<!doctype html><title>Narrare</title>"
ASSET = "console.log('narrare')"


def _dist(root: Path) -> Path:
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(SHELL, encoding="utf-8")
    (root / "assets" / "app-abc123.js").write_text(ASSET, encoding="utf-8")
    return root


def _client(dist: Path) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=create_app(dist=dist)), base_url="http://localhost"
    )


async def test_a_deep_link_returns_the_shell_uncached(tmp_path: Path) -> None:
    async with _client(_dist(tmp_path)) as client:
        response = await client.get("/novels/6f1c1c1e-0000-4000-8000-000000000000")

    assert response.status_code == 200
    assert response.text == SHELL
    assert response.headers["cache-control"] == "no-store"


async def test_a_hashed_asset_is_served_as_immutable(tmp_path: Path) -> None:
    async with _client(_dist(tmp_path)) as client:
        response = await client.get("/assets/app-abc123.js")

    assert response.status_code == 200
    assert response.text == ASSET
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


async def test_the_third_party_notices_are_served_uncached(tmp_path: Path) -> None:
    # The minifier strips license comments, so this file is the only place the
    # bundled libraries' license texts reach the recipient of the app. It has a
    # suffix, so without a route of its own the catch-all would 404 it.
    dist = _dist(tmp_path)
    (dist / "THIRD-PARTY-NOTICES.txt").write_text("react@19.3.0 MIT", encoding="utf-8")

    async with _client(dist) as client:
        response = await client.get("/THIRD-PARTY-NOTICES.txt")

    assert response.status_code == 200
    assert response.text == "react@19.3.0 MIT"
    assert response.headers["cache-control"] == "no-store"


async def test_without_notices_the_path_stays_a_404(tmp_path: Path) -> None:
    # A build that predates the notices generator must not answer with the
    # shell: a browser following the URL would parse HTML as plain text.
    async with _client(_dist(tmp_path)) as client:
        response = await client.get("/THIRD-PARTY-NOTICES.txt")

    assert response.status_code == 404
    assert response.text != SHELL


async def test_a_missing_asset_is_a_404_not_the_shell(tmp_path: Path) -> None:
    async with _client(_dist(tmp_path)) as client:
        response = await client.get("/assets/missing.js")

    assert response.status_code == 404
    assert response.text != SHELL


async def test_an_encoded_traversal_out_of_assets_is_a_404(tmp_path: Path) -> None:
    # The asset route takes the request path, which arrives from the client.
    # A dot segment is percent-encoded here: an HTTP client normalizes a
    # literal `..` before the request leaves, so only the encoded form arrives
    # at the handler with the dots intact — and it must stay a 404.
    dist = _dist(tmp_path)
    (dist / "secret.txt").write_text("SECRET", encoding="utf-8")

    async with _client(dist) as client:
        for path in (
            "/assets/%2e%2e%2fsecret.txt",
            "/assets/..%2fsecret.txt",
            "/assets/sub/%2e%2e/%2e%2e/secret.txt",
        ):
            response = await client.get(path)

            assert response.status_code == 404, path
            assert "SECRET" not in response.text, path


async def test_a_symlink_out_of_assets_is_a_404(tmp_path: Path) -> None:
    # A link inside the build directory that points out of it is not a file of
    # the app: resolving the request path must not serve its target.
    dist = _dist(tmp_path)
    (dist / "secret.txt").write_text("SECRET", encoding="utf-8")
    (dist / "assets" / "escape.js").symlink_to(dist / "secret.txt")

    async with _client(dist) as client:
        response = await client.get("/assets/escape.js")

    assert response.status_code == 404
    assert "SECRET" not in response.text


async def test_a_missing_root_file_is_not_the_shell(tmp_path: Path) -> None:
    # Files from public/ land at the root, not under /assets. The catch-all must
    # not answer them: a browser asking for a favicon and receiving HTML is a
    # console error, and a manifest receiving HTML breaks installation.
    async with _client(_dist(tmp_path)) as client:
        response = await client.get("/favicon.ico")

    assert response.status_code == 404
    assert response.text != SHELL


async def test_a_root_font_is_served_and_revalidated(tmp_path: Path) -> None:
    # Vite copies web/public/ to the build root, and the built stylesheet asks
    # for the fonts by absolute URL. Without a root-file route every page falls
    # back to system fonts in production.
    dist = _dist(tmp_path)
    (dist / "fonts").mkdir()
    (dist / "fonts" / "eb-garamond-latin.woff2").write_bytes(b"wOF2")

    async with _client(dist) as client:
        response = await client.get("/fonts/eb-garamond-latin.woff2")

    assert response.status_code == 200
    assert response.content == b"wOF2"
    assert response.headers["content-type"] == "font/woff2"
    # The name carries no content hash: the browser may keep the bytes but must
    # revalidate, so a release replaces a changed font instead of serving a
    # stale copy, and an unchanged one costs a 304 instead of a re-download.
    assert response.headers["cache-control"] == "no-cache"


async def test_a_root_font_answers_304_when_unchanged(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    (dist / "fonts").mkdir()
    (dist / "fonts" / "eb-garamond-latin.woff2").write_bytes(b"wOF2")

    async with _client(dist) as client:
        first = await client.get("/fonts/eb-garamond-latin.woff2")
        again = await client.get(
            "/fonts/eb-garamond-latin.woff2",
            headers={"If-None-Match": first.headers["etag"]},
        )

    assert again.status_code == 304
    assert not again.content


async def test_a_changed_root_font_is_served_with_the_new_body(tmp_path: Path) -> None:
    # A stale ETag must not pin the old bytes: after a release the file changes
    # and the revalidation has to answer 200 with the new body.
    dist = _dist(tmp_path)
    (dist / "fonts").mkdir()
    font = dist / "fonts" / "eb-garamond-latin.woff2"
    font.write_bytes(b"old-font")

    async with _client(dist) as client:
        first = await client.get("/fonts/eb-garamond-latin.woff2")
        font.write_bytes(b"new-font-body")
        changed = await client.get(
            "/fonts/eb-garamond-latin.woff2",
            headers={"If-None-Match": first.headers["etag"]},
        )

    assert changed.status_code == 200
    assert changed.content == b"new-font-body"


async def test_a_root_font_revalidates_with_if_modified_since(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    (dist / "fonts").mkdir()
    (dist / "fonts" / "eb-garamond-latin.woff2").write_bytes(b"wOF2")

    async with _client(dist) as client:
        first = await client.get("/fonts/eb-garamond-latin.woff2")
        unchanged = await client.get(
            "/fonts/eb-garamond-latin.woff2",
            headers={"If-Modified-Since": first.headers["last-modified"]},
        )
        older = await client.get(
            "/fonts/eb-garamond-latin.woff2",
            headers={"If-Modified-Since": "Thu, 01 Jan 1970 00:00:00 GMT"},
        )

    assert unchanged.status_code == 304
    assert older.status_code == 200
    assert older.content == b"wOF2"


async def test_a_root_favicon_is_served_with_no_cache(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    (dist / "favicon.svg").write_text("<svg/>", encoding="utf-8")

    async with _client(dist) as client:
        response = await client.get("/favicon.svg")

    assert response.status_code == 200
    assert response.text == "<svg/>"
    assert response.headers["content-type"] == "image/svg+xml"
    assert response.headers["cache-control"] == "no-cache"


async def test_a_missing_root_font_is_a_404(tmp_path: Path) -> None:
    async with _client(_dist(tmp_path)) as client:
        response = await client.get("/fonts/missing.woff2")

    assert response.status_code == 404
    assert response.text != SHELL


async def test_an_encoded_traversal_out_of_the_build_root_is_a_404(tmp_path: Path) -> None:
    # The root-file route takes the request path, which arrives from the
    # client. Encoded dot segments must not reach a file beside the build.
    dist = _dist(tmp_path / "dist")
    (tmp_path / "secret.txt").write_text("SECRET", encoding="utf-8")

    async with _client(dist) as client:
        for path in (
            "/%2e%2e%2fsecret.txt",
            "/..%2fsecret.txt",
            "/sub/%2e%2e/%2e%2e/secret.txt",
            # Suffixless targets are not files to the catch-all, so without an
            # explicit dot-segment refusal they would answer with the shell.
            "/..%2f..%2fetc%2fpasswd",
        ):
            response = await client.get(path)

            assert response.status_code == 404, path
            assert "SECRET" not in response.text, path
            assert response.text != SHELL, path


async def test_a_nul_byte_in_a_path_is_a_404(tmp_path: Path) -> None:
    # A NUL byte cannot name a file, and realpath raises ValueError on it. The
    # request path is attacker-controlled, so it must be a 404, not a 500.
    async with _client(_dist(tmp_path)) as client:
        for path in ("/%00", "/fonts/%00.woff2", "/assets/%00"):
            response = await client.get(path)

            assert response.status_code == 404, path
            assert response.text != SHELL, path


async def test_a_symlink_out_of_the_build_root_is_a_404(tmp_path: Path) -> None:
    # A link at the build root that points outside it is not a file of the
    # app: resolving the request path must not serve its target.
    dist = _dist(tmp_path / "dist")
    (tmp_path / "secret.txt").write_text("SECRET", encoding="utf-8")
    (dist / "leak.txt").symlink_to(tmp_path / "secret.txt")

    async with _client(dist) as client:
        response = await client.get("/leak.txt")

    assert response.status_code == 404
    assert "SECRET" not in response.text


async def test_an_unknown_api_path_stays_json(tmp_path: Path) -> None:
    async with _client(_dist(tmp_path)) as client:
        response = await client.get("/api/gibtsnicht")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")


async def test_the_shell_does_not_reach_the_openapi_document(tmp_path: Path) -> None:
    # The committed document feeds the typed client: a catch-all in it would
    # rewrite every path in web/lib/api/schema.d.ts on the next `just generate`.
    app = create_app(dist=_dist(tmp_path))

    assert "/{full_path}" not in app.openapi()["paths"]


async def test_without_a_build_the_api_serves_no_html(tmp_path: Path) -> None:
    # Development: Vite serves the app on :3100 and proxies /api here. The API
    # answering HTML would hide a broken Vite process behind a working page.
    async with _client(tmp_path / "kein-build") as client:
        response = await client.get("/")

    assert response.status_code == 404


async def test_recovery_is_a_separate_document_or_a_miss(tmp_path: Path) -> None:
    # The reader mounts only when the build carries it, and then as its own
    # document: a missing reader asset stays a 404 instead of the shell, the
    # page itself is no-store, and the routes precede the SPA catch-all.
    dist = _dist(tmp_path)
    async with _client(dist) as client:
        # Without a reader build the suffixless page path is the SPA catch-all's
        # own shape (the shell); a suffixed reader path must never be.
        assert (await client.get("/recovery/index.html")).status_code == 404
    (dist / "recovery").mkdir()
    (dist / "recovery/index.html").write_text("reader", encoding="utf-8")
    async with _client(dist) as client:
        response = await client.get("/recovery/")
        assert response.status_code == 200
        assert response.text == "reader"
        assert response.headers["cache-control"] == "no-store"
        assert (await client.get("/recovery/missing")).status_code == 404
        # The slashless address is a miss of the fixed scope: the browser
        # lands on the scope's own document, never on a second copy.
        slashless = await client.get("/recovery", follow_redirects=False)
        assert slashless.status_code == 308
        assert slashless.headers["location"] == "/recovery/"


async def test_recovery_assets_serve_with_the_worker_mime_type_and_no_store(tmp_path: Path) -> None:
    dist = _dist(tmp_path)
    (dist / "recovery").mkdir()
    (dist / "recovery/index.html").write_text("reader", encoding="utf-8")
    (dist / "recovery/recovery-worker.js").write_text(
        "self.addEventListener('fetch', () => {});", encoding="utf-8"
    )
    async with _client(dist) as client:
        response = await client.get("/recovery/recovery-worker.js")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/javascript")
        assert response.headers["cache-control"] == "no-store"


async def test_recovery_refuses_traversal_encoded_traversal_nul_and_symlink_out(
    tmp_path: Path,
) -> None:
    dist = _dist(tmp_path)
    (dist / "recovery").mkdir()
    (dist / "recovery/index.html").write_text("reader", encoding="utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("secret", encoding="utf-8")
    link = dist / "recovery" / "leak"
    link.symlink_to(secret)
    async with _client(dist) as client:
        # A dot segment never names a page; the encoded shape is the real
        # attacker spelling, a NUL byte cannot name a file, and a symlink
        # that leaves the reader directory stays a 404 — never a leak.
        assert (await client.get("/recovery/%2e%2e/secret.txt")).status_code == 404
        assert (await client.get("/recovery/..%2fsecret.txt")).status_code == 404
        assert (await client.get("/recovery/leak")).status_code == 404
        nul = await client.get("/recovery/%00")
        assert nul.status_code == 404
