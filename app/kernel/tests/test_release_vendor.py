"""``ReleaseVendor``'s lifecycle: a closed vendor cannot look usable.

The vendor is the update check's shared release source in the tests and the
browser E2E. Its ``__exit__`` stops the server; leaving the URL and the server
attributes set would make a closed vendor answer from nothing while
``base_url`` still looked valid. The exit clears both, and a second ``with``
starts a fresh server.
"""

import httpx

from app.kernel.testing.release_vendor import ReleaseVendor


def test_a_closed_vendor_clears_its_url_and_server() -> None:
    vendor = ReleaseVendor(tag="v1.2.3")

    with vendor:
        assert vendor.base_url != ""

    assert vendor.base_url == ""
    assert vendor._server is None  # pyright: ignore[reportPrivateUsage]
    assert vendor._thread is None  # pyright: ignore[reportPrivateUsage]


def test_a_vendor_can_be_entered_again_after_exit() -> None:
    vendor = ReleaseVendor(tag="v1.2.3")

    with vendor:
        assert vendor.base_url != ""

    with vendor:
        second = vendor.base_url
        response = httpx.get(second)

    assert second != ""
    assert response.status_code == 200
    assert response.json()["tag_name"] == "v1.2.3"
