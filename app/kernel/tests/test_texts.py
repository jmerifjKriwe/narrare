import pytest

from app.kernel.testing import texts


def test_a_key_resolves_to_the_shipped_message() -> None:
    assert texts.t("prompts.live.test") == "Prompt testen"
    assert texts.t("prompts.live.done") == "Antwort erhalten"


def test_an_unknown_key_raises_and_names_itself() -> None:
    with pytest.raises(KeyError, match=r"no catalog message for 'not.a.key'"):
        texts.t("not.a.key")


def test_a_message_with_parameters_is_refused() -> None:
    with pytest.raises(ValueError, match=r"shell.rail.switcher.named"):
        texts.t("shell.rail.switcher.named")


def test_a_quoted_brace_is_text_not_a_parameter() -> None:
    assert texts.t("prompts.reasons.syntax.body") == (
        "Nicht geschlossene Tags wie '{% if %}' ohne '{% endif %}'."
    )
