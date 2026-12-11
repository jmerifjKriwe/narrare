---
topic: entity-interview
title: Creating an Entity by Interview
surfaces: [help-centre, knowledge-interview]
order: 40
---

## Creating an Entity by Interview

The interview is the guided way to create an entity (**New entity** on the lore graph, or the dossiers' **New dossier** flow). The assistant asks questions that fit the type you pick, and its proposals gather into the dossier.

### Starting

- **What would you like to create?** — choose the type first: Character, Location, Object, Event, Faction, System, Timeline or Generic. The assistant warns that you cannot change the type afterwards, so pick it deliberately. **Create by hand** skips the interview and opens the plain form instead.
- The opening question fits the type ("Who would you like to create? Tell me the name and say in one sentence who this character is."). **Start interview** begins the conversation. Open interviews resume from the **Interviews** list — **Open** and **Ended** groups with **Continue** and **View**.

### Answering and proposals

- Answer in the composer (**Answer ...**; **Enter sends, Shift + Enter adds a new line**). **No idea** is a legitimate answer.
- Each answer arrives with a **Proposal** card: name, description, aliases, tags and relations, marked **suggested**. **Use it** accepts a field, **Change** edits it, **Discard** drops it. **Suggest everything** fills what is still missing.
- **Save as entity** writes the dossier once you are satisfied. **End interview** closes the session; the conversation stays readable afterwards ("This interview has ended").

### When an answer fails

Your text is never lost: it stays in the input field, and the failure is named — the answer could not be parsed, the answer did not arrive, no model is configured for the interview, or the suggestion changed in the meantime (look at the current suggestion). **Try again** resends it. The doors to **Open AI rules** and **Open prompt editor** are there when the interview's own prompt or model needs attention.
