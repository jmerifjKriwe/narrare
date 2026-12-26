import { useEffect, useRef, useState } from "react";

import { client, type Preset } from "@shell/lib/api/client";
import { useProviderFailureText } from "@shell/lib/api/providerFailure";
import { useTranslation, type MessageKey } from "@shell/lib/i18n";
import { catalogs } from "@shell/lib/generated/catalogs";
import { Icon } from "@shell/ui/icons";
import { Button } from "@shell/ui/button";
import { Input } from "@shell/ui/input";
import { Select } from "@shell/ui/select";

import { peekSecrets, setSecrets } from "../../connectionSecrets";
import {
  CUSTOM_PRESET,
  LLM_KINDS,
  type LlmKind,
  type WizardPatch,
  type WizardState,
} from "../../wizardState";

/**
 * The connection step's language-model face (spec §5.6, boards 1, 5 and 6 of
 * the `narrare-connection-step` round): the provider select filled from
 * `GET /api/settings/presets` — nine presets plus the own entry
 * „Benutzerdefiniert" (owner decision 2026-12-07, D4; the boards' list is
 * draft data) —, the base URL, the typed model (never discovered: discovery
 * needs a stored provider and no user exists before provisioning), and the
 * key field whose value lives only in `connectionSecrets.ts`. "Verbindung
 * prüfen" posts `POST /api/settings/providers/probe` — by value, nothing
 * stored — and the strip below the form speaks the boards' three states:
 * the probe button, the green line with the latency, the red box with
 * „Erneut prüfen".
 *
 * Every answer except the key rides the wizard's address through `update`;
 * a green check is voided the moment any of its inputs moves — the URL, the
 * model, the preset or the key — so the gate can never stand on a stale
 * probe. The green verdict reports upward through `onGreen`; the step's
 * "Weiter" gate ANDs it with the embedding face's.
 */

/** Task 10 (D8): the fields ride the shared Input/Select primitives and
 *  the probe doors the shared Button — the local INPUT/SECONDARY faces
 *  are retired, so the wizard's endpoint form enforces the same
 *  hint-and-error wiring as every migrated form. */

/** The presets' note key rides the wire as a string; the catalog's own key
 *  union is the gate — a note the catalogs do not carry renders as nothing
 *  rather than as a broken lookup (the settings form's rule). */
function isCatalogKey(key: string): key is MessageKey {
  return key in catalogs.en;
}

/** A probe's answer: nothing, running, green with its latency — or red. A
 *  red answer knows which kind it is: `refused` means the gate refused the
 *  values and the endpoint was never contacted (the sentence names the
 *  remedy), a plain failure means the check ran and the endpoint's own
 *  sentence — or the unreachable-endpoint wording — names the fault. */
type Probe =
  | { status: "idle" }
  | { status: "probing" }
  | { status: "ok"; ms: number }
  | { status: "failed"; error: string | null; refused: boolean };

const IDLE: Probe = { status: "idle" };

/** The wizard's kind vocabulary (wizardState's `LLM_KINDS`, the kernel's
 *  closed list minus the fake) — the kinds the step's answers and the POST
 *  carry. */
function isLlmKind(value: string): value is LlmKind {
  return (LLM_KINDS as readonly string[]).includes(value);
}

/** A preset the wizard can answer with: the wire's row, its kind inside the
 *  vocabulary. A preset outside it is dropped from the select — structurally,
 *  not by a cast that silently trusted the wire's kinds. A list whose every
 *  entry falls outside degrades to the own entry (the failed read's path). */
type KnownPreset = Preset & { kind: LlmKind };

function knownPresets(data: Preset[]): KnownPreset[] {
  return data.filter((entry): entry is KnownPreset => isLlmKind(entry.kind));
}

