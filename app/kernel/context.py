"""The one context allocator: a resolved profile's token limits become budgets.

`allocate` turns the resolved profile's `context_window` and `max_output_tokens`
into the four named character budgets a continuation fills — immediate text,
referenced entities, recent chapters, style hints, split 60/25/10/5 (D1: the
fractions live in this module and only here, overridable in code, never a
profile field). The budgets are derived in characters and are an estimate, not
a token guarantee: real token counts vary by tokenizer, model and content, so
the arithmetic keeps the margin implicit in 3.5 rather than claiming exact
token accounting (a provider-specific tokenizer is the trigger to revisit).

One integer rule: every slice takes its floor, the remainder goes to the
immediate-text slice, and a slice whose floor is zero stays zero — it is
omitted at assembly time, never given free space. The window arithmetic
refuses a zero-room pair: after the profile/catalog merge,
`max_output_tokens >= context_window` raises `BudgetImpossibleError` naming
the effective pair and the model — no clamp and no zero-input budget, because
a continuation with no input room is not a usable call.
"""

import math
from dataclasses import dataclass

CHARS_PER_TOKEN: float = 3.5
DEFAULT_CONTEXT_WINDOW = 8192
DEFAULT_MAX_OUTPUT_TOKENS = 1024

# The one split, in slice order; the remainder lands on the first entry.
_SLICE_FRACTIONS: tuple[tuple[str, float], ...] = (
    ("immediate_text", 0.60),
    ("referenced_entities", 0.25),
    ("recent_chapters", 0.10),
    ("style_hints", 0.05),
)


@dataclass(frozen=True)
class ContextBudgets:
    """The four named character budgets a continuation may fill."""

    immediate_text: int
    referenced_entities: int
    recent_chapters: int
    style_hints: int


class BudgetImpossibleError(ValueError):
    """The output reserve fills or exceeds the window: no usable continuation call."""


@dataclass(frozen=True)
class TextBudget:
    """One profile's input room in tokens and rendered characters.

    `input_chars` is the estimated character room the whole prompt shares;
    `text_chars` is what remains for user text after the finished prompt
    overhead (template, purpose line, instructions, markers, grounding).
    """

    context_window: int
    output_tokens: int
    input_tokens: int
    input_chars: int
    overhead_chars: int
    text_chars: int


def _window_room(
    *,
    context_window: int | None,
    max_output_tokens: int | None,
    model: str | None,
) -> tuple[int, int, int]:
    """Resolve the effective pair and its input room; refuse a zero-room pair.

    Shared by `allocate`, `input_char_budget` and `text_budget` so the
    defaults, the refusal message and the floor arithmetic live once. Each
    unset limit falls back independently (D7); `max_output_tokens >=
    context_window` refuses (D8, never clamped).
    """
    effective_window = DEFAULT_CONTEXT_WINDOW if context_window is None else context_window
    effective_output = DEFAULT_MAX_OUTPUT_TOKENS if max_output_tokens is None else max_output_tokens
    if effective_output >= effective_window:
        message = (
            f"no input room: max_output_tokens {effective_output} fills or exceeds"
            f" context_window {effective_window}"
        )
        if model is not None:
            message += f" for model {model}"
        raise BudgetImpossibleError(message + "; a continuation needs a positive input budget")
    room = math.floor((effective_window - effective_output) * CHARS_PER_TOKEN)
    return effective_window, effective_output, room


def allocate(
    *,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    model: str | None = None,
) -> ContextBudgets:
    """Size the four continuation slices; pure, so the same inputs give the same budgets.

    Each unset limit falls back to its default independently (D7). After the
    defaults, `max_output_tokens >= context_window` refuses (D8, never clamped).
    """
    _effective_window, _effective_output, room = _window_room(
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        model=model,
    )
    floors = {name: math.floor(room * fraction) for name, fraction in _SLICE_FRACTIONS}
    return ContextBudgets(
        immediate_text=floors["immediate_text"] + (room - sum(floors.values())),
        referenced_entities=floors["referenced_entities"],
        recent_chapters=floors["recent_chapters"],
        style_hints=floors["style_hints"],
    )


def input_char_budget(
    *,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    model: str | None = None,
) -> int:
    """The whole input room in estimated characters; pure, never a token claim."""
    _effective_window, _effective_output, room = _window_room(
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        model=model,
    )
    return room


def text_budget(
    *,
    context_window: int | None = None,
    max_output_tokens: int | None = None,
    overhead_chars: int,
    model: str | None = None,
) -> TextBudget:
    """Separate the token room from the character room left after overhead.

    `overhead_chars` is the finished prompt without user text, measured in
    rendered characters. Overhead that fills or exceeds the input room refuses
    with `BudgetImpossibleError`: there is no room for user text, so the call
    is refused instead of sending an empty or truncated prompt.
    """
    effective_window, effective_output, input_chars = _window_room(
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        model=model,
    )
    text_chars = input_chars - overhead_chars
    if text_chars <= 0:
        message = (
            f"no room for user text: overhead {overhead_chars} characters fills or exceeds"
            f" the {input_chars}-character input budget for max_output_tokens {effective_output}"
            f" and context_window {effective_window}"
        )
        if model is not None:
            message += f" for model {model}"
        raise BudgetImpossibleError(message)
    return TextBudget(
        context_window=effective_window,
        output_tokens=effective_output,
        input_tokens=effective_window - effective_output,
        input_chars=input_chars,
        overhead_chars=overhead_chars,
        text_chars=text_chars,
    )
