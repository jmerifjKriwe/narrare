import { useEffect, useState, useSyncExternalStore } from "react";
import { activeLocale } from "@shell/lib/locale";
import { probeDraftStorage } from "./draftStore";

const scope = "/recovery/";
/** A cleanup reports only its refusal: a `false` is a failed operation; any other
 *  outcome — a void or a true — is a pass. */
const failed = new Set<() => Promise<unknown>>();
const changes = new EventTarget();

export function queueCleanup(operation: () => Promise<unknown>) {
  void operation().catch(() => false).then(ok => {
    if (ok === false) failed.add(operation);
    else failed.delete(operation);
    changes.dispatchEvent(new Event("cleanup"));
  });
}

function subscribe(listener: () => void) {
  changes.addEventListener("cleanup", listener);
  return () => changes.removeEventListener("cleanup", listener);
}

export function useCleanup() {
  const count = useSyncExternalStore(subscribe, () => failed.size);
  return count ? () => failed.forEach(queueCleanup) : null;
}

// A registration alone cannot prove a cold reader boot.
export async function prepareRecoveryReader(): Promise<boolean> {
  if (!("serviceWorker" in navigator)) return false;
  try {
    const registration = await navigator.serviceWorker.register(`${scope}recovery-worker.js`, {scope});
    const worker = registration.active ?? registration.installing ?? registration.waiting;
    if (!worker) return false;
    if (worker.state !== "activated") {
      await new Promise<void>((resolve, reject) => {
        const timeout = setTimeout(reject, 8000);
        worker.addEventListener("statechange", () => {
          if (worker.state === "activated") {
            clearTimeout(timeout);
            resolve();
          }
        });
      });
    }
    localStorage.setItem("writing-reader-language", activeLocale());
    return await new Promise<boolean>(resolve => {
      const frame = document.createElement("iframe");
      frame.hidden = true;
      frame.src = scope;
      const timer = setTimeout(() => finish(false), 8000);
      function finish(ok: boolean) {
        clearTimeout(timer);
        window.removeEventListener("message", receive);
        frame.remove();
        resolve(ok);
      }
      function receive(event: MessageEvent) {
        if (event.origin === location.origin && event.source === frame.contentWindow) {
          finish(event.data === "reader-ready");
        }
      }
      window.addEventListener("message", receive);
      document.body.append(frame);
    });
  } catch {
    return false;
  }
}

export function useReader(online: boolean) {
  const [ready, setReady] = useState<boolean | null>(null);
  useEffect(() => {
    if (!online) return;
    let retired = false;
    const timeout = setTimeout(() => setReady(false), 10000);
    async function check() {
      // The readiness the strip reads is the prepared truth alone. A
      // switched-off policy is not a broken address: the reader's own
      // switch turned it off, localStatus names that choice, and the
      // limit line must not advise HTTPS over it.
      if (!retired) {
        setReady((await prepareRecoveryReader()) && (await probeDraftStorage()));
      }
    }
    function refresh() {
      void check().catch(() => { if (!retired) setReady(false); }).finally(() => clearTimeout(timeout));
    }
    function policy(event: StorageEvent) {
      if (event.key === "writing-policy") refresh();
    }
    refresh();
    window.addEventListener("storage", policy);
    window.addEventListener("online", refresh);
    return () => {
      retired = true;
      clearTimeout(timeout);
      window.removeEventListener("storage", policy);
      window.removeEventListener("online", refresh);
    };
  }, [online]);
  return ready;
}
