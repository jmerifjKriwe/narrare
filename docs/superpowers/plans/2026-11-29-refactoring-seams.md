# Refactoring Seams Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut the three behavior-preserving seams that `main` (`429802b54`) still owes before the free-chat cut — one frame tail in the kernel, one stream reader in the shell, one canon-roster hook in knowledge — and nothing else.

**Architecture:** Every task is a move. Code that three routers, two consumers or two pages each spell today goes to the one home beside the primitives it belongs to: `answer_events` in `app/kernel/llm/streaming.py`, `readAnswer` in `web/lib/api/sse.ts`, `useCanonRoster` in `app/capabilities/knowledge/web/`. Routes, endpoints, frames, audit rows, log messages, terminal codes, query keys, catalog keys and the DOM do not change. The existing tests are the behavior proof; new tests pin only what no test pins today.

**Tech Stack:** Python 3.14, FastAPI and Starlette `StreamingResponse`, pytest; TypeScript, React, TanStack Query, Vitest; Playwright E2E through the real stack; `just` recipes.

**Spec:** `2026-11-29-streaming-seams-design.md` beside this plan — later `docs/superpowers/specs/2026-11-29-streaming-seams-design.md` — plus the normative `AGENTS.md`, `docs/_shared/CONSTRAINTS.md`, `ROADMAP.md:83-85` and `docs/superpowers/specs/2026-11-20-assistant-sessions-design.md:462-464`. Line numbers in this plan refer to `main` at `429802b54`.

## 1. Basis

**Spec.** The design is its own note, `2026-11-29-streaming-seams-design.md`, beside this plan; it moves to `docs/superpowers/specs/` when this plan moves to `docs/superpowers/plans/`. Read both.

**Routing — owner decisions of 2026-11-29.**
- **Tasks 1 and 2 run as Lane A without a new E2E leg**, the form of the complexity-seam refactor of 2026-11-09 (`docs/superpowers/specs/2026-11-09-complexity-seam-refactor-design.md:3-5`): one implementer and one reviewer per task, one whole-branch review, one full gate. The existing legs of chat, writing and prompts are the proof — the refactor adds no reachability for a new leg to prove.
- **Task 3 runs as Lane B**: one capability folder, no surface (`AGENTS.md:110-124`), the Lane B loop (`AGENTS.md:130-143`).
- **Scope: all three tasks**, Step 11 of Task 1 included.

**Size, estimated in changed lines:** Task 1 about 8 files and 230 lines, Task 2 about 4 files and 170 lines, Task 3 about 5 files and 170 lines.

## Global Constraints

- **Pure move unless a task says otherwise. If a move reveals a behavior bug, stop and report; do not fix it inside this task.** The one named exception is decision D1 in Task 1.
- Frames stay byte for byte: `DONE_FRAME`, `error_frame`, `failure_frame` (`app/kernel/llm/streaming.py:26-57`) and the delta f-string `f"data: {json.dumps({'delta': event.text})}\n\n"` are not edited.
- Audit rows, their commit points and the log messages `chat stream failed`, `continuation stream failed`, `live test stream failed` stay. The different audit lifetimes — `audited_stream` commits its own row (`app/kernel/llm/audit.py:171-198`), `record_call` never commits — are not unified.
- On the web the terminal codes stay: `interrupted`, `network`, `unknown`, `http-<status>`. Query keys and the cached data's identity stay: the lists keep their `useMemo` identity per read.
- One capability is one folder; a capability never imports another. Shared code goes to `app/kernel/` or `web/lib/` (`CONSTRAINTS.md:9-10`, `:50-52`).
- No new catalog key, no copy change, no route, schema, migration or generated-file change. `just generate` must leave the tree clean.
- Commits: hidden types only — `refactor(<scope>)`, `test(<scope>)` — with no `User-visible:` line; the subject states the effect and claims no benefit the change lacks; trailer `Assisted-by: OpenCode (<model>)` via `git commit --trailer`; no `--no-verify`, no force push; nothing is committed before the review is green (`AGENTS.md:162-175`).
- Work in a worktree, never in the shared check-out at `/home/kiesow/projects/narrare`. Where `node_modules` is shared with another check-out, prefix every command that runs pnpm with `CI=true`.
- One E2E stack at a time on this machine; two kill each other. The two full gates below run one after another, never in parallel sessions.
- A pure NIT is discarded without an issue. A larger finding with a subject of its own becomes a follow-up before the branch merges (`AGENTS.md:34-50`).

## Review Focus

