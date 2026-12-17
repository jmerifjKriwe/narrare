"""The sandboxed render: one environment per call, every failure named.

``render_source`` renders one Jinja source against variables and returns the
text — nothing else touches a template. The environment is
``SandboxedEnvironment`` with ``StrictUndefined``, no autoescape and the
trailing newline kept (a saved template renders byte-identical), built fresh
per call: a render carries no state a later render can see. Its loader
resolves ``{% include 'key' %}`` through the caller's ``include`` callback —
``render_source`` only turns a name into source. :func:`render` is the chain
walker on top: it picks the source through the effective chain (novel row
→ series row in a series context → user-global row → bundled) and feeds
``render_source`` the callback that
resolves every include through the same chain in the same scope.

Every refusal names itself with a ``PromptRenderError`` reason: a broken
``{% %}`` is ``syntax``, an unknown ``{{ var }}`` is ``undefined-variable``,
a sandbox violation is ``forbidden``, any other template-time exception is
``runtime``, and an include key the callback cannot resolve (its
``KeyError``) is ``include-missing``. A refusal that can name its cause
carries the fact as data beside the sentence: ``line`` is the engine's own
line of a syntax error, ``name`` the variable a template read undefined or
the include a chain could not resolve. A refusal whose cause names nothing
carries no fact. The include stack refuses
``include-cycle`` (a key already being rendered above) and ``include-depth``
(deeper than the limit) — both before the deeper body renders, each with the
include's name. The stack
lives where template text cannot reach it: the environment hands Jinja every
loaded include wrapped so the bracket enters where the deeper body actually
renders and pops in a ``finally`` after it — the eager without-context load
and the ``root_render_func`` render, with ``{% extends %}`` drawing its
parent through the same bracket — and the source carries no guard calls and
no guard callable is a template global, so a template naming one
finds only StrictUndefined. What the ``include`` callback itself raises
passes through untouched — the callback owns its chain's errors;
infrastructure failing under the chain is an outage, not a refusal — except
the ``KeyError`` of a key it cannot resolve, which becomes
``include-missing``. ``budget`` is later callers' refusal, not this
module's.
"""

import asyncio
from collections.abc import (  # noqa: TC003  signatures evaluate
    Callable,
    Iterable,
    Iterator,
    Mapping,
    MutableMapping,
)
from contextlib import suppress
from typing import Any, NoReturn, cast
from uuid import UUID  # noqa: TC003  signatures evaluate

from jinja2 import (
    Environment,
    StrictUndefined,
    Template,
    TemplateSyntaxError,
    UndefinedError,
    nodes,
)
from jinja2.environment import TemplateModule  # noqa: TC002  signatures evaluate
from jinja2.exceptions import SecurityError
from jinja2.loaders import BaseLoader
from jinja2.runtime import Context  # noqa: TC002  signatures evaluate
from jinja2.sandbox import SandboxedEnvironment
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: TC002

from app.kernel.prompts.models import PromptTemplateRepository
from app.kernel.prompts.registry import PromptRenderError, get_registry

MAX_INCLUDE_DEPTH = 5
"""The include depth limit: an include that would render one level deeper is refused."""


class _NamedUndefinedError(UndefinedError):
    """An ``undefined-variable`` refusal that carries the name the template read."""

    def __init__(self, name: str | None, message: str) -> None:
        super().__init__(message)
        self.name = name


