import { forwardRef } from "react";

import { FOCUS } from "./card";
import { FieldShell } from "./input";
import { Icon } from "./icons";

/**
 * The generic Select (Task 4, D6/D8): the dramaticFormSelect precedent
 * generalised — the honest empty option, the pointer-events-none chevron,
 * and the FieldShell wiring (label, hint-and-error describedby,
 * aria-invalid) the Input enforces. Presentational: the empty option's
 * sentence is the caller's, in the caller's catalog.
 */
export type SelectOption = { value: string; label: string; disabled?: boolean };

export type SelectProps = {
  id?: string;
  label?: string;
  hint?: string;
  error?: string;
  required?: boolean;
  wrapperClassName?: string;
  name?: string;
  value: string;
  options: readonly SelectOption[];
  /** The honest empty choice's label; no empty option without it. */
  noneLabel?: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  className?: string;
};

export const Select = forwardRef<HTMLSelectElement, SelectProps>(function Select(
  {
    id,
    label,
    hint,
    error,
    required = false,
    wrapperClassName,
    name,
    value,
    options,
    noneLabel,
    onChange,
    disabled = false,
    className,
  },
  ref,
) {
  return (
    <FieldShell
      {...(id !== undefined ? { id } : {})}
      {...(label !== undefined ? { label } : {})}
      {...(hint !== undefined ? { hint } : {})}
      {...(error !== undefined ? { error } : {})}
      required={required}
      {...(wrapperClassName !== undefined ? { wrapperClassName } : {})}
    >
      {(wire) => (
        <span className="relative block">
          <select
            ref={ref}
            id={wire.id}
            name={name}
            value={value}
            required={required}
            disabled={disabled}
            aria-describedby={wire.describedBy}
            aria-invalid={wire.invalid}
            onChange={(event) => onChange(event.target.value)}
            className={`h-9 w-full appearance-none rounded-[var(--radius-control)] border bg-surface-container-lowest pl-3 pr-8 text-body text-foreground transition-[border-color,box-shadow] focus:border-focus disabled:cursor-not-allowed disabled:opacity-60 ${error !== undefined ? "border-danger" : "border-border"} ${FOCUS} ${className ?? ""}`}
          >
            {noneLabel !== undefined && <option value="">{noneLabel}</option>}
            {options.map((option) => (
              <option key={option.value} value={option.value} disabled={option.disabled}>
                {option.label}
              </option>
            ))}
          </select>
          <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-muted">
            <Icon name="selectChevron" size={14} />
          </span>
        </span>
      )}
    </FieldShell>
  );
});