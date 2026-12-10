---
topic: prompt-validation
title: Validating Prompts Preview and Live Test
surfaces: [help-centre, prompts-validation, prompts-live-test]
order: 30
---

## Validating Prompts: Preview and Live Test

Before an override is saved it is checked, and the editor gives you two ways to see what it does. Both live under **Prompt validation tools**.

### Tool 1: preview (provider-free)

**Rendering …** produces the **Rendered sample text** locally — "Diagnostics: rendered provider-free. No API call, no data transfer." The preview reports its **String length: {count} characters** and **Variable provenance**: which variables were **used** and which **unused**, so dead variables do not hide in a directive. The contract line answers **Contract: fulfilled**, or names the violation: "Contract violated: the rendered text would not pass this key's save check — saving would be refused." Keys without a contract say so.

### Live test (with provider)

**Live test (with provider)** runs the draft — or the **Saved effective** text, as the **Context:** source says — against the real model and streams the **Test answer (streaming)** into view. **Cancel** stops a running stream; **Answer received** closes a finished one. A cooldown may apply between runs (**Cooldown: {count} seconds**). Failures name their cause: the draft did not pass the save check, the key store did not deliver the provider's key, the stream broke off, or the stored corpus is indexed at a different embedding width for context-fed prompts.

### Possible grounds for refusal

Saving is refused, with the reason named, for: an **Unknown variable** (identifiers outside the declared legend), a **Jinja syntax error** (unclosed tags such as `{% if %}` without `{% endif %}`), an **Include cycle** (circular references through macro calls, includes without a source, or nesting deeper than allowed), a **Missing required marker** the contract demands, a **Forbidden expression**, or a **Budget** overrun. The refusal face ("Save refused: {reason}") points at the place — near a line, at a variable's name, at the include in question — so the fix starts where the problem is.
