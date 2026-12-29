/**
 * The prompt editor (W8 Task 12): the drafted right-hand column of the
 * `ai-prompts-overrides` authority — the scope chips (the novel chip only
 * where the key is scopable), the state info card per override state, the
 * variable legend (click = insert at the cursor), the draft textarea beside
 * the read-only bundled reference, the Ablehnungsgründe expander, and the
 * toolbar: the diff (the saved tiers, asked from the endpoint), the reset
 * with its one-time confirmation, the provider-free preview riding Task
 * 11's POST, the live test whose warning precedes the call, and the save
 * through the gate.
 *
 * Porting dispositions from the Stitch round — the honest-state rules:
 * - No „Prüfung erfolgreich“ bar while idle: no client-side Jinja check
 *   exists, and a success line without a check is a lie. The expander's
 *   refusal grounds stand instead; the preview's and the save's outcomes
 *   are the checks the faces answer on.
 * - No token estimate in the diagnostics: no read answers it (the
 *   diagnostics carry chars and lines) — the draft's „~214 Tokens“ is an
 *   invented number.
 * - No per-variable „Herkunft“ labels: the provenance the API answers is
 *   `{name, value, used}` — the used mark is the honest fact.
 * - The live test's context names the provider KIND, never a model
 *   marketing name: the fake wears its honest mark, a named driver its
 *   kind.
 */

import { useId, useRef, useState } from "react";
import { useTranslation } from "@shell/lib/i18n";
import { formatDate } from "@shell/lib/format";
import type { PromptRevisionSummary } from "@shell/lib/api/client";
import { FOCUS } from "@shell/ui/card";
import { Dialog } from "@shell/ui/dialog";
import { FieldShell, inputFace } from "@shell/ui/input";
import { Icon, type IconName } from "@shell/ui/icons";
import { usePreviewPrompt, usePromptDiff, usePromptRevisionCompare, usePromptRevisions, useRestorePrompt, useSavePrompt, type WireError } from "./promptsQuery";
import { RefusalFace } from "./refusal";
import { LiveTest, PRIMARY_BUTTON, SERIF, TOOLBAR_BUTTON } from "./liveTest";


const MONO = "[font-family:var(--font-mono)]";


const CHIP =
  `rounded-[var(--radius-control)] px-2.5 py-1 text-meta font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`;


/** The bundled keys' glyphs, in the draft's icon order. The registry's key
 *  set is closed; an unknown key answers no glyph (it never mounts). */
const KEY_ICONS: Readonly<Record<string, IconName>> = {
  "writing.continuation": "editNote",
  "chat.ask": "chat",
  "knowledge.extract-entities": "knowledge",
  "knowledge.check-consistency": "balance",
  "knowledge.entity-interview": "person",
};


export interface EditorScope {
  /** The tier the editor edits: the novel's own or the global one. */
  tier: "novel" | "global";
  /** The novel the novel tier names; null on the global tier. */
  novelId: string | null;
  /** The series context the reads ride, derived per key (Greptile
   *  round 2): the filtered volume's series unconditionally for the
   *  knowledge keys, only while it inherits the series voice for the
   *  gated keys — the page's per-key derivation, matching production. */
  seriesId: string | null;
  /** The novel's display name; null on the global tier. */
  novelTitle: string | null;
  /** Whether the novel chip stands at all: a scopable key AND a novel
   *  filtered in the Geltungsbereich — the chip switches the tier, so it
   *  stays visible on the global tier too. */
  novelChip: boolean;
  /** The filtered novel's display name, for the chip's label. */
  filteredNovelTitle: string | null;
}


