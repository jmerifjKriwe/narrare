/**
 * fake-indexeddb, re-exported for capability tests: a capability web
 * folder cannot resolve web/node_modules bare imports, and the @shell alias
 * is the one bridge there. This is the package itself, not a double.
 */
export { IDBFactory } from "fake-indexeddb";
