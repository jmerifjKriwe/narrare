export type OutroCopy = {
  eyebrow: string;
  title: string;
  body: string;
  footer: string;
};

const COPY: Record<string, OutroCopy> = {
  de: {
    eyebrow: "Der Autor entscheidet.",
    title: "Aus Antworten wird Kanon.",
    body: "Der Assistent schlägt vor. Entität und Beziehung werden erst nach deiner Prüfung gespeichert.",
    footer: "Aufnahme mit deterministischem Modell-Stand-in",
  },
  en: {
    eyebrow: "The author decides.",
    title: "Answers become canon.",
    body: "The assistant proposes. The entity and relation are saved only after your review.",
    footer: "Recorded with a deterministic model stand-in",
  },
  fr: {
    eyebrow: "L'auteur décide.",
    title: "Les réponses deviennent le canon.",
    body: "L'assistant propose. L'entité et la relation ne sont enregistrées qu'après votre vérification.",
    footer: "Enregistrement avec un substitut de modèle déterministe",
  },
};

const INTRO_COPY: Record<string, string> = {
  de: "Narrare · Live-Produktdemo",
  en: "Narrare · Live product demo",
  fr: "Narrare · Démonstration du produit",
};

export function introCopy(locale: string): string {
  return INTRO_COPY[locale] ?? INTRO_COPY.en;
}

export function outroCopy(locale: string): OutroCopy {
  return COPY[locale] ?? COPY.en;
}

export function resolvedOutro(
  locale: string,
  outro: Pick<OutroCopy, "title" | "body"> | null,
): OutroCopy {
  const copy = outroCopy(locale);
  return {
    ...copy,
    title: outro?.title ?? copy.title,
    body: outro?.body ?? copy.body,
  };
}
