# Glossar

Das Vokabular, das die Oberfläche und das [Benutzerhandbuch](guide.md)
verwenden. Jeder Eintrag nennt die Bedeutung, die die Anwendung dem Wort
gibt, keine allgemeine literarische Definition.

**Atelier** — die gesamte lokale Narrare-Installation und der Arbeitsbereich
des einen Benutzers darin. „Atelier-Einstellungen" sind die Entscheidungen,
die für jedes Buch gelten, im Gegensatz zu den eigenen Einstellungen eines
Buches.

**Automatische Sicherung** — das automatische Speichern der aktiven Szene im
Schreib-Workspace. Sie läuft nach einer kurzen Tipp-Pause (800 ms), meldet
**Sicherung läuft**, **Automatisch gesichert** oder **Automatische Sicherung
fehlgeschlagen** und hält einen ungesicherten Entwurf im Editor, wenn ein
Schreiben fehlschlägt. Sie ist keine Revisions-Historie.

**Beat** — ein kurzer Planungs-Eintrag in der Zeile einer Szene in der
Szenen-Vertiefung des Storyboards. Ein Beat wird mit Enter oder einem Komma
festgeschrieben und beschreibt eine Wendung, die die Szene nehmen soll.

**Kanon** — die Fakten über die Story-Welt, die die Wissensbasis als
feststehend behandelt: Entitäten, ihre Beschreibungen und ihre Beziehungen.
Extraktions-Vorschläge gelangen nur in den Kanon, wenn sie angenommen werden.

**Kanon-Strenge** — eine Projekteinstellung von 1 (frei, experimentelle
Abweichungen erlaubt) bis 5 (Nulltoleranz für Widersprüche). Sie sagt, wie
strikt Widersprüche zu etablierten Fakten behandelt werden sollen.

**Kausalität** — die Ursache-und-Wirkung-Beziehung zwischen Szenen: Der
Konflikt und die Auflösung einer Szene erzwingen die nächste, statt einer
Folge von „Und dann"-Ereignissen. Die Kanon-Strenge sagt, wie Widersprüche
zu etablierten Fakten behandelt werden; die Kausalitätsleiste der Planung
zeigt die Kette jeder Szene, benennt offene Lücken und spiegelt die echten
Szenen-Einträge statt eines separaten Plans.

**Kapitel** — ein Behälter für Szenen, mit Titel, Position im Roman und
optionalem Wort-Ziel. Ein Kapitel kann leer sein.

**Chunk** — eine Passage einer hochgeladenen Quelle, gespeichert und
eingebettet, sodass die semantische Suche ihn finden kann. Die Quellen-Seite
meldet die Chunk-Anzahl pro Dokument.

**Konsistenzprüfung** — ein modellgestützter Job, der den Roman liest und
Widersprüche als Befunde listet. Ein Befund kann zur Kenntnis genommen oder
ignoriert werden; die Prüfung ändert das Manuskript nicht.

**Fortsetzung** — Prosa, die ein Modell unter die aktuelle Szene schreibt.
Sie kommt als Ghost-Text an und ist kein Teil des Manuskripts, bis sie
übernommen wird.

**Demo-Vorlage** — einer der kuratierten Beispiel-Romane, die während der
Einrichtung angeboten werden. Eine Demo kommt mit ihren Kapiteln und ihrer
Besetzung; ihr Titel und Genre sind von der Vorlage festgelegt.

**Dossier** — die Seite für eine Entität: ihr Typ, Beschreibung, Aliasse,
Schlagworte, Status und die mit ihr verknüpften Beziehungen.

**Dramatische Form** — die für einen Roman gewählte Struktur: klassischer
Drei-Akt-Bogen, die Heldenreise, das Save-the-Cat-Beat-Sheet,
Fünf-Akt-Struktur oder Sieben-Punkte-Struktur. Das Storyboard ordnet
Kapitel in den Stufen dieser Form an.

**Einbettung** — die Vektor-Darstellung von Text, die semantische Suche
möglich macht. Das Einbettungsmodell wird separat vom Textmodell
eingerichtet; ändert es sich, muss der gespeicherte Korpus erneut eingebettet
werden, bevor Suche und Upload funktionieren.

**Entität** — ein typisierter Eintrag in der Wissensbasis, etwa eine Figur,
ein Ort, ein Objekt, eine Fraktion, ein Ereignis, ein System, eine
Zeitleiste oder ein generischer Eintrag. Entitäten werden durch Beziehungen
verknüpft.

**Extraktion** — der Job, der ein Kapitel liest und Entitäten und
Beziehungen vorschlägt. Jeder Vorschlag wird im Wissens-Dock angenommen oder
verworfen, bevor er den Kanon erreicht.

**Ghost-Text** — die graue, vorläufige Fortsetzung, die unter der Prosa
gezeigt wird. `Tab` übernimmt sie, `Esc` verwirft sie und Tippen lässt sie
verschwinden. Er ist niemals eine ungesicherte Bearbeitung des Manuskripts.

