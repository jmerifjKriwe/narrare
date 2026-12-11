# Benutzerhandbuch für Narrare

Narrare ist eine local-first Schreibumgebung für Romane. Sie läuft auf deinem
eigenen Rechner, hält Manuskript und Wissensbasis in deiner eigenen
PostgreSQL und braucht kein Konto. Das Modell ist für einen ersten Blick
optional und einstellbar, wenn du echten Prosatext willst.

Dieses Handbuch beschreibt die Anwendung, wie sie heute existiert: den
Ersteinrichtungs-Assistenten, das Bücherregal, den Schreib-Workspace,
die Fortsetzung, den Zen-Modus, Provider und die übrigen Oberflächen. Es ist
nicht das generierte Verzeichnis der Bildschirme; das ist
[der Fähigkeits-Index](../INDEX.md). Installation, Aktualisierung und
Wiederherstellung stehen unter [Narrare installieren](install.md). Wenn dich
eine Meldung blockiert, nennt die [Fehlerbehebungs-Seite](troubleshooting.md)
die Ursachen und die Behebungen, und das [Glossar](glossary.md) erklärt das
Vokabular, das hier und in der Oberfläche verwendet wird.

## Hier beginnst du

Du brauchst eine laufende Narrare-Instanz und einen Browser. Die
[Installationsseite](install.md) behandelt das Container-Image, die
Datenbank mit `pgvector` und den ersten Start. Läuft sie, öffne die Adresse,
die sie ausliefert (`http://localhost:8000` bei der Compose-Installation),
und die Anwendung ist bereit.

Es gibt einen lokalen Benutzer, eine Datenbank und eine Maschine. Narrare
hat keine Anmeldung, kein gehostetes Konto und keine Telemetrie. Die einzige
Funktion, die Story-Inhalte vom Rechner wegsendet, ist ein eingerichteter
Modell-Provider; bei einem lokalen Endpunkt bleibt der Prosatext dort, wo er
ist.

