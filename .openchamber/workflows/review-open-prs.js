export const meta = {
  name: 'review-open-prs',
  description: 'Reviewt jeden offenen Pull Request: liest den Diff, listet Bugs und fehlende Tests und liefert eine Tabelle mit Urteil und Zusammenfassung.',
  phases: ['Sammeln', 'Prüfen']
};

phase('Sammeln');
log('Offene Pull Requests werden gesammelt...');

const prList = await agent(
  `Du arbeitest im Repository /home/kiesow/projects/narrare (GitHub: jmerifjKriwe/narrare, Remote-Name: narrare).

Aufgabe: Liste alle offenen Pull Requests dieses Repositories.

Führe genau diesen Befehl aus:
gh pr list --repo jmerifjKriwe/narrare --state open --limit 100 --json number,title,url,headRefName,baseRefName,body

Gib das Ergebnis als JSON zurück (Schema wird vorgegeben). Wenn es keine offenen PRs gibt, gib eine leere Liste zurück. Erfinde nichts.`,
  {
    id: 'list-prs',
    label: 'Offene PRs sammeln',
    phase: 'Sammeln',
    model: 'opencode/hy4-flash-free',
    schema: {
      type: 'object',
      properties: {
        prs: {
          type: 'array',
          items: {
            type: 'object',
            properties: {
              number: { type: 'integer' },
              title: { type: 'string' },
              url: { type: 'string' },
              headRefName: { type: 'string' },
              baseRefName: { type: 'string' },
              body: { type: 'string' }
            },
            required: ['number', 'title', 'url']
          }
        }
      },
      required: ['prs']
    }
  }
);

const prs = (prList && prList.prs) ? prList.prs : [];
log(`${prs.length} offene PR(s) gefunden.`);

if (prs.length === 0) {
  return 'Keine offenen Pull Requests gefunden.';
}

phase('Prüfen');
log('PRs werden geprüft...');

const reviews = await parallel(
  prs.map((pr) => () => agent(
    `Du bist ein strenger Code-Reviewer für das Repository /home/kiesow/projects/narrare (GitHub: jmerifjKriwe/narrare).

Projektkontext:
- Python 3.14, FastAPI, SQLAlchemy async, PostgreSQL + pgvector (Backend unter app/)
- Vite + React + TanStack Router + TipTap + Tailwind (Frontend unter web/)
- Tests: Backend unter app/capabilities/*/tests/ und app/kernel/tests/, Frontend unter web/, E2E unter docs/../? (siehe tests); Testbefehle: just test-file <path>, just test-frontend
- Architektur: capability-orientiert (app/capabilities/<name>/ mit api.py, service.py, repository.py, models.py, schemas.py, tests/)

Aufgabe: Reviewe Pull Request #${pr.number} "${pr.title}".
Branch: ${pr.headRefName || '?'} -> ${pr.baseRefName || 'main'}
URL: ${pr.url}

Vorgehen:
1. Lies den Diff mit: gh pr diff ${pr.number} --repo jmerifjKriwe/narrare
2. Lies bei Bedarf betroffene Dateien für Kontext (nur so viel wie nötig).
3. Prüfe gezielt auf:
   - Bugs (falsche Logik, fehlende Fehlerbehandlung, Race Conditions, falsche Typen, Security-Probleme, kaputte API-Verträge, Regressionen)
   - Fehlende Tests (welches geänderte Verhalten ist nicht durch einen Test abgesichert? nenne konkrete Fälle)
4. Bewerte den PR:
   - "approve": keine klaren Bugs, Tests angemessen
   - "needs-work": Bugs oder wichtige fehlende Tests vorhanden, aber behebbar
   - "blocker": schwerwiegender Bug / Datenverlust / Sicherheitsproblem

Regeln:
- Nenne nur konkrete, belegbare Punkte (mit Datei/Hinweis im Text), keine Spekulation.
- Wenn nichts fehlt, gib eine leere Liste zurück.
- "summary" ist 1-3 Sätze auf Deutsch, knapp und sachlich.

Gib das Ergebnis als JSON gemäß Schema zurück.`,
    {
      id: `review-pr-${pr.number}`,
      label: `PR #${pr.number} prüfen`,
      phase: 'Prüfen',
      model: 'opencode-go/deepseek-v4.1-flash',
      schema: {
        type: 'object',
        properties: {
          number: { type: 'integer' },
          title: { type: 'string' },
          verdict: { type: 'string', enum: ['approve', 'needs-work', 'blocker'] },
          bugs: { type: 'array', items: { type: 'string' } },
          missing_tests: { type: 'array', items: { type: 'string' } },
          summary: { type: 'string' }
        },
        required: ['number', 'title', 'verdict', 'bugs', 'missing_tests', 'summary']
      }
    }
  ))
);

const rows = prs.map((pr, i) => {
  const r = reviews[i];
  if (!r) {
    return {
      number: pr.number,
      title: pr.title,
      verdict: 'error',
      bugs: [],
      missing_tests: [],
      summary: 'Review fehlgeschlagen (kein Ergebnis).'
    };
  }
  return {
    number: r.number ?? pr.number,
    title: r.title ?? pr.title,
    verdict: r.verdict ?? 'needs-work',
    bugs: Array.isArray(r.bugs) ? r.bugs : [],
    missing_tests: Array.isArray(r.missing_tests) ? r.missing_tests : [],
    summary: r.summary ?? ''
  };
});

const verdictLabel = (v) => {
  if (v === 'approve') return '✅ approve';
  if (v === 'needs-work') return '⚠️ needs-work';
  if (v === 'blocker') return '⛔ blocker';
  if (v === 'error') return '❌ error';
  return v;
};

const esc = (s) => String(s ?? '').replace(/\|/g, '\\|').replace(/\n/g, ' ');

const header = '| # | Titel | Urteil | Bugs | Fehlende Tests | Zusammenfassung |';
const sep = '|---:|---|---|---:|---:|---|';
const lines = rows.map((r) =>
  `| #${r.number} | ${esc(r.title)} | ${verdictLabel(r.verdict)} | ${r.bugs.length} | ${r.missing_tests.length} | ${esc(r.summary)} |`
);

const details = rows.map((r) => {
  const bugList = r.bugs.length ? r.bugs.map((b) => `- ${b}`).join('\n') : '- keine';
  const testList = r.missing_tests.length ? r.missing_tests.map((t) => `- ${t}`).join('\n') : '- keine';
  return `## PR #${r.number}: ${r.title}\n**Urteil:** ${verdictLabel(r.verdict)}\n\n**Bugs**\n${bugList}\n\n**Fehlende Tests**\n${testList}\n\n**Zusammenfassung**\n${r.summary || '-'}`;
}).join('\n\n');

return `# PR-Review (${rows.length} PRs)\n\n${header}\n${sep}\n${lines.join('\n')}\n\n${details}`;
