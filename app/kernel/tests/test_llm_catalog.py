"""The vendored models.dev catalog: lookup, and what a call costs.

The cost truth table is design D4: a local endpoint is free whatever the
catalog knows, an unknown price is NULL — never 0 — and a priced remote call
is the Mtok sum at write time. The lookup cascade runs exact id → provider
prefix → normalized, first tier wins, and the profile's two columns override
the catalog's. The synthetic snapshots here pin the rules; the smoke tests
hold the vendored file to the shape the rules assume.
"""

from dataclasses import asdict
from json import dumps, loads
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from app.kernel.llm import catalog
from app.kernel.llm.catalog import (
    CatalogError,
    ModelInfo,
    compute_cost,
    effective_info,
    load_catalog,
    snapshot_date,
    vendor_models,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    # What the vendoring fixture installs: the snapshot effective_info reads.
    Install = Callable[[dict[str, ModelInfo]], None]

REMOTE = "https://api.vendor.example/v1"
LOCAL = "http://127.0.0.1:11434/v1"


def priced(input_price: float | None = 3.0, output_price: float | None = 15.0) -> ModelInfo:
    """A catalog entry whose price fields are the given ones, the rest fixed."""
    return ModelInfo(
        context_window=100_000,
        max_output_tokens=4_096,
        input_price_per_mtok=input_price,
        output_price_per_mtok=output_price,
        supports_json_schema=True,
        supports_tools=True,
        supports_vision=False,
    )


def synthetic_snapshot(*, date: str | None) -> str:
    """A one-model snapshot as JSON text, dated or not, shaped like the real one."""
    payload: dict[str, object] = {"models": {"acme/turbo-3": asdict(priced())}}
    if date is not None:
        payload["snapshot_date"] = date
    return dumps(payload)


@pytest.fixture
def re_vendoring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    """Install a synthetic snapshot *file* as the one the cache re-reads.

    The :func:`vendoring` seam swaps the parsed mapping; this one swaps the
    file the parse reads, so the parse itself — damage, dating — is what is
    under test. Resetting ``_catalog`` is what forces the re-read.
    """

    def install(contents: str) -> None:
        snapshot = tmp_path / "models.json"
        snapshot.write_text(contents)
        monkeypatch.setattr(catalog, "SNAPSHOT", snapshot)
        monkeypatch.setattr(catalog, "_catalog", None)  # the cache must re-read
        monkeypatch.setattr(catalog, "_snapshot_date", None)  # the parse re-captures it

    return install


@pytest.fixture
def vendoring(monkeypatch: pytest.MonkeyPatch) -> Install:
    """Install a synthetic snapshot as the one effective_info reads."""

    def install(entries: dict[str, ModelInfo]) -> None:
        monkeypatch.setattr(catalog, "load_catalog", lambda: entries)

    return install


# The cost truth table.


def test_a_priced_remote_call_costs_the_mtok_sum(vendoring: Install) -> None:
    """Verify a priced model with full tokens sums both prices per million."""
    vendoring({"acme/turbo-3": priced()})
    info = effective_info(
        "acme/turbo-3", profile_context_window=None, profile_max_output_tokens=None
    )
    assert info == priced()
    cost = compute_cost(info, input_tokens=1_000, output_tokens=2_000, base_url=REMOTE)
    assert cost == pytest.approx(0.033)  # 1 000 * 3.0 + 2 000 * 15.0, per million


def test_an_unknown_model_on_a_remote_endpoint_costs_null(vendoring: Install) -> None:
    """Verify a model no tier reaches leaves the price unknown, not free."""
    vendoring({"acme/turbo-3": priced()})
    info = effective_info(
        "nope/unknown", profile_context_window=None, profile_max_output_tokens=None
    )
    assert info is None
    cost = compute_cost(info, input_tokens=1_000, output_tokens=2_000, base_url=REMOTE)
    assert cost is None


def test_a_priced_model_on_a_local_endpoint_is_free() -> None:
    """Verify locality beats the catalog's price: the loopback endpoint is free."""
    cost = compute_cost(priced(), input_tokens=1_000, output_tokens=2_000, base_url=LOCAL)
    assert cost == 0.0


def test_an_unknown_model_on_a_local_endpoint_is_still_free() -> None:
    """Verify the local tier comes first: even no info and no tokens are free."""
    cost = compute_cost(None, input_tokens=None, output_tokens=None, base_url=LOCAL)
    assert cost == 0.0


def test_missing_tokens_leave_the_cost_null() -> None:
    """Verify a call the provider did not report usage for stays unpriced."""
    no_input = compute_cost(priced(), input_tokens=None, output_tokens=2_000, base_url=REMOTE)
    no_output = compute_cost(priced(), input_tokens=1_000, output_tokens=None, base_url=REMOTE)
    assert (no_input, no_output) == (None, None)


def test_missing_prices_leave_the_cost_null() -> None:
    """Verify a catalog entry without both prices cannot price a call."""
    no_input = compute_cost(
        priced(input_price=None), input_tokens=1, output_tokens=1, base_url=REMOTE
    )
    no_output = compute_cost(
        priced(output_price=None), input_tokens=1, output_tokens=1, base_url=REMOTE
    )
    assert (no_input, no_output) == (None, None)


def test_an_absent_base_url_prices_as_remote() -> None:
    """Verify a caller with no endpoint to name is not local by that absence."""
    cost = compute_cost(priced(), input_tokens=1_000, output_tokens=2_000, base_url=None)
    assert cost == pytest.approx(0.033)


def test_the_fake_kind_is_free_whatever_the_catalog_knows() -> None:
    """The fake reaches no vendor, so nothing prices it — not even a colliding id.

    A fake profile's model is free text; one that happens to spell a priced
    catalog id must not drag that price onto the fake's audit rows, and a fake
    has no meaningful ``base_url`` for the locality tier to read.
    """
    fake_on_paper = compute_cost(
        priced(),
        input_tokens=1_000,
        output_tokens=2_000,
        base_url=REMOTE,
        kind="fake",
    )
    fake_with_nothing = compute_cost(
        None, input_tokens=None, output_tokens=None, base_url=None, kind="fake"
    )
    assert (fake_on_paper, fake_with_nothing) == (0.0, 0.0)


def test_absurd_token_counts_leave_the_cost_null() -> None:
    """Verify absurd counts cost null, while the fake kind stays free."""
    info = priced()
    for absurd in (10**400, 2**63, -1):
        assert compute_cost(info, input_tokens=absurd, output_tokens=1, base_url=REMOTE) is None
        assert compute_cost(info, input_tokens=1, output_tokens=absurd, base_url=REMOTE) is None
    # The fake kind stays free whatever the counts say (truth table unchanged).
    assert (
        compute_cost(
            info, input_tokens=10**400, output_tokens=10**400, base_url=REMOTE, kind="fake"
        )
        == 0.0
    )


def test_a_real_kind_leaves_the_truth_table_untouched() -> None:
    """Only ``fake`` short-circuits; every other kind prices by the tiers below."""
    unknown_remote = compute_cost(
        None, input_tokens=1_000, output_tokens=2_000, base_url=REMOTE, kind="openai-chat"
    )
    local = compute_cost(
        None, input_tokens=None, output_tokens=None, base_url=LOCAL, kind="openai-chat"
    )
    assert unknown_remote is None
    assert local == 0.0


# The lookup cascade: vendor exact → exact → provider prefix → normalized,
# first tier wins.


def test_the_vendors_exact_id_is_the_first_tier(vendoring: Install) -> None:
    """Verify ``vendor/model`` is tried before the bare tier can answer.

    Two providers serve the same bare model under different vendors; each
    must reach its own vendor's fact sheet, not the bare tier's first match.
    """
    zed = priced(30.0, 60.0)
    vendoring({"aaa/turbo-3": priced(), "zed/turbo-3": zed})
    info = effective_info(
        "turbo-3", vendor="zed", profile_context_window=None, profile_max_output_tokens=None
    )
    assert info is zed  # not the bare tier's aaa/turbo-3


def test_an_unknown_vendors_model_falls_through_the_old_tiers(vendoring: Install) -> None:
    """Verify a vendor the catalog does not carry changes nothing."""
    meta = priced()
    vendoring({"meta/llama-3": meta})
    info = effective_info(
        "llama-3", vendor="ghost", profile_context_window=None, profile_max_output_tokens=None
    )
    assert info is meta


def test_an_exact_id_wins_over_a_prefix_match(vendoring: Install) -> None:
    """Verify the exact full id is taken even when a prefix tier also reaches."""
    zed = priced(30.0, 60.0)
    vendoring({"aaa/turbo-3": priced(), "zed/turbo-3": zed})
    info = effective_info(
        "zed/turbo-3", profile_context_window=None, profile_max_output_tokens=None
    )
    assert info is zed  # not the first vendor in sort order, aaa/turbo-3


def test_a_prefix_match_wins_over_a_normalized_match(vendoring: Install) -> None:
    """Verify the vendor-swapped tier is taken before separator folding."""
    normalized = priced(120.0, 240.0)
    zed = priced(30.0, 60.0)
    vendoring({"aaa/TURBO.3": normalized, "zed/turbo-3": zed})
    info = effective_info("turbo-3", profile_context_window=None, profile_max_output_tokens=None)
    assert info is zed  # the normalized tier would have reached aaa/TURBO.3


def test_a_bare_model_id_matches_deterministically(vendoring: Install) -> None:
    """Verify a bare id takes the first full id in sort order under any vendor."""
    first = priced()
    vendoring({"aaa/turbo-3": first, "zzz/turbo-3": priced(30.0, 60.0)})
    info = effective_info("turbo-3", profile_context_window=None, profile_max_output_tokens=None)
    assert info is first


def test_a_vendor_prefix_is_traded_for_the_catalogs(vendoring: Install) -> None:
    """Verify a query's vendor segment is swapped, not matched: any full id's."""
    meta = priced()
    vendoring({"meta/llama-3": meta})
    info = effective_info(
        "groq/llama-3", profile_context_window=None, profile_max_output_tokens=None
    )
    assert info is meta


def test_a_normalized_match_folds_case_and_separators(vendoring: Install) -> None:
    """Verify `-` `.` `:` `_` and case fold away when nothing else matched."""
    meta = priced()
    eight_b = priced(0.5, 1.5)
    vendoring({"meta/llama-3": meta, "meta/llama-3-8b": eight_b})
    for model_id, expected in (("LLAMA.3", meta), ("llama3:8b", eight_b)):
        info = effective_info(model_id, profile_context_window=None, profile_max_output_tokens=None)
        assert info is expected


def test_an_id_no_tier_reaches_has_no_info(vendoring: Install) -> None:
    """Verify an unknown model is None even when the profile pinned windows."""
    vendoring({"meta/llama-3": priced()})
    info = effective_info(
        "totally-unknown", profile_context_window=8_192, profile_max_output_tokens=512
    )
    assert info is None


def test_profile_columns_override_the_catalogs_tunables(vendoring: Install) -> None:
    """Verify the profile's window columns win; prices stay the catalog's."""
    vendoring({"acme/turbo-3": priced()})
    both = effective_info(
        "acme/turbo-3", profile_context_window=8_192, profile_max_output_tokens=512
    )
    assert both is not None
    assert (both.context_window, both.max_output_tokens) == (8_192, 512)
    assert (both.input_price_per_mtok, both.output_price_per_mtok) == (3.0, 15.0)
    one = effective_info(
        "acme/turbo-3", profile_context_window=8_192, profile_max_output_tokens=None
    )
    assert one is not None
    assert (one.context_window, one.max_output_tokens) == (8_192, 4_096)


# The vendored snapshot itself.


def test_the_snapshot_parses_into_infos_keyed_by_full_ids() -> None:
    """Verify the vendored file loads, every id carrying its vendor segment."""
    entries = load_catalog()
    assert entries
    assert all(isinstance(info, ModelInfo) for info in entries.values())
    assert all("/" in model_id for model_id in entries)


def test_the_snapshot_carries_a_date_and_at_least_one_price() -> None:
    """Verify the snapshot names its date and holds a priced model to cost."""
    raw = loads(catalog.SNAPSHOT.read_text())
    assert isinstance(raw["snapshot_date"], str)
    assert any(
        info.input_price_per_mtok is not None and info.output_price_per_mtok is not None
        for info in load_catalog().values()
    )


def test_snapshot_date_names_the_vendored_files_date() -> None:
    """Verify the reader answers with the file's own ``snapshot_date``."""
    raw = loads(catalog.SNAPSHOT.read_text())
    assert snapshot_date() == raw["snapshot_date"]


def test_snapshot_date_answers_the_synthetic_snapshots_date(
    re_vendoring: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a dated snapshot's date travels with the cache's own parse.

    The date is captured when the catalog is parsed, not on a second read:
    once ``load_catalog`` has answered, the file could vanish and the cached
    date would still be the truth the settings page shows.
    """
    re_vendoring(synthetic_snapshot(date="2030-01-31"))
    entries = load_catalog()  # the parse: the date is captured here
    assert load_catalog() is entries
    # Not re-readable any more: a second file read would crash, the cached
    # parse must not need one.
    monkeypatch.setattr(catalog, "SNAPSHOT", Path("/nonexistent/models.json"))
    assert snapshot_date() == "2030-01-31"


def test_snapshot_date_answers_none_when_the_snapshot_names_no_date(
    re_vendoring: Callable[[str], None],
) -> None:
    """Verify a dateless snapshot stays silent: ``None``, never a failure.

    The settings page names the date beside the model picker; a snapshot
    without one must show the honest "unknown" there, and the read endpoint
    must carry ``null``, not an error.
    """
    re_vendoring(synthetic_snapshot(date=None))
    assert snapshot_date() is None


def test_a_whole_catalog_pass_reads_the_snapshot_exactly_once(
    re_vendoring: Callable[[str], None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify load, date and list together re-open the file never.

    The date rides the cached parse, so a pass that loads the catalog, asks
    for its date and lists a vendor's models must cost one ``read_text`` —
    not two. Counting the reads pins the requirement itself: a second,
    eager parse moved *inside* ``load_catalog`` would still pass a pin on
    ``snapshot_date``'s own caching while costing every pass the file twice.
    """
    re_vendoring(synthetic_snapshot(date="2030-01-31"))
    reads = 0
    real_read_text = Path.read_text

    def counting_read_text(
        path: Path, encoding: str | None = None, errors: str | None = None
    ) -> str:
        nonlocal reads
        reads += 1
        return real_read_text(path, encoding, errors)

    monkeypatch.setattr(Path, "read_text", counting_read_text)
    assert load_catalog()
    assert snapshot_date() == "2030-01-31"
    assert vendor_models("acme") == ("turbo-3",)
    assert reads == 1


def test_vendor_models_lists_the_vendors_bare_ids_sorted(vendoring: Install) -> None:
    """Verify bare ids in sort order; an unknown vendor names none.

    The bare id is everything after the first slash, so a vendor whose own
    ids carry path segments (``zed/z-ai/glm-5.3``) lists them whole — that is
    the string the provider's users type as the model.
    """
    vendoring({"zed/turbo-3": priced(), "zed/z-ai/glm": priced(), "aaa/turbo-3": priced()})
    assert vendor_models("zed") == ("turbo-3", "z-ai/glm")
    assert vendor_models("nobody") == ()


def test_the_snapshot_is_parsed_once_per_process() -> None:
    """Verify the catalog is cached: the second read returns the first's own object.

    The resolver and the audit look the catalog up per call, and the snapshot
    is 2.5 MB of static JSON — re-parsing it per call would price every row
    with a file read.
    """
    assert load_catalog() is load_catalog()


# Damage, mutability, and lookup cost: the hardening a hand-refreshed 2.5 MB
# file needs before every caller can trust it.


DAMAGED_SNAPSHOTS = (
    "not json at all",
    '{"snapshot_date": "2026-10-27"}',  # no models object
    '{"models": {"acme/broken": {"context_window": 4096}}}',  # fields missing
)


@pytest.mark.parametrize("contents", DAMAGED_SNAPSHOTS)
def test_a_damaged_snapshot_raises_catalogerror_naming_the_file(
    contents: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify a bad manual refresh fails at load with a readable, named error."""
    damaged = tmp_path / "models.json"
    damaged.write_text(contents)
    monkeypatch.setattr(catalog, "SNAPSHOT", damaged)
    monkeypatch.setattr(catalog, "_catalog", None)  # the cache must re-read

    with pytest.raises(CatalogError, match=r"models\.json"):
        load_catalog()


def test_the_catalog_view_refuses_mutation() -> None:
    """Verify an assignment into the returned mapping raises TypeError.

    ``load_catalog`` returns one shared, cached structure; a caller that
    mutated it would leak the change into every later lookup. The view makes
    that a ``TypeError`` instead of trusting a docstring.
    """
    entries = load_catalog()
    writable = cast("dict[str, ModelInfo]", entries)  # the lie the test needs
    with pytest.raises(TypeError):
        writable["acme/injected"] = priced()


def test_two_unknown_id_lookups_run_without_a_sort(
    vendoring: Install, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify the normalized and prefix indexes are prebuilt at load.

    An unknown id walks both fallback tiers; if either still sorted the
    catalog per lookup, the patched ``sorted`` would fail the lookup instead
    of quietly costing four sorts per audited call.
    """
    vendoring({"aaa/turbo-3": priced(), "meta/llama-3": priced()})
    effective_info("turbo-3", profile_context_window=None, profile_max_output_tokens=None)

    def no_sorting(iterable: object) -> object:
        """Refuse to sort: a per-lookup sort is exactly what must not happen."""
        raise AssertionError("sorted() ran during a lookup — the indexes are not prebuilt")

    # ``sorted`` is a builtin, not a module attribute: setting it (raising
    # off) shadows it for everything defined in ``catalog``, so a lookup
    # that still sorts fails here instead of quietly costing the sort.
    monkeypatch.setattr(catalog, "sorted", no_sorting, raising=False)
    assert (
        effective_info("unknown-one", profile_context_window=None, profile_max_output_tokens=None)
        is None
    )
    assert (
        effective_info("unknown/two", profile_context_window=None, profile_max_output_tokens=None)
        is None
    )
