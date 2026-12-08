/**
 * The wizard's secrets: a module-scope, in-memory store — never `WizardState`,
 * never the address, never sessionStorage or localStorage (spec §5.6: "keys
 * never touch the URL"; the build-fact amendment: the connection step and the
 * provisioning step are different routes, so the keys ride this store between
 * them). A reload empties it: the provisioning step then sends the user back
 * to `/setup/connection`, which re-asks for the keys and keeps every
 * non-secret answer from the address — "a reload asks for keys again, not
 * for the model", literally.
 *
 * The API surface is the four verbs the wizard needs: `set` (the key fields
 * write here as they are typed, and the step marks the connection ready when
 * its gate opens "Weiter"), `peek` (the probe request reads the key from
 * here, not from state), `take` (the provisioning step's read-and-clear
 * once the one POST committed — nothing of the secret outlives a successful
 * bind), and `reset` (empties the store without handing anything out). No
 * accessor ever persists, and no React state ever holds a value that passed
 * through here.
 */

export interface ConnectionSecrets {
  /** The language-model key as typed; absent until the field was touched. */
  llmKey?: string;
  /** The embedding endpoint key (Task 9's face), same rule. */
  embedKey?: string;
  /** True from the moment the step's gate let the user continue: the
   *  provisioning step may take the keys. „Ohne KI fortfahren" records
   *  `false` — there is nothing to take. */
  ready: boolean;
}

let store: ConnectionSecrets = { ready: false };

/** Merge a patch into the store. The key fields are the only sensitive
 *  members; `ready` rides the same module so one reset covers both. */
export function setSecrets(patch: Partial<Omit<ConnectionSecrets, "ready">> & { ready?: boolean }): void {
  store = { ...store, ...patch };
}

/** Read the store without clearing it — the probe's one read. The copy is
 *  deliberate: a caller may read the values but cannot mutate the store
 *  behind the module's back; writes go through `set` only. Never assign the
 *  answer into component state that outlives the request. */
export function peekSecrets(): ConnectionSecrets {
  return { ...store };
}

/** Read-and-clear: the provisioning step's verb. The one POST carried the
 *  keys, so the store empties behind the read — nothing left for a later
 *  route, a retry or a curious console. */
export function takeSecrets(): ConnectionSecrets {
  const taken = store;
  store = { ready: false };
  return taken;
}

/** Empty the store without handing anything out — the way back (the step
 *  re-entered, the wizard abandoned mid-way). */
export function resetSecrets(): void {
  store = { ready: false };
}