1. **A reader walks away as soon as the first frame arrives** — the chat sources frame, or the live test's context frame with a call already primed. Chat: no call ran, so no audit row claims one. Live test: the primed call's row is written before the close returns. → Task 1, `test_a_disconnect_after_the_sources_frame_leaves_no_audit_row` and `test_a_walkaway_after_any_frame_closes_the_audited_stream`.
2. **A provider detail that happens to contain the words `event: error`** must not pass for the failure frame: the tests count parsed frames, and a dead provider ends the stream with exactly one coded frame. → Task 1, `test_a_failure_mid_stream_is_the_one_coded_frame` and the `event_names` assertions.
3. **Stop pressed while deltas arrive, or the editor unmounts:** no delta lands after it and no error face appears. → Task 2, `an aborted signal ends the read silently`.
4. **The connection ends without a terminal frame:** a read that threw is `network`; a stream that merely closed is `interrupted`. → Task 2, `a close without a terminal frame is interrupted` and `a read that throws is network`.
5. **One of the two canon reads fails** — the relations, not the entities: the face still names the outage, and the retry asks both reads again. → Task 3, `an unavailable relation read names the outage, and the retry re-asks both reads` on both pages.

---

## Task 1: The frame tail is the kernel's

**Files:**
- Modify: `app/kernel/llm/streaming.py` (add `answer_events` after `error_events`)
- Modify: `app/capabilities/chat/router.py:77-117` (`_events`)
- Modify: `app/capabilities/writing/router.py:97-140` (`_continuation_events`)
- Modify: `app/capabilities/prompts/router.py:243-278` (`_live_test_events`)
- Test: `app/kernel/tests/test_llm_streaming.py`
- Test, the behavior proof, unchanged except Step 11: `app/kernel/tests/test_llm_audit.py`, `app/capabilities/chat/tests/test_chat.py`, `app/capabilities/writing/tests/test_continuation.py`, `app/capabilities/prompts/tests/test_prompts_preview_live.py`
- Test helper (Step 11): `app/kernel/testing/streams.py`

**Interfaces:**
- Produces, in `app/kernel/llm/streaming.py`:

  ```python
  async def answer_events(
      events: AsyncGenerator[CompletionEvent],
      *,
      prelude: Sequence[str] = (),
      first: CompletionEvent | None = None,
      log: str,
  ) -> AsyncGenerator[str]:
  ```

  The generator a route hands to `FinalizingStreamingResponse`. It yields every `prelude` frame, frames `first` when it is a `Delta` and then every `Delta` the loop reads, ends a drained loop with `DONE_FRAME` and a caught failure with `logger.exception(log)` then `failure_frame(failure)`, and closes `events` in its `finally`. `Usage` and `Done` pass silently. `CompletionEvent` is `Delta | Usage | Done` (`app/kernel/llm/contract.py:148`).
- Preserves, by name and signature, because `chat/tests/test_chat.py` and `writing/tests/test_continuation.py` build responses from them: `_events(resolved, prompt, passages, user_id) -> AsyncGenerator[str]`, `_continuation_events(resolved, prompt, novel_id, user_id) -> AsyncGenerator[str]`, `_live_test_events(prepared, events, first) -> AsyncGenerator[str]`.
- Consumes: `audited_stream`, `DONE_FRAME`, `failure_frame`, unchanged.

**Decision D1 — the prelude sits inside the helper's `try`.** For chat nothing observable changes: the audited generator has not started, and closing an unstarted generator runs nothing. For the live test it closes a gap the move would otherwise copy. Today `prompts/router.py:256` yields the context frame outside the `try` that begins at `:258`, so a reader who walks away as soon as that frame arrives leaves the already-primed audited stream to the loop's finalizer. With the helper the row is written before the close returns. Frames and rows are the same; only the moment of the row becomes deterministic. This is the one place the task is not a pure move.

- [x] **Step 1: Baseline.** Run each and record the test counts:

  Run: `just test-file app/kernel/tests/test_llm_streaming.py`, then the same for `app/kernel/tests/test_llm_audit.py`, `app/capabilities/chat/tests/test_chat.py`, `app/capabilities/writing/tests/test_continuation.py`, `app/capabilities/prompts/tests/test_prompts_preview_live.py`
  Expected: PASS, five times. If one fails, today's behavior is the contract: stop and report before touching code.

- [x] **Step 2: Write the characterization test for D1** in `app/capabilities/chat/tests/test_chat.py`, beside `test_disconnected_stream_is_audited_once`:

  ```python
  async def test_a_disconnect_after_the_sources_frame_leaves_no_audit_row() -> None:
      """The sources go out before the provider call: a reader who walks away
      there ended a stream in which no call ran, so no row claims one."""
      response = FinalizingStreamingResponse(
          _events(_resolved(StreamProbeProvider()), "question", [], LOCAL_USER_ID),
          media_type="text/event-stream",
          headers={},
      )
      await interrupt_response(response, spec_version="2.0", frame="sources", disconnected=Event())
      async with Session() as session:
          assert await session.scalar(text("SELECT count(*) FROM llm_calls")) == 0
  ```

