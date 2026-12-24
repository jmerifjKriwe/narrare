// The shell seam over the generated operation registry. Screens look up a
// row by its typed ID; an untyped string that names no row throws instead of
// returning undefined, so a removed operation fails at the lookup.
import { operations, type Operation, type OperationId } from "./generated/operations";

export { operations, retiredOperations } from "./generated/operations";
export type { Operation, OperationId, RetiredOperation } from "./generated/operations";

const byId = new Map<string, Operation>(
  operations.map((operation) => [operation.id, operation] as const),
);

export function operationById(id: OperationId): Operation {
  const operation = byId.get(id);
  if (operation === undefined) {
    throw new Error(`Unknown operation: ${id}`);
  }
  return operation;
}
