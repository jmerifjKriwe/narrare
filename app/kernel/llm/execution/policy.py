"""The one retry policy every layer that retries reads (v3 §C).

Four bounds, each read by the layer that owns it: one SDK dispatch per call
(``sdk_dispatches_per_call``), no destination switch at run time
(``destination_switches``), one corrective retry for a structured answer
(``output_retries``), and two job attempts (``job_attempts``) — the first run
and the one re-run a failure earns. The module imports nothing from the rest
of the kernel, so the provider contract names :class:`AttemptObserver` without
the execution package ever importing back.

:class:`AttemptObserver` is the seam a provider reports one attempt's wire
events through. The fake and the two legacy adapters take it and ignore it
until the replacement wave's adapters report; a provider's
``reports_wire_events`` says whether it does. :class:`AbortReason` names why an
attempt ended early: ``time_budget`` is the attempt's own deadline, never a
refusal that would ask for an authorisation.
"""

from dataclasses import dataclass
from typing import Literal, Protocol

AbortReason = Literal["cancelled", "transport", "provider", "time_budget"]
"""Why an attempt ended early. ``time_budget`` is the attempt deadline
(``StreamTimeBudgetError``); an order never asks for authorisation because a
transport timed out. A transport dispatch-cap violation stays an execution
failure."""


class AttemptObserver(Protocol):
    """What a provider reports about one attempt, as the wire shows it."""

    def dispatched(self) -> None:
        """The request left for the endpoint."""
        ...

    def response_received(self, status_code: int) -> None:
        """The endpoint answered with ``status_code``."""
        ...

    def completed(self, end: Literal["marker", "eof"]) -> None:
        """The stream ended on the wire's completion marker or at EOF."""
        ...

    def aborted(self, reason: AbortReason) -> None:
        """The attempt ended early, for ``reason``."""
        ...


@dataclass(frozen=True)
class RetryPolicy:
    """The bounds of every retry; ``RETRY_POLICY`` is the one instance in force."""

    sdk_dispatches_per_call: int = 1
    output_retries: int = 1
    destination_switches: int = 0
    job_attempts: int = 2


RETRY_POLICY = RetryPolicy()