Eine frische Instanz landet auf dem Willkommen-Bildschirm. Du musst nicht
zuerst ein Modell einrichten: Der Verbindungsschritt des
Einrichtungs-Assistenten kann eines verbinden, und sein Weg „Ohne KI
fortfahren" stellt Narrare ohne eines ein — jede KI-Aktion meldet dann, dass
KI ausgeschaltet ist, und verlinkt zu **Einstellungen → KI-Regeln**. Verbinde
dort einen echten Provider, wenn das Modell mit dir schreiben soll; das ist
unter [Provider, Modelle und Ausgabe-Profile](#provider-modelle-und-ausgabe-profile)
beschrieben.

Manche Steuerelemente sind sichtbar, aber deaktiviert, und tragen einen
Hinweis „Noch nicht verfügbar". Dieses Handbuch lässt sie aus und stellt
sie niemals als funktionierend dar.

## Erster Start: der Einrichtungs-Assistent

![Der Willkommen-Bildschirm beim ersten Start: ein neues Werk beginnen oder eine Demo wählen](../../../assets/screenshots/24-welcome-setup.png)

Der Willkommen-Bildschirm bietet drei Wege hinein:

- **Neues Werk aufschlagen** startet den Einrichtungs-Assistenten in fünf
  Schritten: die Projekt-Basis, die dramatische Struktur, die Regeln für den
  KI-Partner, die Verbindung und die Bereitstellung. Das dauert ein paar
  Minuten und endet mit einem Buch im Regal.
- **Eine kuratierte Welt erkunden** öffnet denselben Assistenten mit einem
  von drei vorgewählten Demo-Romanen. Eine Demo kommt mit ihren Kapiteln und
  ihrer Besetzung bereits an Ort und Stelle.
- **Bestehendes Manuskript mitbringen** ist in diesem Build deaktiviert und
  sagt das auch. Es gibt noch keine Oberfläche zum Importieren eines
  Manuskripts.

Die Schritte des Assistenten:

1. **Projekt-Basis und Vorlage.** Wähle eine leere Leinwand oder eine der
   kuratierten Vorlagen. Auf dem leeren Weg gibst du einen Arbeitstitel, ein
   oder mehrere Genre-Pills und einen Zielumfang ein; die Cover-Vorschau
   folgt dem Titel, während du tippst. Auf einem Vorlagen-Weg kommen Titel
   und Genre aus der Vorlage und werden als gebundene Felder angezeigt.

   ![Der Basis-Schritt: ein Arbeitstitel, zwei Genres und die Live-Cover-Vorschau](../../../assets/screenshots/45-setup-basis.png)

2. **Struktur.** Wähle eine von fünf dramatischen Formen: den klassischen
   Drei-Akt-Bogen, die Heldenreise, das Save-the-Cat-Beat-Sheet, die
   Fünf-Akt-Struktur oder die Sieben-Punkte-Handlungsstruktur. Wähle außerdem
   eine Autorentypologie — den Entdecker (Pantser), den Hybrid (Plantser)
   oder den Architekten (Plotter) — die die Haltung festlegt, die der
   Assistent einnehmen soll. Der Schritt zeigt eine Vorschau der
   Spannungskurve und des Zielumfangs.
3. **KI-Partner und Kausalitätsregeln.** Wähle die Rolle des Assistenten
   (stiller Archivar und Faktenchecker, atmosphärischer Co-Autor,
   sokratischer Lektor oder experimenteller Sparringspartner) und eine
   Kanon-Strenge von 1 (frei) bis 5 (Nulltoleranz). Das sind
   Projekt-Standards; dieselben Antworten sind später in den
   Atelier-Standards unter **Einstellungen** und pro Buch in den
   Buch-Einstellungen bearbeitbar.
4. **Verbindung.** Dieser Schritt fragt, welche Modelle
   Narrare nutzt. Die Hälfte **Sprachmodell** nimmt eine Voreinstellung —
   ihre Basis-URL kommt vorausgefüllt — oder deinen eigenen Endpunkt-Eintrag
   („Benutzerdefiniert") mit Basis-URL, API-Schlüssel und Modell-ID;
   **Verbindung prüfen** fragt den Endpunkt ab und meldet die Latenz oder
   den Fehler. Die Hälfte **Einbettung** treibt die Quellensuche an: Wähle
   einen Eintrag aus dem Katalog und lade ihn herunter — der Gemma-Eintrag
   schaltet sich frei, sobald du seine Lizenzbedingungen akzeptierst — oder
   schalte die Hälfte auf deinen eigenen Endpunkt um. Der Schritt gibt
   **Weiter zu Schritt 5** erst frei, wenn beide Prüfungen grün sind. Der ausdrückliche Weg vorbei ist der Link **Ohne KI
   fortfahren**. Er öffnet eine Bestätigung („Ohne KI fortfahren?"), die
   benennt, was ausgeschaltet bleibt — Fortsetzung, Extraktion,
   Konsistenzprüfung, Interview und Quellensuche — und ihr bestätigtes
   **Weiter** stellt die Instanz ohne KI ein. Nichts geht dadurch verloren:
   KI lässt sich jederzeit unter **Einstellungen → KI-Regeln** wieder
   einschalten.
5. **Bereitstellung und Start.** Das ist der einzige Schritt, der schreibt.
   Er legt den Benutzer, den Roman und bei einer Vorlage ihre Kapitel an —
   mit der Verbindung, die der vorige Schritt geprüft hat, oder, auf dem
   Weg ohne KI, mit der Antwort, dass die Instanz ohne KI weiterläuft.
   Wird das Schreiben abgelehnt, bleiben die Antworten stehen und
   **Erneut versuchen** wiederholt es. Gelingt es, bietet die Seite den
   Schreib-Workspace oder den Lore-Graph an.

Ein leeres Manuskript beginnt ohne Kapitel; lege das erste Kapitel im
Schreib-Workspace an. Eine Vorlage beginnt mit ihrer Kapitelstruktur und
Besetzung. Die Einrichtung läuft einmal pro Instanz: Eine bereits
eingerichtete Instanz geht direkt ins Bücherregal.

## Das Bücherregal

![Drei Romane, mit dem zuletzt bearbeiteten zum Weiterschreiben angeboten](../../../assets/screenshots/37-shelf.png)

Das Bücherregal ist die Start-Oberfläche. Der Held **Aktuell in Arbeit** ist
das zuletzt bearbeitete aktive Buch; **Weiterschreiben** öffnet seine
zuletzt bearbeitete Szene und nennt das Kapitel und die Szene, bei denen
fortgesetzt wird. Das Raster hält die übrigen Bücher mit Cover, Fortschritt,
Wortzahl, Kapitelzahl, Status und letzter Bearbeitung.

Im Regal kannst du:

- nach Titel, Genre oder Figur suchen und nach Genre, Status oder Archiv
  filtern;
- die Optionen eines Buches öffnen, um es zu duplizieren oder ins Archiv zu
  verschieben (und von dort wiederherzustellen); Archivieren ist umkehrbar
  und fragt vorher um Bestätigung;
- mit **Neues Buch anlegen** ein neues Buch anlegen. Der Dialog fragt nach
  einem Arbeitstitel, Genre-Pills und einem Zielumfang, zeigt eine
  Cover-Vorschau und erbt Autorentypologie, Dramaturgie, KI-Rolle und
  Kanon-Strenge aus den Atelier-Einstellungen. Eine Ablehnung hält die
  Antworten auf dem Bildschirm.

Das Aktivitäts-Banner ist atelierweit, nicht pro Buch: Es zeigt das
Tagesziel und die heutigen Netto-Wörter über alle Romane, den
Wochenschnitt und eine Dreißig-Tage-Sparkline, deren markierter Punkt heute
ist (die Tagesgrenze ist UTC). Ein Tag ohne Schreiben wird als solcher
gemeldet, und ein Tag, der mehr Wörter entfernt als hinzugefügt hat, wird
ehrlich gemeldet. Das Tagesziel selbst stellst du in **Einstellungen** ein,
nicht im Regal.

## Der Schreib-Workspace

![Der szenenzentrierte Schreib-Workspace mit Explorer, Editor und Docks zusammen](../../../assets/screenshots/20-workspace-rebuilt.png)

Narrare behandelt einen Roman als Kapitel und Szenen, nicht als eine lange
Datei. Der Schreib-Workspace hat drei Spalten:

- den **Manuskript-Explorer** links: die Identität des Buches, das
  Tagesziel, den Szenenbaum und eine kleine Regal-Karte;
- den **Editor** in der Mitte: jeweils eine Szene Prosa;
- den **Inspektor** rechts: den Konsistenz-Prüfer, das Wissens-Dock und die
  Metadaten des Buches.

Eine Szene im Baum auszuwählen öffnet sie. Bei der Ankunft wählt der
Schreib-Workspace die zuletzt bearbeitete Szene. **Neues Kapitel** legt ein
leeres Kapitel an; **Neue Szene** fügt eine Szene unter dem aktiven Kapitel
hinzu. Kapitel- und Szenen-Menüs benennen um, bearbeiten oder löschen;
ein Kapitel zu löschen löscht nach einer benannten Bestätigung auch seine
Szenen. Die Einstellungen einer Szene können einen Titel, einen Schauplatz
und eine Story-Zeit tragen. Der Baum lässt sich umsortieren, indem du den
Griff einer Zeile ziehst, oder mit den Pfeiltasten, während der Griff den
Fokus hat.

**Automatische Sicherung** läuft nach jeder Pause (die Entprellung beträgt
800 ms). Der Fuß des Editors meldet **Sicherung läuft**, **Automatisch
gesichert** oder **Automatische Sicherung fehlgeschlagen**; der
Speicher-Indikator der Shell nutzt die kürzeren **Sicherung läuft**,
**Gespeichert** oder **Sicherung fehlgeschlagen**. Eine fehlgeschlagene
Sicherung hält die Wörter im Editor: Versuche es erneut, und sie werden
erneut gesendet. Eine fehlgeschlagene Sicherung schützt außerdem einen
Szenenwechsel oder Routenwechsel — **Bleiben** hält dich an Ort und Stelle,
**Verwerfen und verlassen** verwirft den ungesicherten Entwurf. Der
Entlade-Prompt des Browsers deckt das Schließen eines Tabs ab.

Hervorhebung geht auf zwei Arten — wähle Wörter aus und drücke **Fett** oder
**Kursiv** (oder `Strg+B` / `Strg+I`, `Cmd` auf macOS), oder tippe `*Wort*` /
`**Wort**`, und das Paar wandelt sich beim Tippen um. Ein einzelnes `*` in
einem Satz ist Klartext; ein buchstäbliches Sternchen schreibst du `\*`,
wenn es sich sonst paaren würde. `---` auf eigener Zeile macht den
Haus-Trenner; ein getipptes `***` fügt sich ein, sobald ein Leerzeichen
folgt, und eingefügte oder importierte `***`- und `* * *`-Zeilen sind
ebenfalls Trenner. Ins Satzgefüge getippte Sterne bleiben Buchstaben. Die
Markierungen überleben automatische Sicherung, Neuladen und Export
unverändert.

Die Identitäts-Karte öffnet die **Buch-Einstellungen**, wo Titel, Autor,
Genre, Manuskript-Sprache, Klappentext, Status, Zielumfang, Reihe und Band,
dramatische Form, Typologie, KI-Rolle und Kanon-Strenge geändert werden
können. Das Tagesziel und das Ziel jedes Kapitels bearbeitest du aus ihren
eigenen kleinen Dialogen. Wortzahlen und Fortschritt werden aus den Szenen
selbst gelesen.

## Fortsetzung und Ghost-Text

![Ein Kapitel offen im Szenen-Editor und eine graue Fortsetzung unter der Prosa angeboten, mit ihrer Tab-Übernahme-Pill](../../../assets/screenshots/35-workspace-continuation.png)

**Weiterschreiben** bittet das eingerichtete Modell, die gespeicherte Szene
fortzusetzen. Die Antwort strömt als grauer Ghost unter die Prosa. Der Ghost
ist vorläufig: Er ist kein Teil des Manuskripts, bis du ihn übernimmst.

- **Tab** übernimmt den Vorschlag und fügt ihn in die Szene ein.
- **Esc** verwirft ihn.
- Tippen im Editor lässt ihn verschwinden.
- Szenenwechsel lässt ihn zurücktreten; ein Ghost gehört zum
  Szenen-Ende, für das er erbeten wurde.
- Während der Strom läuft, beendet **Stoppen** ihn. Ein abgebrochener Strom
  lässt niemals einen halben Satz im Manuskript zurück.

Die Leiste über den Schaltflächen nimmt eine optionale Anweisung für den
nächsten Versuch auf, bis zu 2.000 Zeichen; ein leeres Feld ist die bloße
Fortsetzung. Die drei Schnell-Pills bitten um mehr Spannung, tieferen
Dialog oder mehr Detail. Die Szene wird gespeichert, bevor das Modell
gefragt wird, sodass das Modell den Text fortsetzt, den der Server
tatsächlich hält. Schlägt diese Sicherung fehl, bleibt die Anfrage zuhause,
bis die Sicherung gelingt.

Eine fehlgeschlagene Fortsetzung sagt, dass der Assistent nicht fortsetzen
konnte, und bietet einen erneuten Versuch an; die vorhandene Prosa bleibt
unberührt. Ist KI ausgeschaltet, trägt der Hinweis den Chip „KI ist
ausgeschaltet" — die Ursache ist der Schalter, keine
kaputte Einrichtung — und sein Link **KI-Regeln öffnen** führt zu
**Einstellungen → KI-Regeln**. Die Aufgabe bedient das Modell, das unter
**Einstellungen → KI-Regeln** an **Text fortsetzen** gebunden ist.

## Zen-Modus und Tastaturkürzel

![Die Prosa allein, mit Explorer und Docks aus dem Weg](../../../assets/screenshots/22-zen.png)

Der Zen-Modus räumt den Schreibtisch frei. Er zeigt die Prosa, den
Manuskript-Kopf, die Zähler des Tages und der Sitzung, einen
25-Minuten-Pomodoro, die Fokus-Voreinstellungen und einen
Vollbild-Schalter. Die Prompt-Leiste bleibt erreichbar, sodass die
Fortsetzung im Zen funktioniert wie im Schreib-Workspace.

Betritt den Zen mit **F9** oder der Tür **Fokus (F9)** im Editor-Band.
Verlasse ihn mit **Esc** oder dem Austritts-Chip. Beide Richtungen sichern
zuerst den ausstehenden Entwurf; eine fehlgeschlagene Sicherung hebt
denselben Bleiben-oder-Verwerfen-Schutz auf, statt Wörter zu verwerfen. Das
erste **Esc** im Vollbild gehört dem Browser und verlässt das Vollbild; das
nächste verlässt den Zen.

Die Fokus-Voreinstellungen blenden alles außer dem aktuellen Absatz, dem
aktuellen Satz oder gar nichts ab. Der Pomodoro ist nur für die Sitzung: Er
wird nicht gespeichert und überlebt das Verlassen des Raums nicht.

| Kürzel | Wo es funktioniert |
| --- | --- |
| `F9` | Zen-Modus im Schreib-Workspace umschalten |
| `Esc` | Eine anstehende Fortsetzung verwerfen, einen Dialog oder ein Menü schließen oder den Zen verlassen |
| `Tab` | Eine bereite Fortsetzung übernehmen |
| `Enter` | Eine Anweisung in der Prompt-Leiste senden oder eine Antwort im Entität-Interview |
| `Shift` + `Enter` | Eine neue Zeile hinzufügen statt zu senden |
| `↑` / `↓` | Einen fokussierten Kapitel- oder Szenen-Griff um eine Zeile bewegen |
| `Strg` + `B` | Fett auf der Auswahl im Editor umschalten (`Cmd` auf macOS) |
| `Strg` + `I` | Kursiv auf der Auswahl im Editor umschalten (`Cmd` auf macOS) |

`Esc` ist gestaffelt: Eine offene Bestätigung wird zuerst geschlossen, dann das
Menü dahinter, dann die Oberfläche, die sie hält. In der Regal-Suche löscht
das erste `Esc` den Suchtext und das zweite schließt das Panel.

## Provider, Modelle und Ausgabe-Profile

![Die eingerichtete Provider-Karte und das Formular zum Anlegen eines Providers](../../../assets/screenshots/29-ai-rules.png)

Öffne **Einstellungen → KI-Regeln**. Die Seite hat drei funktionierende
Abschnitte plus ein Diagnose-Panel:

1. **Provider und Schnittstellen.** Füge einen OpenAI-kompatiblen Endpunkt
   hinzu oder wähle eine Voreinstellung. Ein lokaler Endpunkt braucht keinen
   Schlüssel; ein ferner Endpunkt braucht einen. Der Schlüssel wird im
   Schlüsselspeicher des Betriebssystems abgelegt, wenn einer verfügbar ist,
   sonst mit `NARRE_SECRET_KEY` verschlüsselt. Er wird nur einmal vollständig
   gezeigt, wenn der Provider angelegt wird; danach zeigt die Karte eine
   Maske. Einen Schlüssel zu ersetzen ist möglich; der hinterlegte Schlüssel
   wird niemals wieder angezeigt.
2. **Registrierte Sprachmodelle.** Ein Modell gehört zu einem Provider und
   trägt die Modell-ID, die dieser Provider kennt. Registriere mindestens
   ein Modell, um einen echten Provider zu nutzen. Genau ein Modell ist der
   Atelier-Standard. **Verbindung testen** fragt den Endpunkt ab und meldet
   die Latenz oder den Fehler. Ein Provider, auf den noch Modelle zeigen,
   kann nicht gelöscht werden, bis diese Modelle verschoben oder gelöscht
   sind; das Standardmodell kann nicht gelöscht werden, bis ein anderes zum
   Standard gemacht ist.
3. **Kaskadierte Modell-Zuweisung nach Aufgaben.** Jede der vier
   Aufgaben-Zeilen kann auf ihr eigenes Modell und Ausgabe-Profil zeigen:
   **Text fortsetzen**, **Chat & Recherche**, **Entitäten extrahieren** und
   **Konsistenz prüfen**. **Chat & Recherche** ist gelistet, weil das
   Entität-Interview die Chat-Aufgabe nutzt, aber sein eigenes
   Inspektor-Dock ist in diesem Build nicht verfügbar. Eine Aufgabe ohne
   Zuweisung folgt der Kaskade, bis zum Standardmodell hinab; ist nichts
   eingerichtet, erscheint die Aufgabe als nicht eingerichtet und verlinkt
   zu **Einstellungen → KI-Regeln**. Die Prüf-Zeile darunter ist der
   Verbindungstest und ist nicht zuweisbar.

Ein **Ausgabe-Profil** legt fest, wie viele Tokens die Antwort reservieren
darf:

| Profil | Ziel |
| --- | --- |
| Schnell | 1.024 Tokens |
| Ausgewogen | 4.096 Tokens |
| Lange Texte | 12.288 Tokens |
| Umfassend | 32.768 Tokens |
| Benutzerdefiniert | deine eigene ganze Zahl |

Ein eigener Wert über dem bekannten Ausgabe-Limit des Modells wird
abgelehnt, statt still geklemmt zu werden. Die Zeile zeigt die effektive
Zahl, die der nächste Aufruf nutzen wird.

Das Panel **System-Diagnose** meldet, welcher Treiber aktiv ist und ob der
letzte Modell-Test bestanden hat. Ist kein Provider eingerichtet, erscheint
jede Aufgabe als nicht eingerichtet und verlinkt zu **Einstellungen →
KI-Regeln**; die Instanz startet und der Rest der Anwendung funktioniert.
Richte einen echten Provider ein, wenn du echte Modell-Ausgaben willst. Ein
ferner Provider erhält den Text, an dem er arbeiten soll; ein lokaler
Endpunkt hält ihn auf der Maschine.

Die Treiber-Karte trägt außerdem den Hauptschalter für KI selbst. **KI
ausschalten** geht durch dieselbe Bestätigung wie die
Projekt-Einrichtung: Der Dialog „Ohne KI fortfahren?" benennt, was
ausgeschaltet bleibt — Fortsetzung, Extraktion, Konsistenzprüfung, Interview
und Quellensuche — und nur sein bestätigtes **Weiter** schaltet aus. Während
KI aus ist, trägt die Karte das Warn-Gesicht „KI ist ausgeschaltet",
meldet jede KI-Aktion, dass KI ausgeschaltet ist, und der
Schalter der Karte liest **KI wieder einschalten**. Das Einschalten braucht keine Bestätigung; ohne
eingerichteten Provider zeigt die Karte dann **Kein Modell eingerichtet**
und verlinkt zum Provider-Abschnitt.

## Wissen, Planung, Einstellungen und Prompts

Die vier übrigen Bereiche sind schmaler als die Schreib-Oberfläche, aber
jeder ist live. Wissen und Planung lesen dieselben Bücher, Kapitel und
Szenen wie der Schreib-Workspace, sodass eine Änderung an einer Stelle an der
anderen sichtbar ist. Einstellungen und Prompts richten die Anwendung um
das Manuskript herum ein: Einstellungen hält die atelierweiten Vorlieben,
und Prompts bearbeitet die Anweisungen, die die Modell-Aufgaben erhalten.

### Wissen

**Wissen** öffnet den Lore-Graph des Buches. Die Unterleiste wechselt
zwischen drei Oberflächen:

- **Lore-Graph** — der Kanon als typisierte Entitäten und Beziehungen.
  Knoten lassen sich suchen, filtern, zoomen und auswählen; ein ausgewählter
  Knoten öffnet sein Dossier. Beziehungen lassen sich zeichnen, bearbeiten
  und löschen, und doppelte Entitäten lassen sich zusammenführen (die Quelle
  verschwindet, ihre Beziehungen zeigen auf den Überlebenden).
- **Dossiers** — dieselben Entitäten als Seiten. Ein Dossier trägt Typ,
  Beschreibung, Aliasse, Schlagworte, Status und verknüpfte Beziehungen.
  Entitäten lassen sich von hier oder vom Graph von Hand anlegen; eine neue
  Entität kann bis zu zwölf Beziehungen tragen, jede aufgelöst auf einen
  vorhandenen Eintrag.
- **Quellen & Recherche** — Klartext-Referenzmaterial (`.txt`, `.md` oder
  `.markdown`, bis 1 MB). Hochgeladene Dokumente werden in Chunks zerlegt
  und für die semantische Suche eingebettet. Die Suche läuft lokal auf
  `pgvector`; die Ergebnisse sind gerankte Passagen mit ihrem Dokument und
  Rang.

Das **Wissens-Dock** im Schreib-Workspace führt zwei modellgestützte Jobs aus.
**Kapitel extrahieren** liest das aktive Kapitel und schlägt Entitäten und
Beziehungen zur Prüfung vor; jeder Vorschlag wird angenommen oder
verworfen, und nichts gelangt in den Kanon, bis es angenommen ist.
**Konsistenz prüfen** sucht Widersprüche über den gesamten Roman und listet
Befunde; ein Befund kann zur Kenntnis genommen oder ignoriert werden.

Das **Entität-Interview** ist die geführte KI-Oberfläche. Es stellt
Fragen, die zum Entitätstyp passen, sammelt einen Namen, Aliasse,
Schlagworte, Beschreibung und Beziehungen und baut einen Vorschlag. Der
Vorschlag wird geprüft, bevor **Als Entität speichern**; das Interview
selbst schreibt nichts in die Wissensbasis.

### Planung

**Planung** öffnet die Chronologie und teilt sich eine Unterleiste mit dem
Storyboard und der Kausalitätsleiste. Alle drei lesen dieselben Szenen:

- **Chronologie & Ereignisse** — Ereignisse mit einem Freitext-Datumslabel,
  einer optionalen Position, einem optionalen Kapitel-Link, einer
  Beschreibung und den beteiligten Figuren. Ereignisse sortieren sich nach
  ihrer Position; undatierte Fragmente stehen am Ende als ungeordnete
  Entwürfe. Filter verengen nach Figur, Kapitel oder Datums-Vorhandensein.
- **Storyboard & dramaturgische Struktur** — Kapitel als Karten in den
  Stufen einer der fünf Strukturen. Karten zeigen Szenenzahlen,
  Wort-Fortschritt und Status. Ein Kapitel lässt sich zwischen Stufen
  verschieben, und ein Strukturwechsel bietet ein Umordnen an, das die
  relative Position jedes Kapitels behält und seine neue Stufe vorschlägt.
  Die Szenen-Vertiefung ist der Ort der Szenenplanung: Titel, Zweck,
  Konflikt, Auflösung und Beats, zurückgespeichert ins Kapitel.
- **Kausalitätsleiste** — die Kette aus Konflikt und Auflösung jeder Szene,
  mit benannten offenen Lücken. Sie ist eine Lesart der echten
  Szenen-Einträge, kein separater Plan.

### Einstellungen

**Einstellungen** hält die atelierweiten Entscheidungen: Oberflächensprache
(English, Deutsch, français oder dem Browser folgen), Erscheinungsbild (hell,
dunkel oder System), Autorenname und E-Mail, die in Manuskript-Köpfen und
Meta-Notizen verwendet werden, das optionale Tages-Wortziel und das Intervall
der Release-Prüfung. Ihr Abschnitt **Atelier-Standard** hält die vier
Antworten, die ein neues Buch erbt — Autorentypologie, dramatische Form,
KI-Rolle und Kanon-Strenge. Sie zu ändern gilt für danach angelegte Bücher,
niemals rückwirkend; Überschreibungen pro Buch bleiben in den
Buch-Einstellungen. Änderungen an Sprache und Erscheinungsbild gelten
sofort; ein abgelehntes Schreiben stellt den vorherigen Wert wieder her.
Dieselbe Seite verlinkt zu **KI-Regeln** und **Prompts**.

### Prompts

**Einstellungen → Prompts** ist die erweiterte Oberfläche für die Prompts
hinter den Modell-Aufgaben. Jeder Prompt hat einen mitgelieferten Standard.
Du kannst einen Override global oder für einen Roman speichern; ein
Roman-Override erbt den globalen Standard, bis er einen eigenen hat. Der
Editor zeigt einen Diff gegen den Standard, die verfügbaren Variablen und
eine providerfreie Vorschau dessen, was die Vorlage rendert.

**Prompt testen** fährt einen Entwurf gegen den Live-Provider. Er sendet
Testdaten an diesen Provider, und die Antwort ist nur eine Vorschau: Sie
wird niemals ins Manuskript übernommen. Das Speichern wird geprüft. Eine
Vorlage mit einem Syntaxfehler, einer unbekannten Variable, einem fehlenden
Pflicht-Marker oder einem verbotenen Ausdruck wird mit dem Grund abgelehnt.
**Auf Standard zurücksetzen** entfernt einen Override. Brauchst du den
Wortlaut nicht zu ändern, ist der mitgelieferte Standard die sichere Wahl.

## Weitere Schritte

- [Narrare installieren](install.md) — der Container, die Datenbank,
  Aktualisierungen und Wiederherstellung.
- [Fehlerbehebung](troubleshooting.md) — Start, Origins, Schlüssel,
  Erweiterungen, Aktualisierungen sowie Provider- oder Einbettungs-Fehler.
- [Glossar](glossary.md) — die Begriffe, die Oberfläche und dieses Handbuch
  verwenden.
- [Fähigkeits-Index](../INDEX.md) — die generierte Liste der Oberflächen der
  Anwendung.
- [Feature-Inventar](../../features/INDEX.md) — jede Funktion und ob sie
  bereits existiert.
- [Roadmap](../../../ROADMAP.md) — wo das Produkt steht und was als Nächstes kommt.