- [x] **Step 3: Run it against the current router.**

  Run: `just test-file app/capabilities/chat/tests/test_chat.py`
  Expected: PASS. It pins today's behavior; it must pass before and after the move.

- [x] **Step 4: Write the failing kernel tests** in `app/kernel/tests/test_llm_streaming.py`:

  ```python
  async def streamed(*events: CompletionEvent, fail: Exception | None = None) -> AsyncGenerator[CompletionEvent]:
      """An audited stream's stand-in: the events in order, then the failure."""
      for event in events:
          yield event
      if fail is not None:
          raise fail


  async def test_the_deltas_are_data_frames_between_the_prelude_and_done() -> None:
      """Deltas are data frames in order, the prelude first; usage and the
      provider's own done pass silently; the stream ends with the one done frame."""
      frames = [
          frame
          async for frame in answer_events(
              streamed(Delta("Der Nebel "), Usage(3, 2), Delta("hob sich."), DONE),
              prelude=['data: {"sources": []}\n\n'],
              log="probe stream failed",
          )
      ]
      assert frames == [
          'data: {"sources": []}\n\n',
          'data: {"delta": "Der Nebel "}\n\n',
          'data: {"delta": "hob sich."}\n\n',
          DONE_FRAME,
      ]


  @pytest.mark.parametrize("first", [Delta("Erst"), Usage(1, 1), DONE])
  async def test_a_primed_first_event_is_framed_before_the_rest(first: CompletionEvent) -> None:
      """The event a route already pulled is framed before the rest; one that
      is no delta passes silently, as it did before the move."""
      frames = [
          frame async for frame in answer_events(streamed(Delta("Rest"), DONE), first=first, log="probe")
      ]
      assert frames[-1] == DONE_FRAME
      expected = [] if not isinstance(first, Delta) else ['data: {"delta": "Erst"}\n\n']
      assert frames[:-1] == expected + ['data: {"delta": "Rest"}\n\n']


  async def test_a_failure_mid_stream_is_the_one_coded_frame(caplog: pytest.LogCaptureFixture) -> None:
      """Whatever killed the stream: the deltas that arrived, exactly one coded
      frame, no done frame — and the failure logged under the route's message."""
      frames = [
          frame
          async for frame in answer_events(
              streamed(Delta("Halb"), fail=ModelNotFoundError("acme/turbo-3")),
              log="probe stream failed",
          )
      ]
      assert frames == [
          'data: {"delta": "Halb"}\n\n',
          "event: error\ndata: "
          '{"code": "model-not-found", "model": "acme/turbo-3",'
          ' "detail": "the endpoint does not serve the model \'acme/turbo-3\'"}\n\n',
      ]
      assert caplog.messages == ["probe stream failed"]


  @pytest.mark.parametrize(
      ("stop_after", "first", "closed_after"),
      [(1, None, False), (1, Delta("Erst"), True), (2, None, True)],
      ids=["after the prelude, no call ran", "after the prelude, a primed call", "after a delta"],
  )
  async def test_a_walkaway_after_any_frame_closes_the_audited_stream(
      stop_after: int, first: CompletionEvent | None, closed_after: bool
  ) -> None:
      """Closing the framed stream is what the response does when the reader
      walks away: the audited generator closes with it, before the close
      returns. A call that never started has nothing to close."""
      closed = False

      async def audited() -> AsyncGenerator[CompletionEvent]:
          nonlocal closed
          try:
              yield Delta("one")
              yield DONE
          finally:
              closed = True

      frames = answer_events(
          audited(), prelude=['data: {"sources": []}\n\n'], first=first, log="probe stream failed"
      )
      for _ in range(stop_after):
          await anext(frames)
      await frames.aclose()
      assert closed is closed_after
  ```

- [x] **Step 5: Run them to verify they fail.**

  Run: `just test-file app/kernel/tests/test_llm_streaming.py`
  Expected: FAIL — `ImportError: cannot import name 'answer_events'`.

- [x] **Step 6: Implement `answer_events`** in `app/kernel/llm/streaming.py` as the Interfaces block describes: the tail moved verbatim from the three routers — the delta f-string, `logger.exception(log)` and `failure_frame(failure)` in the `except`, `DONE_FRAME` in the `else`, `await events.aclose()` in the `finally` — with the prelude and the primed `first` inside the `try` (D1). Import `CompletionEvent` the way this file imports `ErrorCode` and `error_code`, and `Sequence` from `collections.abc` beside `AsyncGenerator` and `Mapping`; build the module logger the way the routers build theirs. Move the two comments about the coded frame and the deterministic finalizer into the docstring; they stop being true as router comments.

  The first case of the walkaway test rests on a rule of Python, not on a choice: closing a generator that never started runs none of its body, so its `finally` does not run and no audit row is written. If the run shows otherwise, stop and report.

