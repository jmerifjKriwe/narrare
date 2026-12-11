---
topic: models
title: Registered Language Models
surfaces: [help-centre, settings-models]
order: 30
---

## Registered Language Models

Section **2. Registered language models** of AI rules lists the models themselves. "Models are coupled to providers. Exactly one model acts as the atelier default." The catalog snapshot is dated ("Model catalog: as of {date}").

### Registering a model

**Register model** needs a **Provider** and a **Model id** ("The first model becomes the atelier default") plus an optional display name: "A model names a provider and the model id the provider knows it by." Without a provider the form refuses — "Create a provider first — models hang off a provider." **Fetch from provider** asks the endpoint for its model ids instead (**Asking the endpoint …**); click one to take it over. An endpoint that lists none says so.

### Testing and default

- **Test connection** runs the audit task against the model: **Test passed · {ms} ms**, or the failure with its code (**Last test failed ({code})**). Test results and errors are shown on the model card itself.
- **Make default** promotes a model; the badge **Default** and the "via {provider}" line keep the coupling visible. Cards also say whether a model is **Bound to: {n} tasks** or **No task bound**, and whether it is **Listed in the model catalog**.

### Removing a model

**Remove model?** warns that “{name}” is deleted and that tasks which used it fall back down the cascade (see Cascaded Model Assignment by Task). With no model registered yet, the section invites you to register one — AI features need it.