export function LlmFace({
  state,
  update,
  onGreen,
}: {
  state: WizardState;
  update: (patch: WizardPatch) => void;
  /** The step's gate listens here: true only while the last probe stands. */
  onGreen: (green: boolean) => void;
}) {
  const t = useTranslation();
  const failureText = useProviderFailureText();
  const [presets, setPresets] = useState<KnownPreset[] | null>(null);
  const [presetsFailed, setPresetsFailed] = useState(false);
  const [probe, setProbe] = useState<Probe>(IDLE);
  const mountedRef = useRef(true);
  const probeSeq = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // The presets read: the one GET the face needs. No user rows sit behind it
  // (settings/router.py), so it answers on a pre-setup instance. A failed
  // read degrades honestly to the own entry — „Benutzerdefiniert" works
  // without the list; the fields stay typeable.
  useEffect(() => {
    let gone = false;
    client
      .GET("/api/settings/presets")
      .then(({ data, response }) => {
        if (gone) return;
        if (response.ok && data && data.length > 0) {
          const known = knownPresets(data);
          if (known.length > 0) setPresets(known);
          else setPresetsFailed(true);
        } else setPresetsFailed(true);
      })
      .catch(() => {
        if (!gone) setPresetsFailed(true);
      });
    return () => {
      gone = true;
    };
  }, []);

  // The address holds no default provider: once the presets stand, the first
  // one is materialized into it (the canon-default pattern) — a refresh lands
  // on the selection the select shows. A failed read materializes the own
  // entry instead. The arrival ref keeps StrictMode's double effect to one
  // write.
  const arrivalRef = useRef(false);
  useEffect(() => {
    if (arrivalRef.current || state.preset !== null) return;
    const first = presets?.[0];
    if (first === undefined && !presetsFailed) return;
    arrivalRef.current = true;
    if (first !== undefined) {
      // The preset is a form filler: kind, URL and its suggested model ride
      // along, and everything stays editable (kernel/llm/presets.py).
      update({
        preset: first.id,
        llmKind: first.kind,
        llmUrl: first.base_url,
        llmModel: first.model,
      });
    } else {
      update({ preset: CUSTOM_PRESET, llmKind: "openai-chat", llmUrl: "", llmModel: "" });
    }
  }, [presets, presetsFailed, state.preset, update]);

  const custom = state.preset === CUSTOM_PRESET;
  const chosen = presets?.find((entry) => entry.id === state.preset) ?? null;
  /** The chosen preset's terms note, when the catalog carries its key —
   *  the Select's hint slot, so the field names it by describedby (D8);
   *  before Task 10 it stood outside the label as a bare span. */
  const presetNote =
    chosen !== null && chosen.note_key !== null && isCatalogKey(chosen.note_key)
      ? t(chosen.note_key)
      : undefined;

  /** The kind the probe carries: a preset names its own, the own entry is an
   *  OpenAI-compatible endpoint — the settings form's rule, the kernel's
   *  closed vocabulary (`PROVIDER_KINDS` minus the development fake). */
  function currentKind(): LlmKind {
    if (custom) return "openai-chat";
    if (chosen !== null) return chosen.kind;
    return state.llmKind ?? "openai-chat";
  }

  /** A green verdict covers exactly the inputs it probed; any move re-arms
   *  the strip and closes the gate's LLM half. */
  function clearProbe() {
    probeSeq.current += 1;
    setProbe((current) => (current.status === "idle" ? current : IDLE));
    onGreen(false);
  }

  /** The key field's only destination. The DOM holds the typing, the store
   *  holds the value; no React state, no address, no storage. */
  function writeKey(value: string) {
    setSecrets({ llmKey: value === "" ? undefined : value });
    clearProbe();
  }

  const canProbe = state.llmUrl.trim() !== "" && state.llmModel.trim() !== "";

  /** The by-value probe. The request reads the key from the store, never
   *  from state; the answer's truth is the endpoint's own — a 200 carries a
   *  red verdict as data, a refusal and a dead line both land on the red
   *  box. A late answer to an abandoned check is dropped. */
  async function runProbe() {
    const at = ++probeSeq.current;
    setProbe({ status: "probing" });
    const key = peekSecrets().llmKey;
    try {
      const { data, response } = await client.POST("/api/settings/providers/probe", {
        body: {
          kind: currentKind(),
          base_url: state.llmUrl.trim() === "" ? null : state.llmUrl.trim(),
          model: state.llmModel.trim(),
          // Under exactOptionalPropertyTypes an unset key omits the key
          // instead of carrying undefined into the probe body — absent is
          // the wire's own meaning of "no key sent".
          ...(key !== undefined && key !== "" ? { api_key: key } : {}),
        },
      });
      if (!mountedRef.current || probeSeq.current !== at) return;
      if (response.ok && data?.ok === true) {
        setProbe({ status: "ok", ms: data.latency_ms });
        onGreen(true);
        return;
      }
      if (response.ok && data) {
        // The check ran; the endpoint's own answer is the failure.
        setProbe({ status: "failed", error: data.error, refused: false });
        onGreen(false);
        return;
      }
      // The designed refusal is the gate's 422: the values were incomplete
      // or contradictory and the endpoint was never contacted. Any other
      // non-200 is a server fault — the boards' failure sentence is the
      // honest fallback, it warrants no remedy clause.
      setProbe({ status: "failed", error: null, refused: response.status === 422 });
      onGreen(false);
    } catch {
      if (!mountedRef.current || probeSeq.current !== at) return;
      setProbe({ status: "failed", error: null, refused: false });
      onGreen(false);
    }
  }

  return (
    // The boards' card: the four fields in a two-column grid, the probe
    // strip below the rule.
    <section
      aria-labelledby="connection-llm-title"
      className="rounded-[var(--radius-surface)] border border-border bg-card p-6 shadow-card"
    >
      <div className="mb-4">
        <h2
          id="connection-llm-title"
          className="text-title font-semibold tracking-tight text-foreground"
        >
          {t("setup.connection.llm.title")}
        </h2>
        <p className="mt-0.5 text-body text-muted">{t("setup.connection.llm.body")}</p>
      </div>

      <div className="mb-6 grid grid-cols-1 gap-x-6 gap-y-4 md:grid-cols-2">
        <div className="space-y-1">
          <Select
            id="llm-provider"
            label={t("setup.connection.llm.provider")}
            {...(presetNote !== undefined ? { hint: presetNote } : {})}
            value={state.preset ?? ""}
            disabled={presets === null && !presetsFailed}
            options={[
              ...(presets ?? []).map((preset) => ({ value: preset.id, label: preset.label })),
              { value: CUSTOM_PRESET, label: t("setup.connection.llm.custom") },
            ]}
            onChange={(next) => {
              clearProbe();
              if (next === CUSTOM_PRESET) {
                update({ preset: CUSTOM_PRESET, llmKind: "openai-chat", llmUrl: "", llmModel: "" });
                return;
              }
              const preset = presets?.find((entry) => entry.id === next);
              if (preset === undefined) return;
              update({
                preset: preset.id,
                llmKind: preset.kind,
                llmUrl: preset.base_url,
                llmModel: preset.model,
              });
            }}
          />
          {/* The Coding Plan's terms note rides the Select's hint slot
              (presets.py's note_key), the settings form's honesty mark —
              describedby names it while it stands (D8). */}
          {/* The presets read failed: the app's usual notice, not silence —
              the own entry works meanwhile. */}
          {presetsFailed && (
            <span
              role="alert"
              className="block rounded-[var(--radius-sm)] border border-danger/40 bg-panel px-3 py-2 text-meta text-danger"
            >
              {t("setup.connection.llm.presetsUnavailable")}
            </span>
          )}
        </div>

        <Input
          id="llm-base-url"
          label={t("setup.connection.llm.baseUrl")}
          type="text"
          value={state.llmUrl}
          onChange={(event) => {
            clearProbe();
            update({ llmUrl: event.target.value });
          }}
          className="font-mono"
        />

        <Input
          id="llm-api-key"
          label={t("setup.connection.llm.apiKey")}
          type="password"
          autoComplete="off"
          placeholder={t("setup.connection.llm.keyPlaceholder")}
          onChange={(event) => writeKey(event.target.value)}
        />

        <Input
          id="llm-model"
          label={t("setup.connection.llm.model")}
          type="text"
          value={state.llmModel}
          placeholder={t("setup.connection.llm.modelPlaceholder")}
          onChange={(event) => {
            clearProbe();
            update({ llmModel: event.target.value });
          }}
        />
      </div>

      {/* The probe strip — the boards' three states. */}
      <div className="flex items-center border-t border-rule pt-4">
        {/* Task 7 (§3(a)): the probe door rides the shared Button busy —
            secondary md (36px row, delta 0) as bespoke, gating unchanged;
            the spark leads both faces, the spinner leads while busy. */}
        {probe.status === "failed" ? (
          <div className="flex w-full flex-col gap-3 rounded-[var(--radius-surface)] border border-danger/35 bg-danger/10 px-3.5 py-2.5 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-2.5 text-danger sm:items-center">
              <span className="mt-0.5 shrink-0 sm:mt-0">
                <Icon name="warning" size={18} />
              </span>
              <span className="flex flex-col gap-0.5">
                <span className="text-label text-danger">
                  {probe.refused
                    ? t("setup.connection.llm.refused")
                    : t("setup.connection.llm.failed")}
                </span>
                {!probe.refused && probe.error !== null && probe.error !== "" && (
                  // The bounded failure category in the reader's language —
                  // the kernel's safe English sentence never reaches the
                  // face raw. Full danger ink: the hierarchy is the size.
                  <span className="text-meta text-danger">{failureText(probe.error)}</span>
                )}
              </span>
            </div>
            <Button variant="secondary" size="md" className="shrink-0" onClick={() => void runProbe()}>
              {t("setup.connection.llm.retry")}
            </Button>
          </div>
        ) : probe.status === "ok" ? (
          <p className="flex items-center gap-1.5 text-meta font-medium text-success tabular-nums">
            <Icon name="checkCircle" size={16} />
            <span>{t("setup.connection.llm.ok", { ms: probe.ms })}</span>
          </p>
        ) : (
          <Button
            variant="secondary"
            size="md"
            busy={probe.status === "probing"}
            busyLabel={
              <>
                <span className="text-primary">
                  <Icon name="spark" size={16} />
                </span>
                <span>{t("setup.connection.llm.probing")}</span>
              </>
            }
            onClick={() => void runProbe()}
            disabled={!canProbe || probe.status === "probing"}
          >
            <span className="text-primary">
              <Icon name="spark" size={16} />
            </span>
            <span>{t("setup.connection.llm.probe")}</span>
          </Button>
        )}
      </div>
    </section>
  );
}