- [x] **Step 7: Run the kernel tests.**

  Run: `just test-file app/kernel/tests/test_llm_streaming.py`
  Expected: PASS.

- [x] **Step 8: Switch the three routers.** Each keeps its name, signature and docstring and becomes a plain `def` that returns the kernel generator. An `async def` that re-yields through `async for` would not close the inner generator on a walkaway.

  `app/capabilities/chat/router.py`:

  ```python
  def _events(
      resolved: ResolvedProvider, prompt: str, passages: list[Passage], user_id: UUID
  ) -> AsyncGenerator[str]:
      # docstring unchanged; `sources` is built as today
      events = audited_stream(
          resolved, CompletionRequest.user(prompt), user_id=user_id, task_key="chat.ask"
      )
      return answer_events(
          events,
          prelude=[f"data: {json.dumps({'sources': sources})}\n\n"],
          log="chat stream failed",
      )
  ```

  `app/capabilities/writing/router.py`: build `request` and `events` as today, then `return answer_events(events, log="continuation stream failed")`.

  `app/capabilities/prompts/router.py`: build `context` as today, then `return answer_events(events, prelude=[f"data: {json.dumps({'context': context})}\n\n"], first=first, log="live test stream failed")`. The priming in `live_test_prompt` (`:354-362`) does not change.

  Drop the imports each router no longer reads (`Delta`, `failure_frame`, `DONE_FRAME` where unused). The route functions `ask`, `continue_scene` and `live_test_prompt` do not change.

- [x] **Step 9: Run the behavior proof.** Run the five files of Step 1 again.
  Expected: PASS, with Step 1's counts plus the one test from Step 2 and the kernel tests from Step 4.

- [x] **Step 10: Static check.**

  Run: `CI=true just check`
  Expected: exit 0.

- [x] **Step 11: The stream tests count frames** — closes #742 and #740.

  Add to `app/kernel/testing/streams.py`:

  ```python
  def event_names(body: str) -> list[str]:
      """The event name of every frame in an SSE body, in order — ``message``
      for a frame that carries none (the SSE default). A count over this list
      is a count of frames; a substring count over the body is not."""
  ```

  A frame is what sits between two blank lines; its name is the text after `event: ` on the line that starts so. Pin the helper in `app/kernel/tests/test_llm_streaming.py` with the case #742 names:

  ```python
  def test_event_names_counts_frames_not_substrings() -> None:
      """A delta that echoes the marker is still a data frame, not a failure."""
      body = 'data: {"delta": "event: error"}\n\nevent: error\ndata: {"code": "unknown"}\n\n'
      assert event_names(body) == ["message", "error"]
  ```

  In `app/capabilities/chat/tests/test_chat.py` and `app/capabilities/writing/tests/test_continuation.py`, every assertion that counts or searches `event: error` or `event: done` as a substring of `response.text` — today `test_chat.py:81` and `:401`, `test_continuation.py:94` and `:337`, with the `"event: done" not in` lines beside them — asserts on `event_names(response.text)` instead: `.count("error") == 1`, and `"done" not in` the list. The exact frame strings asserted with `endswith` stay.

  In `test_a_dead_provider_ends_the_answer_with_its_coded_frame` (`test_chat.py:379-403`), replace the three final assertions with:

  ```python
      # The sources frame went out first; the error frame is the terminal one.
      assert event_names(response.text) == ["message", "error"]
      assert set(_frames(response.text)[0]) == {"sources"}
      assert response.text.endswith(frame)
  ```

  Run: `just test-file app/kernel/tests/test_llm_streaming.py`, then `just test-file app/capabilities/chat/tests/test_chat.py`, then `just test-file app/capabilities/writing/tests/test_continuation.py`
  Expected: PASS, three times — these assertions hold against the moved code.

- [x] **Step 12: Review, then commit.** The reviewer reads the diff against the Interfaces block and D1, on the proof of Steps 9 to 11. The branch's E2E proof is its one full gate (Task 2, Step 9). Commits after green; the whole-branch review over Tasks 1 and 2 follows Task 2.

  ```bash
  git commit --trailer "Assisted-by: OpenCode (<model>)" \
    -m "refactor(kernel): one frame tail for every stream" \
    -m "The tail of a stream — the delta frames, the one terminal frame and the deterministic close of the audited generator — is written once in the kernel. A fourth stream writes its request and its prelude; it can no longer spell the tail differently. A change to the close reaches every router."
  git commit --trailer "Assisted-by: OpenCode (<model>)" \
    -m "test(llm): the stream tests count parsed frames" \
    -m "Closes #742" -m "Closes #740" \
    -m "A provider detail that contains the words event: error no longer passes for the failure frame, and the sources frame the chat docstring names is now asserted."
  ```

## Task 2: One reader for every streamed answer

