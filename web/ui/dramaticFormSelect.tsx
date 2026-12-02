/**
 * The dramatic-form select both settings surfaces grew a copy of (#1161):
 * the honest empty option, one option per canonical form, and — when the
 * stored answer is outside that vocabulary — the custom value as its own
 * option, so the writer can see and clear it instead of reading it as
 * "no form". The chevron is the shell's own, the pointer-events-none
 * overlay the rest of the app's selects draw.
 *
 * Presentational on purpose: the "none" and custom sentences are the
 * caller's catalog, so the shell carries no i18n hook and each surface
 * keeps its own words (rule 1: no cross-capability import).
 */
import { Icon } from "./icons";

/** One selectable form — an id the backend binds and its translated label. */
export type DramaticFormOption = { id: string; label: string };

export function DramaticFormSelect({
  id,
  name,
  value,
  options,
  noneLabel,
  customLabel,
  onChange,
  disabled = false,
  inputClassName,
  wrapperClassName,
}: {
  id: string;
  /** The form field's name; the select is presentational otherwise. */
  name?: string;
  value: string | null;
  /** The canonical forms, in the order they should appear. */
  options: readonly DramaticFormOption[];
  noneLabel: string;
  /** The sentence for a stored value outside `options`. */
  customLabel: (form: string) => string;
  onChange: (value: string | null) => void;
  disabled?: boolean;
  /** The caller's input face; the select adds its own appearance/chevron gap. */
  inputClassName: string;
  /** Extra wrapper classes; the positioning context is always the shell's. */
  wrapperClassName?: string;
}) {
  const custom =
    value !== null && value !== "" && !options.some((entry) => entry.id === value) ? value : null;

  return (
    <div className={`relative${wrapperClassName ? ` ${wrapperClassName}` : ""}`}>
      <select
        id={id}
        name={name}
        value={value ?? ""}
        onChange={(event) => onChange(event.target.value === "" ? null : event.target.value)}
        disabled={disabled}
        className={`${inputClassName} appearance-none pr-8`}
      >
        <option value="">{noneLabel}</option>
        {options.map((entry) => (
          <option key={entry.id} value={entry.id}>
            {entry.label}
          </option>
        ))}
        {custom !== null && <option value={custom}>{customLabel(custom)}</option>}
      </select>
      <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-muted">
        <Icon name="selectChevron" size={14} />
      </span>
    </div>
  );
}
