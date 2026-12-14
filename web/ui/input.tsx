import { forwardRef, useId, type ComponentPropsWithoutRef, type ReactNode, type Ref } from "react";

import { FOCUS } from "./card";

/**
 * The shared form field shell and Input (Task 4, D8): the primitive
 * enforces the form standard so no caller can repeat the GoalSetter
 * defect. `aria-describedby` always names the hint AND the error when
 * both stand, `aria-invalid` rides the error's presence, and the error
 * sits beside the field under it. The control is a render-prop child:
 * the shell hands it the wiring ({@link FieldWire}) and Input/Select
 * spread it — one wiring computation, two controls.
 */
export type FieldWire = {
  id: string;
  describedBy: string | undefined;
  invalid: boolean | "true" | "false" | "grammar" | "spelling" | undefined;
};

export function FieldShell({
  id: requestedId,
  label,
  hint,
  error,
  required = false,
  wrapperClassName,
  children,
}: {
  id?: string;
  label?: string;
  hint?: string;
  error?: string;
  required?: boolean;
  wrapperClassName?: string;
  children: (wire: FieldWire) => ReactNode;
}) {
  const generated = useId().replace(/:/g, "");
  const id = requestedId ?? generated;
  const hintId = hint !== undefined ? `${id}-hint` : undefined;
  const errorId = error !== undefined ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  return (
    <div className={wrapperClassName}>
      {label !== undefined && (
        <label htmlFor={id} className="mb-1.5 block text-label font-medium text-foreground">
          {label}
          {required && (
            <span aria-hidden="true" className="text-danger">
              {" *"}
            </span>
          )}
        </label>
      )}
      {children({ id, describedBy, invalid: error !== undefined ? true : undefined })}
      {hint !== undefined && (
        <p id={hintId} className="mt-1.5 text-meta leading-relaxed text-muted">
          {hint}
        </p>
      )}
      {error !== undefined && (
        <p id={errorId} role="alert" className="mt-1.5 text-meta font-medium leading-relaxed text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

// The shell always renders its wrapper div, so a field sitting in a flex
// row carries its layout (flex-1, width) on wrapperClassName, never on
// the control. The border colour is a ternary, not a second class
// appended after it: exactly one of border-border/border-danger stands,
// so the error face never depends on stylesheet order.
const CONTROL =
  "w-full rounded-[var(--radius-control)] border bg-surface-container-lowest px-3 text-body text-foreground transition-[border-color,box-shadow] placeholder:text-muted focus:border-focus disabled:cursor-not-allowed disabled:opacity-60";

/** The shared control face, exported for bespoke controls that cannot
 *  ride the Input element itself — eight consumers at Task 11
 *  (BookSettings' unit-suffixed target field, Task 6, is the origin
 *  case): they ride FieldShell for the wiring and this face for the
 *  look — one face, primitive-owned both ways. Height and border
 *  colour stay the caller's (the shell adds h-9 and the danger/border
 *  ternary). */
export const inputFace = CONTROL;

type InputBaseProps = {
  id?: string;
  label?: string;
  hint?: string;
  error?: string;
  wrapperClassName?: string;
};

/**
 * One control, two element types — a discriminated union, so a textarea
 * consumer's props (rows, its own onChange/ref) are type-checked as a
 * textarea's and an input-only attribute on the multiline path (or
 * rows on the single-line path) is a compile error, never a silent
 * mis-spread.
 */
export type InputProps = InputBaseProps &
  (
    | (Omit<ComponentPropsWithoutRef<"input">, "id" | "aria-describedby" | "aria-invalid" | "className"> & {
        multiline?: false;
        rows?: never;
        className?: string;
      })
    | (Omit<ComponentPropsWithoutRef<"textarea">, "id" | "aria-describedby" | "aria-invalid" | "className"> & {
        multiline: true;
        className?: string;
      })
  );

export const Input = forwardRef<HTMLInputElement | HTMLTextAreaElement, InputProps>(function Input(props, ref) {
  const { id, label, hint, error, required, wrapperClassName, className } = props;
  const face = `${CONTROL} ${error !== undefined ? "border-danger" : "border-border"} ${FOCUS} ${className ?? ""}`;
  const shell = (control: (wire: FieldWire) => ReactNode) => (
    <FieldShell
      {...(id !== undefined ? { id } : {})}
      {...(label !== undefined ? { label } : {})}
      {...(hint !== undefined ? { hint } : {})}
      {...(error !== undefined ? { error } : {})}
      {...(required !== undefined ? { required } : {})}
      {...(wrapperClassName !== undefined ? { wrapperClassName } : {})}
    >
      {control}
    </FieldShell>
  );
  if (props.multiline) {
    const { id: _id, label: _label, hint: _hint, error: _error, required: _required, wrapperClassName: _wrapper, multiline: _multiline, className: _className, ...area } = props;
    return shell((wire) => (
      <textarea
        ref={ref as Ref<HTMLTextAreaElement>}
        {...area}
        required={required}
        id={wire.id}
        aria-describedby={wire.describedBy}
        aria-invalid={wire.invalid}
        className={`${face} min-h-9 py-2`}
      />
    ));
  }
  const { id: _id, label: _label, hint: _hint, error: _error, required: _required, wrapperClassName: _wrapper, multiline: _multiline, className: _className, ...rest } = props;
  return shell((wire) => (
    <input
      ref={ref as Ref<HTMLInputElement>}
      {...rest}
      required={required}
      id={wire.id}
      aria-describedby={wire.describedBy}
      aria-invalid={wire.invalid}
      className={`${face} h-9`}
    />
  ));
});