export function PromptEditor(props: {
  promptKey: string;
  detail: {
    bundled_content: string;
    variables: { name: string; example: string }[];
    override: { scope: string; content: string } | null;
    effective_content: string;
  };
  scope: EditorScope;
  onScopeChange: (tier: "novel" | "global") => void;
  resetPending: boolean;
  resetFailure: WireError | null;
  onReset: (key: string, novelId: string | null) => void;
  onSaveStart: () => number;
  onSaveSuccess: (resetToken: number) => void;
}) {
  const t = useTranslation();
  const { promptKey, detail, scope } = props;

  // The draft: the override in force when one stands, the effective source
  // otherwise — the baseline the dirty check compares against. The page keys
  // the editor on key+scope, so a tier or key switch REMOUNTS and the draft
  // starts at the new tier's baseline. A confirmed reset advances the shared
  // mutation revision, so its fresh detail remounts here too. An ordinary
  // refetch that lands mid-typing (the save's invalidation, the bytes changing
  // under the cursor) never clobbers the draft — keystrokes belong to their author.
  const baseline = detail.override !== null ? detail.override.content : detail.effective_content;
  const [draft, setDraft] = useState(baseline);
  const [savedFace, setSavedFace] = useState(false);
  const [saveFailure, setSaveFailure] = useState<WireError | null>(null);
  const [confirmReset, setConfirmReset] = useState(false);
  const [diffOpen, setDiffOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [compareSelection, setCompareSelection] = useState<string[]>([]);
  const [pendingRestore, setPendingRestore] = useState<PromptRevisionSummary | null>(null);
  const [restoreFailure, setRestoreFailure] = useState<WireError | null>(null);
  const restoreCancelRef = useRef<HTMLButtonElement | null>(null);
  const restoreTitleId = useId();
  const restoreBodyId = useId();
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const novelId = scope.tier === "novel" ? scope.novelId : null;
  const seriesId = scope.tier === "novel" ? scope.seriesId : null;
  const diff = usePromptDiff(promptKey, novelId, seriesId, diffOpen);
  const save = useSavePrompt();
  const preview = usePreviewPrompt();
  const revisions = usePromptRevisions(promptKey, novelId, historyOpen);
  const compare = usePromptRevisionCompare(
    promptKey,
    compareSelection[0] ?? null,
    compareSelection[1] ?? null,
    compareSelection.length === 2,
  );
  const restore = useRestorePrompt();
  const { resetPending, resetFailure, onReset, onSaveStart, onSaveSuccess } = props;
  // A write in flight — the reset's or a restore's — holds every control that
  // could race it: a restore landing over edits typed after its click would
  // discard them, and a draft is in no history.
  const writePending = resetPending || restore.isPending;

  const dirty = draft !== baseline;
  const failure = saveFailure ?? resetFailure ?? restoreFailure;

  function insertVariable(name: string): void {
    if (writePending) return;
    const textarea = textareaRef.current;
    if (textarea === null) {
      setDraft((current) => `${current}{{${name}}}`);
      return;
    }
    const at = textarea.selectionStart ?? draft.length;
    const next = `${draft.slice(0, at)}{{${name}}}${draft.slice(textarea.selectionEnd ?? at)}`;
    setDraft(next);
    // The inserted marker lands under the cursor, where the click promised.
    requestAnimationFrame(() => {
      textarea.focus();
      const position = at + name.length + 4;
      textarea.setSelectionRange(position, position);
    });
  }

  function runSave(): void {
    if (writePending) return;
    setSavedFace(false);
    setSaveFailure(null);
    setRestoreFailure(null);
    const resetToken = onSaveStart();
    save.mutate(
      { key: promptKey, content: draft, novelId },
      {
        onSuccess: () => {
          setSavedFace(true);
          // Only a landed save retires the reset operation that already
          // existed when this save began. A newer reset keeps its refusal.
          onSaveSuccess(resetToken);
        },
        onError: (cause) => setSaveFailure(cause),
      },
    );
  }

  function runReset(): void {
    setConfirmReset(false);
    setSavedFace(false);
    setSaveFailure(null);
    setRestoreFailure(null);
    onReset(promptKey, novelId);
  }

  function runPreview(): void {
    if (writePending) return;
    preview.mutate({ key: promptKey, novelId, seriesId, draft: dirty ? draft : null });
  }

  function toggleCompareSelection(id: string): void {
    setCompareSelection((current) => {
      if (current.includes(id)) return current.filter((selected) => selected !== id);
      const second = current[1];
      return current.length < 2 || second === undefined ? [...current, id] : [second, id];
    });
  }

  function sourceLabel(row: PromptRevisionSummary): string {
    if (row.source === "restore") {
      const origin = revisions.data?.find((candidate) => candidate.id === row.restored_from);
      if (origin !== undefined) {
        return t("prompts.history.source.restoredFrom", {
          date: formatDate(origin.created_at, { dateStyle: "medium", timeStyle: "short" }),
        });
      }
    }
    return t(`prompts.history.source.${row.source}` as Parameters<typeof t>[0]);
  }

  function runRestore(): void {
    if (pendingRestore === null) return;
    const target = pendingRestore;
    setPendingRestore(null);
    setRestoreFailure(null);
    setSaveFailure(null);
    setSavedFace(false);
    restore.mutate(
      { key: promptKey, revisionId: target.id, novelId: target.novel_id },
      {
        onSuccess: (fresh) => {
          setDraft(fresh.effective_content);
          setSavedFace(true);
        },
        onError: (cause) => setRestoreFailure(cause),
      },
    );
  }
  const lineCount = draft === "" ? 0 : draft.split("\n").length;

  return (
    <section
      data-testid="prompts-editor"
      aria-label={t("prompts.editor.scope.label")}
      className="space-y-4"
    >
      <div className="rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-card">
        {/* Title, identifier and the scope chips. */}
        <div className="flex flex-col gap-3 border-b border-border/60 pb-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex items-center gap-2">
              <h2 className={`${SERIF} text-2xl font-bold text-foreground`}>
                <span className="me-2 inline-flex align-middle text-primary">
                  <Icon name={KEY_ICONS[promptKey] ?? "document"} size={18} />
                </span>
                {t(`prompts.key.${promptKey}` as Parameters<typeof t>[0])}
              </h2>
              <span className={`${MONO} rounded-[var(--radius-sm)] border border-border bg-surface px-2 py-0.5 text-xs text-muted`} data-testid="editor-key">
                {promptKey}
              </span>
            </div>
            <p className="mt-1 text-meta text-muted">
              {t(`prompts.key.${promptKey}.desc` as Parameters<typeof t>[0])}
            </p>
          </div>

          <fieldset
            aria-label={t("prompts.editor.scope.label")}
            className="min-w-0 flex items-center gap-1.5 self-start rounded-[var(--radius-sm)] border border-border bg-surface p-1 sm:self-auto"
          >
            <button
              type="button"
              data-testid="scope-chip-global"
              aria-pressed={scope.tier === "global"}
              onClick={() => { if (!writePending) props.onScopeChange("global"); }}
              disabled={writePending}
              className={`${CHIP} ${scope.tier === "global" ? "bg-primary font-semibold text-primary-foreground shadow-card" : "text-muted hover:text-foreground"}`}
            >
              {t("prompts.editor.scope.global")}
            </button>
            {scope.novelChip && scope.filteredNovelTitle !== null && (
              <button
                type="button"
                data-testid="scope-chip-novel"
                aria-pressed={scope.tier === "novel"}
                onClick={() => { if (!writePending) props.onScopeChange("novel"); }}
                disabled={writePending}
                className={`${CHIP} ${scope.tier === "novel" ? "bg-primary font-semibold text-primary-foreground shadow-card" : "text-muted hover:text-foreground"}`}
              >
                {t("prompts.editor.scope.novel", { novel: scope.filteredNovelTitle })}
              </button>
            )}
          </fieldset>
        </div>

        {/* The state info card: the override facts of the tier under edit. */}
        <div className="mt-3 rounded-[var(--radius-sm)] border border-border bg-surface p-3 text-meta text-foreground" data-testid="editor-state">
          {detail.override !== null && detail.override.scope === "novel" ? (
            <p>{t("prompts.editor.overrideActive.novel", { novel: scope.novelTitle ?? "" })}</p>
          ) : detail.override !== null && detail.override.scope === "series" ? (
            <p>{t("prompts.editor.overrideActive.series")}</p>
          ) : detail.override !== null ? (
            <p>{t("prompts.editor.overrideActive.global")}</p>
          ) : scope.tier === "novel" ? (
            <p>{t("prompts.editor.inherit.body")}</p>
          ) : (
            <p className="text-muted">{t("prompts.sovereign.body")}</p>
          )}
        </div>

        {/* The variable legend: click inserts the marker at the cursor. */}
        <div className="mt-3 space-y-1.5" data-testid="variables-legend">
          <div className="text-meta font-semibold text-muted">{t("prompts.editor.variables.label")}</div>
          <div className="flex flex-wrap items-center gap-2">
            {detail.variables.map((variable) => (
              <button
                key={variable.name}
                type="button"
                title={t("prompts.editor.variables.insert")}
                onClick={() => insertVariable(variable.name)}
                disabled={writePending}
                className={`${MONO} inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-border bg-surface px-2 py-1 text-xs text-primary transition-colors hover:bg-soft disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}
              >
                <span className="font-bold">{`{{${variable.name}}}`}</span>
                <span className="text-muted">{t("prompts.editor.variables.example", {example: variable.example})}</span>
              </button>
            ))}
          </div>
        </div>

        {/* The two panes: the read-only bundled reference, the draft. */}
        <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-12">
          <div className="flex flex-col overflow-hidden rounded-[var(--radius-sm)] border border-border bg-surface md:col-span-5">
            <div className="flex items-center justify-between border-b border-border bg-soft px-3 py-2">
              <span className="text-meta font-semibold text-foreground">{t("prompts.editor.bundled.title")}</span>
              <span className="rounded-[var(--radius-sm)] border border-border bg-panel px-1.5 py-0.5 text-eyebrow font-medium text-muted">
                {t("prompts.editor.bundled.readonly")}
              </span>
            </div>
            <pre className={`${MONO} flex-1 overflow-x-auto whitespace-pre-wrap p-3 text-xs leading-relaxed text-muted`}>
              {detail.bundled_content}
            </pre>
          </div>

          <div className="flex flex-col overflow-hidden rounded-[var(--radius-sm)] border border-primary bg-panel shadow-card md:col-span-7">
            <div className="flex items-center justify-between border-b border-border bg-surface px-3 py-2">
              <span className="text-meta font-semibold text-primary">
                {scope.tier === "novel" && scope.novelTitle !== null
                  ? t("prompts.editor.draft.title.novel", { novel: scope.novelTitle })
                  : t("prompts.editor.draft.title.global")}
              </span>
              <span className={`${MONO} text-eyebrow text-muted`} data-testid="draft-meta">
                {t("prompts.editor.draft.meta", { count: lineCount })}
              </span>
            </div>
            <div className="p-3">
              <FieldShell id="prompts-draft">
                {(wire) => (
                  <textarea
                    ref={textareaRef}
                    id={wire.id}
                    data-testid="draft-textarea"
                    aria-label={
                      scope.tier === "novel" && scope.novelTitle !== null
                        ? t("prompts.editor.draft.title.novel", { novel: scope.novelTitle })
                        : t("prompts.editor.draft.title.global")
                    }
                    aria-describedby={wire.describedBy}
                    aria-invalid={wire.invalid}
                    spellCheck={false}
                    value={draft}
                    disabled={writePending}
                    onChange={(event) => {
                      if (writePending) return;
                      setDraft(event.target.value);
                      setSavedFace(false);
                    }}
                    className={`${inputFace} border-border min-h-56 w-full resize-y py-2 leading-relaxed disabled:cursor-not-allowed ${FOCUS}`}
                  />
                )}
              </FieldShell>
            </div>
          </div>
        </div>

        {/* The save face and the refusal family; the Ablehnungsgründe. */}
        <div className="mt-3 space-y-2" data-testid="refusal-reasons">
          {savedFace && (
            <p className="rounded-[var(--radius-sm)] border border-success/40 bg-panel p-2.5 text-meta font-semibold text-success" role="status" data-testid="saved-face">
              {t("prompts.saved")}
            </p>
          )}
          {failure !== null && <RefusalFace failure={failure} />}
          {save.isPending && <p className="text-meta text-muted">{t("prompts.editor.save.busy")}</p>}
          <details className="rounded-[var(--radius-sm)] border border-border bg-surface p-3 text-meta">
            <summary className="min-h-6 cursor-pointer text-muted transition-colors hover:text-foreground">
              {t("prompts.reasons.title")}
            </summary>
            <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
              <ReasonTile title={t("prompts.reasons.syntax.title")} body={t("prompts.reasons.syntax.body")} />
              <ReasonTile title={t("prompts.reasons.variable.title")} body={t("prompts.reasons.variable.body")} />
              <ReasonTile title={t("prompts.reasons.cycle.title")} body={t("prompts.reasons.cycle.body")} />
              <ReasonTile title={t("prompts.reasons.marker.title")} body={t("prompts.reasons.marker.body")} />
            </div>
          </details>
        </div>

        {/* The toolbar: diff, reset, preview, live test, save. */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-border/60 pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" data-testid="diff-button" onClick={() => setDiffOpen((open) => !open)} disabled={writePending} className={TOOLBAR_BUTTON}>
              <Icon name="viewList" size={15} />
              <span>{t("prompts.editor.diff.button")}</span>
            </button>
            <button
              type="button"
              data-testid="reset-button"
              title={scope.tier === "novel" ? t("prompts.editor.resetTitle") : t("prompts.editor.deleteTitle")}
              onClick={() => setConfirmReset(true)}
              disabled={writePending}
              className={TOOLBAR_BUTTON}
            >
              <Icon name="refresh" size={15} />
              <span>{scope.tier === "novel" ? t("prompts.editor.reset") : t("prompts.editor.deleteOverride")}</span>
            </button>
            {confirmReset && (
              <span className="inline-flex items-center gap-2 rounded-[var(--radius-sm)] border border-warning/50 bg-panel px-2.5 py-1 text-meta text-foreground" data-testid="reset-confirm">
                <span>{t("prompts.editor.resetConfirm")}</span>
                <button type="button" data-testid="reset-go" onClick={runReset} disabled={writePending} className={`rounded-[var(--radius-sm)] bg-primary px-2 py-1 text-meta font-semibold text-primary-foreground disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}>
                  {t("prompts.editor.resetGo")}
                </button>
                <button
                  type="button"
                  data-testid="reset-cancel"
                  onClick={() => setConfirmReset(false)}
                  disabled={writePending}
                  className={`rounded-[var(--radius-sm)] px-2 py-1 text-meta text-muted transition-colors hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}
                >
                  {t("prompts.live.cancel")}
                </button>
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button type="button" data-testid="preview-button" onClick={runPreview} disabled={writePending} className={TOOLBAR_BUTTON}>
              <Icon name="insights" size={15} />
              <span>{t("prompts.preview.button")}</span>
            </button>
            <button type="button" data-testid="save-button" onClick={runSave} disabled={save.isPending || writePending} className={PRIMARY_BUTTON}>
              <Icon name="check" size={15} />
              <span>{save.isPending ? t("prompts.editor.save.busy") : t("prompts.editor.save")}</span>
            </button>
          </div>
        </div>
      </div>

      {/* The live-test card: the warning precedes the call — it stands above
          the trigger in every phase, exactly where the states reference
          draws Werkzeug 02. The overrides draft's extra toolbar button folds
          into this card's trigger: one door per action. */}
      <LiveTest promptKey={promptKey} novelId={novelId} seriesId={seriesId} dirty={dirty} draft={dirty ? draft : null} disabled={writePending} />

      {/* The preview card: the provider-free render and its diagnostics. */}
      {(preview.isPending || preview.data !== undefined || preview.isError) && (
        <div className="rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-card" data-testid="preview-card">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/60 pb-2">
            <h3 className="text-label font-semibold text-foreground">{t("prompts.preview.title")}</h3>
            {preview.data !== undefined && (
              <div className={`${MONO} flex items-center gap-3 text-xs text-muted`}>
                <span>{t("prompts.preview.chars", { count: preview.data.diagnostics.chars })}</span>
                <span>{t("prompts.preview.lines", { count: preview.data.diagnostics.lines })}</span>
              </div>
            )}
          </div>
          {preview.isPending && <p className="mt-3 text-meta text-muted">{t("prompts.preview.busy")}</p>}
          {preview.isError && (
            <div className="mt-3">
              <RefusalFace failure={preview.error} />
            </div>
          )}
          {preview.data !== undefined && (
            <div className="mt-3 space-y-3">
              <p className="flex items-center gap-2 text-meta text-muted">
                <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-success" />
                {t("prompts.preview.diagnostics")}
              </p>
              <div className="flex flex-wrap items-center gap-2" data-testid="preview-provenance">
                <span className="text-meta font-semibold text-muted">{t("prompts.preview.provenance")}:</span>
                {preview.data.variables.map((variable) => (
                  <span key={variable.name} className={`${MONO} rounded-[var(--radius-sm)] border border-border bg-panel px-2 py-0.5 text-xs text-foreground`}>
                    {variable.name}
                    <span className={`ms-1.5 rounded-[var(--radius-sm)] px-1 py-0.5 text-eyebrow font-medium ${variable.used ? "bg-panel text-primary" : "bg-panel text-muted"}`}>
                      {variable.used ? t("prompts.preview.used") : t("prompts.preview.unused")}
                    </span>
                  </span>
                ))}
              </div>
              {preview.data.diagnostics.contract_ok === false && (
                <p className="rounded-[var(--radius-sm)] border border-warning/50 bg-panel p-2.5 text-meta text-foreground" data-testid="preview-contract-fail" role="alert">
                  {t("prompts.preview.contractFail")}
                </p>
              )}
              {preview.data.diagnostics.contract_ok === true && (
                <p className="text-meta text-success">{t("prompts.preview.contractOk")}</p>
              )}
              {preview.data.diagnostics.contract_ok === null && (
                <p className="text-meta text-muted">{t("prompts.preview.contractNone")}</p>
              )}
              <div>
                <div className="mb-1 text-meta font-semibold text-muted">{t("prompts.preview.rendered")}</div>
                <pre data-testid="preview-rendered" className={`${MONO} whitespace-pre-wrap rounded-[var(--radius-sm)] border border-border bg-surface p-3 text-xs leading-relaxed text-foreground`}>
                  {preview.data.rendered}
                </pre>
              </div>
            </div>
          )}
        </div>
      )}

      {/* The diff panel: the saved tiers, asked from the endpoint. */}
      {diffOpen && (
        <div className="rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-card" data-testid="diff-panel">
          <h3 className="border-b border-border/60 pb-2 text-label font-semibold text-foreground">{t("prompts.editor.diff.title")}</h3>
          {diff.isPending && <p className="mt-3 text-meta text-muted">{t("prompts.loading")}</p>}
          {diff.data !== undefined && (
            <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="rounded-[var(--radius-sm)] border border-border bg-surface">
                <div className="border-b border-border bg-soft px-3 py-2 text-meta font-semibold text-foreground">
                  {t("prompts.editor.diff.bundled")}
                </div>
                <pre data-testid="diff-bundled" className={`${MONO} whitespace-pre-wrap p-3 text-xs leading-relaxed text-muted`}>
                  {diff.data.bundled_content}
                </pre>
              </div>
              <div className="rounded-[var(--radius-sm)] border border-border bg-surface">
                <div className="border-b border-border bg-soft px-3 py-2 text-meta font-semibold text-foreground">
                  {t("prompts.editor.diff.override")}
                </div>
                {diff.data.override_content === null ? (
                  <p className="p-3 text-meta text-muted">{t("prompts.editor.diff.none")}</p>
                ) : (
                  <pre data-testid="diff-override" className={`${MONO} whitespace-pre-wrap p-3 text-xs leading-relaxed text-foreground`}>
                    {diff.data.override_content}
                  </pre>
                )}
              </div>
            </div>
          )}
          <div className="mt-3 text-end">
            <button type="button" data-testid="diff-close" onClick={() => setDiffOpen(false)} className={TOOLBAR_BUTTON}>
              {t("prompts.editor.diff.close")}
            </button>
          </div>
        </div>
      )}

      {/* The revision history: every save of this scope, append-only. The
          panel stands below the diff; selecting two entries opens their
          comparison inline, and restoring asks before it writes. */}
      <div
        className="rounded-[var(--radius-control)] border border-border bg-panel p-5 shadow-card"
        data-testid="history-panel"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border/60 pb-2">
          <h3 className="flex items-baseline gap-2 text-label font-semibold text-foreground">
            {t("prompts.history.title")}
            {revisions.data !== undefined && (
              <span className="text-meta font-normal text-muted">
                {t("prompts.history.entries", { count: revisions.data.length })}
              </span>
            )}
          </h3>
          <button
            type="button"
            data-testid="history-toggle"
            aria-expanded={historyOpen}
            onClick={() => setHistoryOpen((open) => !open)}
            disabled={writePending}
            aria-label={t("prompts.history.title")}
            className={TOOLBAR_BUTTON}
          >
            <Icon name="unfoldMore" size={15} />
          </button>
        </div>

        {historyOpen && revisions.isPending && (
          <p className="mt-3 text-meta text-muted">{t("prompts.loading")}</p>
        )}
        {historyOpen && revisions.isError && (
          <div className="mt-3">
            <RefusalFace failure={revisions.error as WireError} />
          </div>
        )}
        {historyOpen && revisions.data !== undefined && revisions.data.length === 0 && (
          <p className="mt-3 text-meta text-muted" data-testid="history-empty">
            {t("prompts.history.empty")}
          </p>
        )}
        {historyOpen && revisions.data !== undefined && revisions.data.length > 0 && (
          <ul className="mt-1 divide-y divide-border/60">
            {revisions.data.map((row) => (
              <li
                key={row.id}
                data-testid="history-entry"
                className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5"
              >
                <span className="text-meta font-medium text-foreground">
                  {formatDate(row.created_at, { dateStyle: "medium", timeStyle: "short" })}
                </span>
                <span className="text-meta text-muted">{sourceLabel(row)}</span>
                {row.is_active && (
                  <span
                    data-testid="history-active-badge"
                    className="rounded-full border border-success/40 bg-panel px-2 py-0.5 text-eyebrow font-semibold text-success"
                  >
                    {t("prompts.history.active")}
                  </span>
                )}
                <span
                  className={`${MONO} rounded-[var(--radius-sm)] border border-border bg-surface px-1.5 py-0.5 text-xs text-muted`}
                >
                  #{row.content_hash.slice(0, 8)}
                </span>
                <span className="ms-auto flex items-center gap-2">
                  <button
                    type="button"
                    data-testid="history-compare-button"
                    aria-pressed={compareSelection.includes(row.id)}
                    onClick={() => toggleCompareSelection(row.id)}
                    disabled={writePending}
                    className={`${TOOLBAR_BUTTON} ${compareSelection.includes(row.id) ? "border-primary bg-soft text-primary" : ""}`}
                  >
                    {t("prompts.history.compare")}
                  </button>
                  <button
                    type="button"
                    id={`history-restore-${row.id}`}
                    data-testid="history-restore-button"
                    onClick={() => {
                      setRestoreFailure(null);
                      setPendingRestore(row);
                    }}
                    disabled={writePending || save.isPending || row.is_active}
                    className={TOOLBAR_BUTTON}
                  >
                    {t("prompts.history.restore")}
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}

        {historyOpen && compareSelection.length === 2 && (
          <div className="mt-3 border-t border-border/60 pt-3" data-testid="revision-compare-panel">
            <div className="flex items-center justify-between gap-2">
              <h4 className="text-meta font-semibold text-foreground">
                {t("prompts.history.compare.title")}
              </h4>
              <button
                type="button"
                data-testid="revision-compare-close"
                onClick={() => setCompareSelection([])}
                className={TOOLBAR_BUTTON}
              >
                {t("prompts.history.compare.close")}
              </button>
            </div>
            {compare.isPending && <p className="mt-3 text-meta text-muted">{t("prompts.loading")}</p>}
            {compare.data !== undefined && (
              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                <div className="rounded-[var(--radius-sm)] border border-border bg-surface">
                  <div className="border-b border-border bg-soft px-3 py-2 text-meta font-semibold text-foreground">
                    {formatDate(compare.data.first.created_at, { dateStyle: "medium", timeStyle: "short" })}
                    {" · "}
                    {sourceLabel(compare.data.first)}
                  </div>
                  <pre
                    data-testid="revision-compare-first"
                    className={`${MONO} whitespace-pre-wrap p-3 text-xs leading-relaxed text-foreground`}
                  >
                    {compare.data.first.content}
                  </pre>
                </div>
                <div className="rounded-[var(--radius-sm)] border border-border bg-surface">
                  <div className="border-b border-border bg-soft px-3 py-2 text-meta font-semibold text-foreground">
                    {formatDate(compare.data.second.created_at, { dateStyle: "medium", timeStyle: "short" })}
                    {" · "}
                    {sourceLabel(compare.data.second)}
                  </div>
                  <pre
                    data-testid="revision-compare-second"
                    className={`${MONO} whitespace-pre-wrap p-3 text-xs leading-relaxed text-foreground`}
                  >
                    {compare.data.second.content}
                  </pre>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {pendingRestore !== null && (
        <Dialog
          heading={
            <>
              <h2 id={restoreTitleId} className="text-body font-semibold text-foreground">
                {t("prompts.history.restore.title")}
              </h2>
              <p id={restoreBodyId} className="mt-1 text-meta leading-snug text-muted">
                {t("prompts.history.restore.body", {
                  date: formatDate(pendingRestore.created_at, { dateStyle: "medium", timeStyle: "short" }),
                })}
              </p>
              {/* The draft is in no history: a restore over unsaved edits
                  discards them, so the question says so before it is answered. */}
              {dirty && (
                <p
                  data-testid="history-restore-unsaved"
                  role="alert"
                  className="mt-2 rounded-[var(--radius-sm)] border border-warning/50 bg-panel p-2 text-meta leading-snug text-foreground"
                >
                  {t("prompts.history.restore.unsaved")}
                </p>
              )}
            </>
          }
          headingId={restoreTitleId}
          descriptionId={restoreBodyId}
          badge={
            <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-primary/30 bg-soft text-primary">
              <Icon name="historyEdu" size={17} />
            </span>
          }
          badgePlacement="leading"
          leadingColumnClassName=""
          headerClassName="flex items-start gap-3"
          panelClassName="w-full max-w-sm space-y-3 rounded-[var(--radius-control)] border border-border bg-panel p-4 shadow-overlay [overscroll-behavior:contain]"
          panelTestId="history-restore-confirm"
          showCloseButton={false}
          closeLabel={t("prompts.live.cancel")}
          role="alertdialog"
          scrimDismiss={false}
          openerId={`history-restore-${pendingRestore.id}`}
          onClose={() => setPendingRestore(null)}
          initialFocusRef={restoreCancelRef}
        >
          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              ref={restoreCancelRef}
              data-testid="history-restore-cancel"
              onClick={() => setPendingRestore(null)}
              className={`${TOOLBAR_BUTTON}`}
            >
              {t("prompts.live.cancel")}
            </button>
            <button
              type="button"
              data-testid="history-restore-go"
              onClick={runRestore}
              disabled={restore.isPending}
              className={`${PRIMARY_BUTTON} disabled:cursor-not-allowed disabled:opacity-50`}
            >
              {t("prompts.history.restore")}
            </button>
          </div>
        </Dialog>
      )}    </section>
  );
}


function ReasonTile({ title, body }: { title: string; body: string }) {
  return (
    <div className="rounded-[var(--radius-sm)] border border-border bg-panel p-2 text-xs">
      <span className="block font-semibold text-foreground">{title}</span>
      <span className="text-muted">{body}</span>
    </div>
  );
}