**Files:**
- Modify: `web/lib/api/sse.ts` (add `AnswerReader` and `readAnswer` after `readSse`)
- Modify: `app/capabilities/writing/web/workspace.ts:664-747` (`errorCodeOf`, `consumeContinuation`)
- Modify: `app/capabilities/prompts/web/promptsQuery.ts:337-374` (the frame loop in `startLiveTest`)
- Test: `web/lib/api/sse.test.ts`
- Test, the behavior proof, unchanged: `app/capabilities/writing/web/workspace.test.tsx:660-882`, `app/capabilities/prompts/web/PromptsPage.test.tsx:1047-1245`

**Interfaces:**
- Produces, in `web/lib/api/sse.ts`:

  ```ts
  export interface AnswerReader {
    frame(data: string): void;
    done(): void;
    error(code: string): void;
  }

  export async function readAnswer(
    body: ReadableStream<Uint8Array>,
    signal: AbortSignal,
    reader: AnswerReader,
  ): Promise<void>
  ```

  `frame` receives the raw `data` of every frame before the end — the consumer knows whether it carries a delta, a context or sources. `done` reports the done frame. `error` reports each other ending once: the coded error frame with its code (`unknown` when a malformed frame names none — today's `errorCodeOf`, `workspace.ts:664-673`), a close without a terminal frame as `interrupted`, a read that threw as `network`. Every frame is checked against `signal.aborted` first; after a stop nothing reaches the reader and no ending is reported.
- Consumes: `readSse` (`web/lib/api/sse.ts:39`), unchanged.
- Preserves: `consumeContinuation(sceneId, prompt, signal, sink): Promise<void>` and `startLiveTest(key, body, signal, sink): Promise<void>`, their sinks and everything before the frame loop.

- [x] **Step 1: Baseline.**

  Run: `CI=true pnpm --dir web exec vitest run lib/api/sse.test.ts ../app/capabilities/writing/web/workspace.test.tsx ../app/capabilities/prompts/web/PromptsPage.test.tsx`
  Expected: PASS. Record the test count.

- [x] **Step 2: Write the failing tests** in `web/lib/api/sse.test.ts`, a new `describe("readAnswer — the kernel's terminal contract")`, with `streamOf` from the file and these locals:

  ```ts
  const DELTA = 'data: {"delta": "Der Nebel hob sich "}\n\n';
  const DONE = "event: done\ndata: {}\n\n";
  const readerSpy = () => ({ frame: vi.fn(), done: vi.fn(), error: vi.fn() });

  /** A stream the test feeds by hand, so a frame can land after the stop. */
  function heldStream() {
    let controller!: ReadableStreamDefaultController<Uint8Array>;
    const stream = new ReadableStream<Uint8Array>({
      start: (c) => {
        controller = c;
      },
    });
    const encoder = new TextEncoder();
    return { stream, push: (text: string) => controller.enqueue(encoder.encode(text)) };
  }

  it("reads the answer's data frames to its done frame, in order", async () => {
    const reader = readerSpy();
    await readAnswer(streamOf([DELTA, DONE]), new AbortController().signal, reader);
    expect(reader.frame).toHaveBeenCalledTimes(1);
    expect(reader.frame).toHaveBeenCalledWith('{"delta": "Der Nebel hob sich "}');
    expect(reader.done).toHaveBeenCalledTimes(1);
    expect(reader.error).not.toHaveBeenCalled();
  });

  it("the coded error frame is the one ending — its code, or unknown when the frame names none", async () => {
    const coded = readerSpy();
    await readAnswer(
      streamOf([DELTA, 'event: error\ndata: {"code": "key-unavailable"}\n\n']),
      new AbortController().signal,
      coded,
    );
    expect(coded.frame).toHaveBeenCalledTimes(1);
    expect(coded.error).toHaveBeenCalledTimes(1);
    expect(coded.error).toHaveBeenCalledWith("key-unavailable");
    expect(coded.done).not.toHaveBeenCalled();

    const malformed = readerSpy();
    await readAnswer(streamOf(["event: error\ndata: not json\n\n"]), new AbortController().signal, malformed);
    expect(malformed.error).toHaveBeenCalledWith("unknown");
  });

  it("a close without a terminal frame is interrupted", async () => {
    const reader = readerSpy();
    await readAnswer(streamOf([DELTA]), new AbortController().signal, reader);
    expect(reader.frame).toHaveBeenCalledTimes(1);
    expect(reader.error).toHaveBeenCalledWith("interrupted");
    expect(reader.done).not.toHaveBeenCalled();
  });

  it("a read that throws is network", async () => {
    const reader = readerSpy();
    const stream = new ReadableStream<Uint8Array>({
      start: (controller) => controller.error(new Error("the connection died")),
    });
    await readAnswer(stream, new AbortController().signal, reader);
    expect(reader.error).toHaveBeenCalledTimes(1);
    expect(reader.error).toHaveBeenCalledWith("network");
  });

  it("an aborted signal ends the read silently — nothing reaches the reader after the stop", async () => {
    const wire = heldStream();
    const controller = new AbortController();
    const reader = readerSpy();
    const reading = readAnswer(wire.stream, controller.signal, reader);
    wire.push(DELTA);
    await vi.waitFor(() => expect(reader.frame).toHaveBeenCalledTimes(1));
    controller.abort();
    wire.push(DONE);
    await reading;
    expect(reader.done).not.toHaveBeenCalled();
    expect(reader.error).not.toHaveBeenCalled();
  });
  ```

- [x] **Step 3: Run them to verify they fail.**

  Run: `CI=true pnpm --dir web exec vitest run lib/api/sse.test.ts`
  Expected: FAIL — `readAnswer` is not exported.

- [x] **Step 4: Implement `readAnswer`** in `web/lib/api/sse.ts` as the Interfaces block describes: the loop both consumers spell today, moved — `if (signal.aborted) return` before each frame, `done` and `error` as the terminal frames, the fallback after the loop and in the `catch`. The code parsing of the error frame is `errorCodeOf` from `workspace.ts:664-673`, moved.

- [x] **Step 5: Run the new tests.**

  Run: `CI=true pnpm --dir web exec vitest run lib/api/sse.test.ts`
  Expected: PASS.

- [x] **Step 6: Switch the two consumers.** Each imports `readAnswer` where it imported `readSse`, and drops the import it no longer reads. Everything before the frame loop stays as it is.

  `consumeContinuation` in `workspace.ts` — the `try` block from `:729` to the end becomes:

  ```ts
    await readAnswer(response.body, signal, {
      frame: (data) => {
        const delta = deltaOf(data);
        if (delta !== null) sink.delta(delta);
      },
      done: () => sink.done(),
      error: (code) => sink.error(code),
    });
  ```

  `errorCodeOf` leaves the file when nothing else in it reads `errorCodeOf`; `deltaOf` stays.

  `startLiveTest` in `promptsQuery.ts` — the `try` block from `:339` becomes:

  ```ts
    await readAnswer(response.body, signal, {
      frame: (data) => {
        let payload: { context?: unknown; delta?: unknown } | null = null;
        try {
          payload = JSON.parse(data) as { context?: unknown; delta?: unknown };
        } catch {
          payload = null;
        }
        if (payload !== null && isContext(payload.context)) {
          sink.context(payload.context);
          return;
        }
        if (payload !== null && typeof payload.delta === "string") sink.delta(payload.delta);
      },
      done: () => sink.done(),
      error: (code) => sink.error(code),
    });
  ```

- [x] **Step 7: Run the behavior proof.** Run the command of Step 1 again.
  Expected: PASS, with Step 1's count plus the five new tests.

- [x] **Step 8: Static check.**

  Run: `CI=true just check`
  Expected: exit 0.

- [x] **Step 9: Full gate, once, for the branch** — before any review of the branch. `app/kernel` is a shared surface and pulls all seven suites (`scripts/affected.py:37`), so this one run is also the E2E proof of Task 1.

  Run: `CI=true just verify all`
  Expected: exit 0. It is not repeated after a fix round; then only the gate covering the fixed path runs. A red leg is re-run alone with `CI=true just test-e2e-file <its file>`.

- [x] **Step 10: Review, then commit, then push.** The task review, then the whole-branch review over Tasks 1 and 2. Commit after the task review is green; push after the whole-branch review is green.

  ```bash
  git commit --trailer "Assisted-by: OpenCode (<model>)" \
    -m "refactor(web): one reader for every streamed answer" \
    -m "The frame loop, the abort check and the terminal frame of a streamed answer are read once, in the shell. A third consumer — the free chat's dock — parses its own frames and inherits the ending rules instead of copying them."
  git push narrare refactor/streaming-seams
  ```

## Task 3: The canon roster is one hook

Closes #922. Lane B: branch `refactor/knowledge-canon-roster` from `main`, one implementer, the Lane B loop.

> Done on its own branch in its own session: commit `f878bcdaa`, reviewed green, PR #1065 open with green CI, unmerged. Task 3's steps are ticked on the coordinator's confirmation of 2026-11-30; Tasks 1 and 2 landed on `refactor/streaming-seams` (`a6f9f46c5`, `4ac733f75`, `197d81a0c`).

**Files:**
- Create: `app/capabilities/knowledge/web/useCanonRoster.ts`
- Modify: `app/capabilities/knowledge/web/LoreGraphPage.tsx` (`:134-135`, `:166-167`, `:399-417`, `:426-435`, `:438-444`)
- Modify: `app/capabilities/knowledge/web/DossiersPage.tsx` (`:74-82`, `:97-109`, `:131`, `:146-152`, `:154-160`)
- Test: `app/capabilities/knowledge/web/LoreGraphPage.test.tsx`, `app/capabilities/knowledge/web/DossiersPage.test.tsx`

**Interfaces:**
- Produces, in `app/capabilities/knowledge/web/useCanonRoster.ts`, importing `useEntitiesQuery` and `useNovelRelationsQuery` from `@shell/lib/query`:

  ```ts
  type CanonEntity = NonNullable<ReturnType<typeof useEntitiesQuery>["data"]>[number];
  type CanonRelation = NonNullable<ReturnType<typeof useNovelRelationsQuery>["data"]>[number];

  /** The text a canon page searches in an entity besides its type. */
  export type CanonMatch = (entity: CanonEntity, needle: string) => boolean;

  export interface CanonRoster {
    entityList: CanonEntity[];
    relationList: CanonRelation[];
    visible: CanonEntity[];
    selected: CanonEntity | null;
    selectedRelations: CanonRelation[];
    pending: boolean;
    failed: boolean;
    retry: () => void;
  }

  export function useCanonRoster(
    novelId: string,
    selectedId: string | undefined,
    filter: { activeType: string | null; query: string; matches: CanonMatch },
  ): CanonRoster
  ```

  Each field is the code the two pages spell today, moved: the two reads; the two lists with their `useMemo` identity; `visible` — the list filtered by `activeType === null || entity.type === activeType` and by `needle === "" || matches(entity, needle)`, with `needle` the trimmed, lower-cased `query`; `selected`, resolved to `null` for an id no entity carries; `selectedRelations` in both directions; `pending` and `failed` as the `||` of the two reads; `retry` asking both reads again. `typeCounts`, the graph's `visibleRelations`, `nameById` and `edge` stay in their pages.
- Consumes: `useEntitiesQuery`, `useNovelRelationsQuery` (`web/lib/query.ts:702-727`, `:757-769`), unchanged.

- [x] **Step 1: Baseline.**

  Run: `CI=true pnpm --dir web exec vitest run ../app/capabilities/knowledge/web/LoreGraphPage.test.tsx ../app/capabilities/knowledge/web/DossiersPage.test.tsx`
  Expected: PASS. Record the test count; it must not drop.

- [x] **Step 2: Write the unpinned case on both pages**, in each file's `describe("the honest states")`, beside `an unavailable web names itself and offers the retry` (`LoreGraphPage.test.tsx:504`) and `an unavailable cast names itself and offers the retry` (`DossiersPage.test.tsx:558`):

  ```tsx
  it("an unavailable relation read names the outage, and the retry re-asks both reads", async () => {
    const asked: string[] = [];
    const asksFor = (read: string) => asked.filter((path) => path.endsWith(`/${read}`)).length;
    api.GET.mockImplementation((path: string) => {
      asked.push(path);
      if (path === "/api/knowledge/novels/{novel_id}/relations") {
        return Promise.resolve({ data: undefined, response: new Response(null, { status: 500 }) });
      }
      return baseGet(path);
    });
    await renderGraph();
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(de["knowledge.graph.loadFailed"])).toBeTruthy();
    const entitiesBefore = asksFor("entities");
    const relationsBefore = asksFor("relations");
    api.GET.mockImplementation(baseGet);
    fireEvent.click(within(alert).getByRole("button", { name: de["knowledge.graph.retry"] }));
    expect(await screen.findAllByTestId("graph-node")).toHaveLength(4);
    expect(asksFor("entities")).toBe(entitiesBefore + 1);
    expect(asksFor("relations")).toBe(relationsBefore + 1);
  });
  ```

  In `DossiersPage.test.tsx` the same test with `renderDossiers()`, `de["knowledge.dossiers.loadFailed"]`, `de["knowledge.graph.retry"]` and `"dossier-card"`.

- [x] **Step 3: Run them against the current pages.**

  Run: the command of Step 1.
  Expected: PASS, plus two. They pin today's behavior. If one fails, today's behavior is the contract: stop and report.

- [x] **Step 4: Create `useCanonRoster.ts`** with the signature and fields of the Interfaces block.

- [x] **Step 5: Compose it in both pages.** Call the hook once, after `novelId`, `selectedId`, `activeType` and `query` exist; a plain derivation that sits below that point moves up, hooks keep their order. Never a second `useEntitiesQuery` in a page — a field the hook does not return is added to the hook.

  `LoreGraphPage.tsx`, at module scope and in the component:

  ```tsx
  const matchesName: CanonMatch = (entity, needle) => entity.name.toLowerCase().includes(needle);
  // …
  const { entityList, relationList, visible: visibleEntities, selected, selectedRelations, pending, failed, retry } =
    useCanonRoster(novelId, selectedId, { activeType, query, matches: matchesName });
  ```

  `DossiersPage.tsx`:

  ```tsx
  const matchesNameOrBody: CanonMatch = (entity, needle) =>
    entity.name.toLowerCase().includes(needle) || entity.content.toLowerCase().includes(needle);
  // …
  const { entityList, relationList, visible, selected, selectedRelations, pending, failed, retry } =
    useCanonRoster(novelId, selectedId, { activeType, query, matches: matchesNameOrBody });
  ```

  The pages' own `select`, `goGraph`, `goDossiers` and the URL handling do not change: the graph keeps `interview` in its search, the dossiers navigate with `replace: true`.

- [x] **Step 6: Run the proof.** Run the command of Step 1 again.
  Expected: PASS, with Step 1's count plus two.

- [x] **Step 7: Static check.**

  Run: `CI=true just check`
  Expected: exit 0.

- [x] **Step 8: Full gate for the affected scope, once, before the review.**

  Run: `CI=true just verify knowledge`
  Expected: exit 0. It is not repeated after a fix round; then only the gate covering the fixed path runs.

- [x] **Step 9: Review, then commit.** One independent reviewer reads the whole diff against `main` at tree hash A; one fix round answers every finding; at most one re-review reads the diff A→B; after a fix only the gate covering the fixed path runs. Evidence goes to `.superpowers/sdd/lane-b-knowledge-canon-roster/`.

  ```bash
  git commit --trailer "Assisted-by: OpenCode (<model>)" \
    -m "refactor(knowledge): the canon roster is one hook" \
    -m "Closes #922" \
    -m "The two canon pages read the entities and their relations, filter, resolve the selected entity and retry through one hook. A next canon surface composes the hook and brings only the text it searches; the stale-param fix of W5 would have had one home. The two filters' predicates stay with their pages."
  git push narrare refactor/knowledge-canon-roster
  ```

## 5. Deferred, with the trigger that reopens each

| Candidate | Where it lives today | Reopens when |
|---|---|---|
| E2E install helper | `SETUP_ANSWERS`, `_client`, `complete_setup`, `delete_novel` byte-identical in the `e2e/conftest.py` of writing, knowledge, planning, prompts, settings; chat and setup differ by design | A sixth suite with an `installed` fixture, or the next change to `SETUP_ANSWERS` or the install sequence — extract it inside that change |
| Job-audit callback factory | `app/capabilities/knowledge/jobs.py:363-386`, `:495-516` | The wave that builds contract 2.1, one usage record per run (`ROADMAP.md:114`); a helper built now would guess its run identifier |
| Query invalidation seam | `invalidateNovelShelf` private at `web/lib/query.ts:1731-1734`; the same two keys at `writing/web/workspace.ts:199-203`, `:474-477` | A change to the `["novels"]` and `["activity"]` family |
| Word-count SQL | `writing/repository.py:37-51`, `planning/repository.py:31-45` | A third backend consumer (Stats, contract 2.8) or a divergence between the two |
| Entity roster read | `writing/repository.py:54-61`, `knowledge/repository.py:143-194`, `chat/repository.py:236-250` — three deliberately different contracts | A further assistant mode that needs chat's roster form (Phase 3.1) |
| #946, the outage gates | `prompts/web/PromptsPage.tsx:195`, `settings/web/ai-rules/AiRulesPage.tsx:149` | A bug, not a refactor: its own Lane B fix per capability. W9 shows the intended shape at `knowledge/web/interview/useInterview.ts:284-287` |

Not opened at all: splitting `writing/service.py`, `WorkspacePage.tsx`, `BookSettings.tsx` or `web/lib/query.ts` for their size; a migration or CI rewrite; moving every query hook into its capability; merging the two `EntityRepository` classes; unifying the audit lifetimes or the two pre-stream HTTP contracts.

## 6. Commits, branches, pull requests

- **Branch `refactor/streaming-seams`** from `main`: Task 1 (two commits), Task 2 (one commit). One full gate (Task 2, Step 9), one whole-branch review.
- **Branch `refactor/knowledge-canon-roster`** from `main`: Task 3 (one commit), the Lane B loop with its one full gate (Task 3, Step 8).
- **Gates.** Each branch runs its full gate exactly once, before its review: `CI=true just verify all` for the streaming branch, `CI=true just verify knowledge` for the roster branch. The single E2E legs of chat, writing and prompts are not run on their own before it; the full gate runs them. After a fix round only the gate covering the fixed path runs.
- Both branches can be worked at the same time; their E2E runs cannot (Global Constraints).
- Pull request titles name the change in plain language and are not conventional commits — the merge commit carries them: "One frame tail in the kernel and one stream reader in the shell"; "The canon roster is read once for the graph and the dossiers". The body references this plan and the design note.
- The design note `2026-11-29-streaming-seams-design.md` moves to `docs/superpowers/specs/` in the step in which this plan moves to `docs/superpowers/plans/` — moved, never copied.