**Lore-Graph** — die visuelle Oberfläche der Wissensbasis: Entitäten als
Knoten, Beziehungen als Kanten, mit Suche, Filtern, Zoom und einem Dossier
für den ausgewählten Knoten.

**Modell** — ein Sprachmodell, das unter einem Provider registriert ist und
durch die Modell-ID des Providers identifiziert wird. Ein Modell ist der
Atelier-Standard; Aufgaben können auf ihre eigenen zeigen.

**Ausgabe-Profil** — das Token-Budget, das den Antworten einer Aufgabe
zugewiesen ist: Schnell, Ausgewogen, Lange Texte, Umfassend oder eine eigene
ganze Zahl. Die effektive Zahl steht neben der Aufgabe.

**Override** — ein gespeicherter Prompt, der den mitgelieferten Standard
ersetzt, entweder global oder für einen Roman. Ein Roman-Override erbt den
globalen Standard, bis er einen eigenen hat.

**Prompt** — die Anweisung, die eine Modell-Aufgabe erhält. In
**Einstellungen → Prompts** ist er eine bearbeitbare Vorlage mit Variablen,
einer Vorschau und einer Speicher-Prüfung. Im Schreib-Workspace ist die
Anweisung der Prompt-Leiste die kurze optionale Steuerung für die nächste
Fortsetzung.

**Prompt-Leiste** — die schwebende Leiste im Schreib-Workspace und im
Zen-Modus, die eine Fortsetzung startet, eine optionale Anweisung trägt und
die drei Schnell-Pills anbietet (mehr Spannung, tieferer Dialog, mehr
Detail).

**Provider** — ein eingerichteter Endpunkt, der Modelle ausliefert, etwa ein
OpenAI-kompatibler Dienst oder ein lokaler Server. Ein Provider trägt einen
Namen, eine Endpunkt-URL und bei einem fernen Dienst einen API-Schlüssel.

**Beziehung** — ein typisierter Link zwischen zwei Entitäten, etwa „Verbündete
von", „befindet sich in" oder „Mentor von". Eine Beziehung hat eine Richtung,
einen Typ und eine optionale Notiz.

**Szene** — die Einheit des Schreibens. Eine Szene gehört zu einem Kapitel,
trägt die Prosa und ihren eigenen Schauplatz und ihre eigene Story-Zeit und
ist das, woran automatische Sicherung, Fortsetzung und Wortzahl arbeiten.

**Szenenplanung** — die Szenen-Vertiefung des Storyboards: Titel, Zweck,
Konflikt, Auflösung und Beats einer Szene, ins Kapitel gespeichert, bevor
oder während die Prosa geschrieben wird.

**Bücherregal** — die Start-Oberfläche, die die Romane als Cover mit
Fortschritt, Wortzahl, Status und letzter Bearbeitung auflistet. Dort wird
auch ein neues Buch angelegt.

**Quelle** — ein hochgeladenes Klartext-Referenzdokument (`.txt`, `.md` oder
`.markdown`, bis 1 MB). Quellen werden in Chunks zerlegt, eingebettet und durchsuchbar;
sie sind keine Entitäten.

**Storyboard** — die Planungs-Oberfläche, die Kapitel als Karten in den
Stufen der gewählten dramatischen Form zeigt, mit Szenenzahlen,
Wort-Fortschritt und Status, einem Struktur-Umordnen und einer
Szenen-Vertiefung.

**Aufgabe** — einer der Modell-Jobs, denen ein Modell und ein Ausgabe-Profil
zugewiesen werden können, etwa **Text fortsetzen**, **Entitäten extrahieren**
oder **Konsistenz prüfen**.

**Zeitleiste** — die Chronologie-Oberfläche: Ereignisse mit einem
Freitext-Datumslabel, einer optionalen Position und einem Kapitel-Link, einer
Beschreibung und den beteiligten Figuren. Ereignisse ohne Position stehen am
Ende als ungeordnete Entwürfe.

**Typologie** — die während der Einrichtung gewählte Autoren-Haltung: der
Entdecker (Pantser), der Hybrid (Plantser) oder der Architekt (Plotter). Sie
ist eine Projekteinstellung, kein Schreibmodus.

**Nicht eingerichtete Instanz** — eine Instanz ohne eingerichteten
Modell- oder Einbettungs-Provider. Sie startet und die Nicht-KI-Oberflächen
funktionieren; jede KI-Aktion sagt, dass kein Modell eingerichtet ist, und
verlinkt zu **Einstellungen → KI-Regeln**.

**Schreib-Workspace** — die dreispaltige Schreib-Oberfläche: Manuskript-Explorer,
Editor und Inspektor. Dort werden Szenen geschrieben und dort leben
Fortsetzung und Zen-Modus.

**Zen** — der Fokus-Raum, der den Rahmen des Schreib-Workspace ausblendet und
die Prosa, die Zähler, den Pomodoro, die Fokus-Voreinstellungen und die
Prompt-Leiste zeigt.