class _NamedUndefined(StrictUndefined):
    """``StrictUndefined`` whose failure carries the undefined name as data.

    Jinja's exception type is chosen per undefined object (the base failure
    calls ``self._undefined_exception``), so this class points that slot at
    its own failure: every operation that refuses — printing, a boolean test,
    arithmetic — raises an exception holding the name the template read
    beside Jinja's sentence. The name is data, not a parse of the sentence.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # The sandbox hands an unsafe attribute its own ``SecurityError``;
        # that refusal keeps its reason. Only Jinja's default exception is
        # replaced, so every ordinary undefined failure carries the name.
        if self._undefined_exception is UndefinedError:  # pyright: ignore[reportPrivateUsage]
            self._undefined_exception = self._named_failure  # pyright: ignore[reportAttributeAccessIssue]

    def _named_failure(self, message: str) -> NoReturn:
        name = self._undefined_name  # pyright: ignore[reportPrivateUsage]  Jinja's own name
        raise _NamedUndefinedError(name if isinstance(name, str) else None, message)


class _IncludeGuard:
    """The render-time include stack: cycle and depth, refused before deeper rendering.

    One guard per render. A deeper body only runs in two places — the eager
    without-context load (``_get_default_module``) and the with-context
    render through ``root_render_func`` — and each of those is bracketed:
    the guard enters before the body runs and pops in a ``finally`` after
    it, so the stack holds exactly the keys whose bodies are rendering
    above the current point — a key on the stack is a cycle, a stack
    already at the limit is a chain too deep.
    """

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._stack: list[str] = []

    def enter(self, key: str) -> None:
        if key in self._stack:
            raise PromptRenderError(
                "include-cycle",
                f"the prompt '{key}' is already being rendered above it",
                name=key,
            )
        if len(self._stack) + 1 > self._limit:
            raise PromptRenderError(
                "include-depth",
                f"the prompt '{key}' would render {len(self._stack) + 1} includes "
                f"deep, above the limit of {self._limit}",
                name=key,
            )
        self._stack.append(key)

    def exit(self) -> None:
        self._stack.pop()


class _CallbackError(Exception):
    """Marks a non-``KeyError`` include-callback failure for untranslated re-raise.

    The callback owns its chain's errors: infrastructure failing under the
    chain is not a prompt refusal, and framing it as one would hide the
    outage behind a 422. The loader wraps the failure only to carry it out
    of Jinja untouched — :func:`render_source` re-raises the original. A
    ``KeyError`` never rides this: it is the ruled ``include-missing``.
    """

    def __init__(self, original: BaseException) -> None:
        super().__init__(str(original))
        self.original = original


class _IncludeLoader(BaseLoader):
    """A loader whose source is the caller's ``include`` callback.

    A ``KeyError`` from the callback means the chain has no source for the
    key — the one callback error translated, to ``include-missing``. Any
    other callback failure rides :class:`_CallbackError` out untranslated:
    the callback owns its chain's errors, this module only carries them.
    """

    def __init__(self, include: Callable[[str], str]) -> None:
        self._include = include

    def get_source(
        self, environment: Environment, template: str
    ) -> tuple[str, str | None, Callable[[], bool] | None]:
        try:
            source = self._include(template)
        except KeyError as error:
            raise PromptRenderError(
                "include-missing",
                f"the include chain has no source for '{template}' ({error})",
                name=template,
            ) from error
        except Exception as error:
            raise _CallbackError(error) from error
        return source, f"<prompt:{template}>", None


class _GuardedTemplate:
    """A loaded include whose render is bracketed by the guard stack.

    The bracket sits on the load and the render — the two places a deeper
    body actually runs — not on the replay of an already-rendered one: the
    without-context include renders its body eagerly inside
    ``_get_default_module`` (the module's event stream is a materialized
    list), so the guard enters before that call and pops in a ``finally``
    after it; the with-context include renders through
    ``root_render_func``/``new_context``, bracketed the same way, and
    ``{% extends %}`` renders its parent through that bracketed function
    while the extends node reads ``blocks`` off this wrapper. A refusal or a
    mid-render exception cannot leave the stack unbalanced. The wrapper
    satisfies the include and extends nodes' members and nothing more;
    :func:`render_source` hands it to Jinja behind a ``cast``, and no name
    on it is reachable from template text.
    """

    def __init__(self, key: str, guard: _IncludeGuard, inner: Template) -> None:
        self._key = key
        self._guard = guard
        self._inner = inner

    def new_context(
        self,
        vars: dict[str, Any] | None = None,  # pylint: disable=redefined-builtin
        shared: bool = False,
        locals: Mapping[str, Any] | None = None,  # pylint: disable=redefined-builtin
    ) -> Context:
        return self._inner.new_context(vars, shared, locals)

    def make_module(
        self,
        vars: dict[str, Any] | None = None,  # pylint: disable=redefined-builtin
        shared: bool = False,
        locals: Mapping[str, Any] | None = None,  # pylint: disable=redefined-builtin
    ) -> TemplateModule:
        # Delegate so {% import … with context %} does not surface the
        # internal wrapper class name in a runtime refusal. Import is not a
        # promoted path today; see #389.
        return self._inner.make_module(vars, shared, locals)

    async def make_module_async(
        self,
        vars: dict[str, Any] | None = None,  # pylint: disable=redefined-builtin
        shared: bool = False,
        locals: Mapping[str, Any] | None = None,  # pylint: disable=redefined-builtin
    ) -> TemplateModule:
        return await self._inner.make_module_async(vars, shared, locals)

    def root_render_func(self, *args: Any, **kwargs: Any) -> Iterator[str]:
        self._guard.enter(self._key)
        try:
            yield from self._inner.root_render_func(*args, **kwargs)
        finally:
            self._guard.exit()

    def _get_default_module(self, ctx: Context | None = None) -> TemplateModule:
        self._guard.enter(self._key)
        try:
            return self._inner._get_default_module(ctx)  # pyright: ignore[reportPrivateUsage]  the without-context include path
        finally:
            self._guard.exit()

    @property
    def blocks(self) -> dict[str, Callable[..., Iterator[str]]]:
        """The parent's block table, for the extends node's block chaining."""
        return self._inner.blocks


def _guarded(template: Template, guard: _IncludeGuard) -> Template:
    """The include-time face of a loaded template, or the template untouched.

    A template that was not loaded by name — a ``Template`` object passed
    through the variables, outside the prompt contract — has no key to guard
    under and passes through raw. The cast is the wrapper's contract: it
    answers the include and extends nodes' members and nothing more.
    """
    if template.name is None:
        return template
    return cast("Template", _GuardedTemplate(template.name, guard, template))


class _RenderEnvironment(SandboxedEnvironment):
    """The one per-render environment: sandboxed, strict, includes guarded.

    The pinned options live here and only here. ``get_template`` and
    ``select_template`` wrap what they load, so every include — with and
    without context — renders under the guard; the root source comes from
    ``from_string`` and is never wrapped (depth zero, no key).
    """

    def __init__(self, include: Callable[[str], str], guard: _IncludeGuard) -> None:
        super().__init__(
            undefined=_NamedUndefined,
            autoescape=False,
            keep_trailing_newline=True,
            loader=_IncludeLoader(include),
        )
        self._guard = guard

    def get_template(
        self,
        name: str | Template,
        parent: str | None = None,
        globals: MutableMapping[str, Any] | None = None,  # pylint: disable=redefined-builtin
    ) -> Template:
        return _guarded(super().get_template(name, parent, globals), self._guard)

    def select_template(
        self,
        names: Iterable[str | Template],
        parent: str | None = None,
        globals: MutableMapping[str, Any] | None = None,  # pylint: disable=redefined-builtin,
    ) -> Template:
        return _guarded(super().select_template(names, parent, globals), self._guard)


def render_source(
    source: str, variables: Mapping[str, object], *, include: Callable[[str], str]
) -> str:
    """Render one template source; every refusal comes back as a named error.

    The environment is built per call and includes resolve through
    ``include(key) -> source``. ``syntax``, ``undefined-variable``,
    ``forbidden`` and ``runtime`` map the template's own failures;
    ``include-missing`` the callback's missing key; the guard's
    ``include-cycle`` and ``include-depth`` pass through with their own
    reasons. Anything else the ``include`` callback raises is not
    translated: the callback owns the chain it resolves.
    """
    guard = _IncludeGuard(MAX_INCLUDE_DEPTH)
    environment = _RenderEnvironment(include, guard)
    try:
        return environment.from_string(source).render(dict(variables))
    except PromptRenderError:
        raise
    except _CallbackError as failure:
        raise failure.original from None
    except TemplateSyntaxError as error:
        raise PromptRenderError("syntax", str(error), line=error.lineno) from None
    except _NamedUndefinedError as error:
        raise PromptRenderError("undefined-variable", str(error), name=error.name) from None
    except UndefinedError as error:
        raise PromptRenderError("undefined-variable", str(error)) from None
    except SecurityError as error:
        raise PromptRenderError("forbidden", str(error)) from None
    except Exception as error:
        raise PromptRenderError("runtime", str(error)) from error


def parse_source(source: str) -> nodes.Template:
    """Parse one prompt source into its AST — the kernel's one read-side parse.

    The referenced-names walk and the fingerprint's closure both need the
    tree, never the output. Parsing renders nothing and applies no escaping
    (Jinja's ``parse`` is not an output path — the AST is byte-identical
    whichever ``autoescape`` the unused environment carries), so the stated
    safe default costs nothing and leaves a scanner nothing to flag. The
    render's own environment is :class:`_RenderEnvironment`, the documented
    product decision for rendering, untouched here.
    """
    return Environment(autoescape=True).parse(source)


def referenced_names(source: str) -> frozenset[str]:
    """The names a template source reads — the preview's variable provenance.

    The AST's load contexts decide: an assignment target or a loop variable
    is a store, not a read, so ``{% set x = 1 %}`` never marks ``x`` used. A
    source that cannot parse returns nothing — the render refuses such a
    source first, so this answers only after a successful render.
    """
    try:
        # Parse only, nothing renders: the walk reads the AST, no template
        # output ever reaches a page from here.
        tree = parse_source(source)
    except TemplateSyntaxError:
        return frozenset()
    return frozenset(node.name for node in tree.find_all(nodes.Name) if node.ctx == "load")


async def render(
    session: AsyncSession,
    user_id: UUID,
    key: str,
    variables: Mapping[str, object],
    *,
    novel_id: UUID | None = None,
    series_id: UUID | None = None,
    source: str | None = None,
    sources: Mapping[str, str] | None = None,
) -> str:
    """Render the prompt ``key`` through the effective chain and return the text.

    The source is the user's override in force for the scope — the novel's
    row, else the series row when a series context rides, else the global
    one (:meth:`PromptTemplateRepository.effective`) — and the registry's
    bundled template when none exists. An unknown key
    is a ``KeyError`` before any read: the key set is closed, users override
    keys they never invent them, and the caller frames that as its 404.
    Render failures re-raise ``PromptRenderError`` with their named reason.

    An explicit ``source`` renders instead of the chain's pick (W8's live
    test): the editor draft under test goes to the provider exactly as it
    stands, while the include chain keeps walking the effective chain in the
    same scope — another key's override still resolves. A draft that includes
    its own key never reaches this seam: the save gate resolves a key's own
    include to the content under test, refusing the cycle there.

    ``sources`` freezes the include chain to one snapshot
    (:func:`app.kernel.prompts.prompt_sources`) for the names it holds: the
    constant closure the fingerprint records. A name outside the map — an
    include whose target the template computes, conditionally or by
    concatenation, which no static closure can know — resolves through the
    live chain exactly as without ``sources``, so overrides the save gate
    accepts keep rendering; a truly unknown key still earns the loader's
    ``include-missing``. The entry template stays the caller's ``source=``
    choice; without ``sources`` the chain walks the effective chain as
    always, byte for byte today's behavior.

    Includes resolve through the same chain in the same scope (same session,
    user, ``novel_id`` and ``series_id``): the repository owns the
    preference, and each resolved key costs one ``effective()`` lookup —
    the novel tier first when scoped, the series tier behind it in a
    series context, the global tier last; a key included twice costs nothing the
    second time, the environment caching what it loaded. Jinja's loader is
    synchronous while the chain's reads are async, so the render runs off the
    event loop and each include walks back onto it — the loop stays free to
    serve the read, the session never leaves its loop, and a render of a
    template without includes never enters the bridge. A cancelled request
    cannot strand that bridge: the render is shielded and waited out before
    the cancellation is raised, so it — its include reads included — always
    finishes while the session is still the request's, and a cancellation
    re-delivered while the wait lasts is swallowed until the wait is over.
    A key the chain cannot resolve reaches the loader as its
    ``KeyError`` and is refused ``include-missing``; every other failure of
    the lookup — the database being down — passes through untranslated, an
    outage and not a refusal.

    Read-only: no write here, the caller owns the transaction as always.
    """
    registry = get_registry()
    spec = registry.spec(key)  # an unknown key is the caller's 404, not a refusal
    repository = PromptTemplateRepository(session, user_id)
    if source is None:
        override = await repository.effective(key, novel_id, series_id=series_id)
        source = override.content if override is not None else spec.template

    loop = asyncio.get_running_loop()

    def include(name: str) -> str:
        """The include chain: the snapshot's constant closure when frozen,
        the live walk for everything else."""
        if sources is not None and name in sources:
            return sources[name]
        included_spec = registry.spec(name)  # unknown -> KeyError -> include-missing
        row = asyncio.run_coroutine_threadsafe(
            repository.effective(name, novel_id, series_id=series_id), loop
        ).result()
        return row.content if row is not None else included_spec.template

    inner = asyncio.ensure_future(
        asyncio.to_thread(render_source, source, variables, include=include)
    )
    try:
        return await asyncio.shield(inner)
    except asyncio.CancelledError:
        # The request is going away, but the session is still ours until this
        # coroutine returns: wait the render out so its include reads land on
        # the live session. Cancellation may be re-delivered while we wait
        # (a cancelling scope keeps re-cancelling until its task exits); each
        # delivery is swallowed — the shield keeps the render itself
        # uncancelled — and the caller's cancellation is raised afterwards.
        while not inner.done():
            try:
                await asyncio.shield(inner)
            except asyncio.CancelledError:
                # A cancelling scope may re-deliver cancellation while we wait;
                # the render — its include reads included — still has to finish
                # before the caller's cancellation may unwind this coroutine.
                # Yield so a repeated delivery cannot busy-spin, swallowing one
                # that lands on the yield itself; once the render is done, the
                # re-delivered cancellation is raised from here.
                with suppress(asyncio.CancelledError):
                    await asyncio.sleep(0)
                if inner.done():
                    raise
                continue
            except Exception:
                break  # the render failed on its own; the cancellation wins
        raise
