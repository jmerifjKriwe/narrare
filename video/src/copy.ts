export type OutroCopy = {
  eyebrow: string;
  title: string;
  footer: string;
};

const COPY: Record<string, OutroCopy> = {
  de: {
    eyebrow: "Der Autor entscheidet.",
    title: "Aus Antworten wird Kanon.",
    footer: "Aufnahme mit deterministischem Modell-Stand-in",
  },
  en: {
    eyebrow: "The author decides.",
    title: "Answers become canon.",
    footer: "Recorded with a deterministic model stand-in",
  },
  fr: {
    eyebrow: "L'auteur décide.",
    title: "Les réponses deviennent canon.",
    footer: "Enregistrement avec un substitut de modèle déterministe",
  },
};

export const INTRO_COPY_LINES: Record<string, string> = {
  de: "Narrare · Lokales, KI-gestütztes Schreiben",
  en: "Narrare · Local-first, AI-assisted writing",
  fr: "Narrare · Écriture locale assistée par IA",
};

export function introCopy(locale: string): string {
  const line = INTRO_COPY_LINES[locale] ?? INTRO_COPY_LINES.en;
  if (line === undefined) {
    throw new Error("Missing intro copy: en");
  }
  return line;
}

export function outroCopy(locale: string): OutroCopy {
  const copy = COPY[locale] ?? COPY.en;
  if (copy === undefined) {
    throw new Error("Missing outro copy: en");
  }
  return copy;
}

export function resolvedOutro(
  locale: string,
  outro: Pick<OutroCopy, "title"> | null,
): OutroCopy {
  const copy = outroCopy(locale);
  return {
    ...copy,
    title: outro?.title ?? copy.title,
  };
}
