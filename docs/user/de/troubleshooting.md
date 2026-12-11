# Fehlerbehebung

Die meisten Narrare-Fehler sagen in der Oberfläche, was falsch ist, und
bieten die Aktion an, die es behebt. Diese Seite behandelt die Fehler, die
die Umgebung um die Anwendung brauchen: Start, Browser-Origins, den geheimen
Schlüssel, Datenbank-Erweiterungen, Aktualisierungen und
Wiederherstellungen und die Modell-Grenze.

Die exakten Installations-Befehle und -Variablen stehen auf der
[Installationsseite](install.md); diese Seite zeigt dorthin, statt sie zu
wiederholen. Für eine Tour durch die Anwendung selbst siehe das
[Benutzerhandbuch](guide.md).

## Zuerst: Lies die Meldung und die Logs

Die Seite, die fehlschlug, nennt meist die Ursache: eine abgelehnte
Verbindung, eine fehlende Erweiterung, ein Schlüssel, den der Provider
ablehnte, oder ein Modell, das nicht mehr eingerichtet ist. Das Panel
**System-Diagnose** unter **Einstellungen → KI-Regeln** meldet den aktiven
Treiber und den letzten Modell-Test.

Das Log des Containers trägt die Start- und Anfrage-Fehler, die nie eine
Seite erreichen:

```bash
# compose
docker compose -f docker-compose.release.yml logs -f app

# Einzelcontainer
docker logs -f narrare
```

## Narrare startet nicht

Der Prozess verweigert beim Start, statt halb eingerichtet zu laufen. Prüfe
das Log auf die benannte Ursache:

- **Die Datenbank ist nicht erreichbar.** `NARRE_DB_HOST`, der Port, die
  Zugangsdaten oder das Container-Netz ist falsch. Bei der
  Compose-Installation ist die Datenbank Teil des Compose-Projekts; bei
  deiner eigenen Datenbank bestätige, dass die Adresse vom
  Narrare-Container aus erreichbar ist, nicht nur vom Host.
- **Eine erforderliche Erweiterung fehlt.** Narrare verweigert den Start und
  benennt die fehlende Erweiterung. Die Datenbank muss `vector`, `pg_trgm`
  und `unaccent` bereitstellen; ein schlichtes `postgres:17`-Image liefert
  kein pgvector mit. Der [Datenbank-Abschnitt](install.md#deine-eigene-datenbank)
  hat die Prüf-Abfrage und die Anforderung, dass der Datenbank-Benutzer
  Tabellen und Erweiterungen anlegen darf.
- **`NARRE_EMBEDDING_BATCH_SIZE` ist keine ganze Zahl von mindestens 1.** Der
  Wert wird beim Start mit der benannten Variable abgelehnt — statt eines
  bloßen Tracebacks oder, bei einer Zahl unter 1, eines lokalen Fehlers beim
  ersten Upload. Lasse ihn ungesetzt für den Standard von 16 Texten pro
  Anfrage.
- **`NARRE_EMBEDDING_DIMENSIONS` ist keine ganze Zahl von mindestens 1.** Der
  Wert wird beim Start mit der benannten Variable abgelehnt — statt eines
  bloßen Tracebacks oder, bei einer Zahl unter 1, einer Anbieter-Ablehnung
  beim ersten Upload. Lasse ihn ungesetzt, um die native Breite des Modells zu
  behalten.
- **`NARRE_LLM_PROVIDER=openai-compatible` ist halb eingerichtet.** Die
  Umgebungs-Ebene verweigert den Start, wenn `NARRE_LLM_MODEL` fehlt und wenn
  `NARRE_LLM_API_KEY` für einen Endpunkt auf einer anderen Maschine fehlt.
  Ein lokaler Server darf den Schlüssel auslassen. Der
  [Abschnitt zur Umgebungs-Ebene](install.md#chat-modelle-aus-der-umgebung)
  behandelt die vier Werte und warum ein LAN-Server seine eigene Basis-URL
  braucht.
- **Ein expliziter `fake`-Provider ohne den Entwicklungs-Schalter.** Narrare
  verweigert den Start und benennt `NARRE_ALLOW_FAKE`. Das ist der Überrest
  einer Installation, die mit noch gesetztem `NARRE_LLM_PROVIDER=fake` oder
  `NARRE_EMBEDDING_PROVIDER=fake` aktualisiert wurde: Entferne diese Werte,
  um ohne KI zu starten, oder setze den Schalter für die Entwicklung. Der
  [Aktualisierungs-Abschnitt](install.md#aktualisieren) hat die Details.
- **`NARRE_ALLOWED_ORIGINS` ist ungültig.** Ein fehlerhafter Origin stoppt den
  Start, statt jeden Browser-Write in einen 403 zu verwandeln. Ein Origin ist
  exakt `scheme://host[:port]`: kein Pfad, keine Abfrage, kein Fragment, kein
  abschließender Slash und keine Benutzer-Info. IPv6-Hosts behalten ihre
  Klammern.
- **Der Port ist bereits belegt.** Ändere `NARRE_PORT` in der Compose-`.env`
  oder den veröffentlichten Port des Einzelcontainers.
- **Das Backups-Verzeichnis ist nicht beschreibbar.** Behebe den Eigentümer
  oder das Mount; eine Aktualisierung kann ohne ihn ihren
  Vor-Aktualisierungs-Dump nicht nehmen.

## Jeder Browser-Write wird mit 403 abgelehnt

Eine zustandsändernde Browser-Anfrage muss einen erlaubten `Origin` tragen.
Sichere Lesezugriffe funktionieren weiterhin, weshalb die Oberfläche laden
kann, während Erstellen, Speichern, Einrichtung und andere Writes
fehlschlagen. Die API antwortet mit `403` und `cross-origin request
refused`.

Die Loopback-Origins auf den Ports 3100 und 8000 sind immer erlaubt. Jedes
andere Schema, jeder Host oder jeder veröffentlichte Port muss exakt benannt werden:

- eine LAN-Adresse: `NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000`;
- ein Reverse Proxy: sein eigener `https://…`-Origin;
- mehrere Origins: eine kommagetrennte Liste;
- IPv6: behalte die Klammern, zum Beispiel `http://[::1]:8000`.

Ein explizites `NARRE_ALLOWED_ORIGINS` in der Compose-Datei **ersetzt** den
Wert, den die Compose-Datei aus `NARRE_PORT` ableiten würde; nimm die
Loopback-Schreibweise, die du selbst nutzt, auf, wenn du es setzt. Bei
Unraid bleiben Einrichtung und jeder Browser-Write abgelehnt, bis das Feld
mit der Adresse übereinstimmt, die du tatsächlich öffnest. Die Abschnitte
[Compose](install.md#die-compose-installation), [eigene
Datenbank](install.md#deine-eigene-datenbank) und [Unraid](install.md#unraid)
haben das Feld im Kontext.

## Der geheime Schlüssel fehlt, wurde geändert oder ist verloren

`NARRE_SECRET_KEY` wird einmal erzeugt und bei den Backups gehalten. Er ist
der Verschlüsselungs-Schlüssel für Provider-Schlüssel, die in der Datenbank
statt in einem Schlüsselspeicher des Betriebssystems abgelegt sind.

- **Ein neuer Schlüssel macht alte hinterlegte Provider-Schlüssel unlesbar.**
  Der Provider existiert weiter, aber sein Schlüssel lässt sich nicht
  entschlüsseln. Stelle den alten Schlüssel wieder her oder ersetze den
  Provider-Schlüssel unter **Einstellungen → KI-Regeln**.
- **Eine wiederhergestellte Datenbank kann die Schlüsselspeicher-Seite
  verlieren.** Hat die ursprüngliche Installation einen Schlüssel im
  Schlüsselspeicher des Betriebssystems abgelegt, kann ihn eine
  Wiederherstellung auf einer anderen Maschine oder ein geleerter
  Schlüsselspeicher nicht hervorbringen. Gib den Schlüssel dieses Providers
  erneut ein.
- **Kein Schlüsselspeicher ist verfügbar.** Hat das Betriebssystem keinen
  nutzbaren Schlüsselspeicher und ist `NARRE_SECRET_KEY` ungesetzt, wird das
  Ablegen eines Provider-Schlüssels mit einer Meldung abgelehnt, die das
  Schlüsselspeicher-Problem benennt, niemals den Schlüssel. Setze den
  geheimen Schlüssel (die Installations-Anleitung erzeugt einen) oder mache
  einen Schlüsselspeicher verfügbar. Ein hinterlegter Schlüssel, der nicht
  mehr gelesen werden kann, ist der andere Fehler: Diese Meldung benennt
  die Provider-Zeile, immer noch niemals den Schlüssel.

Ein fehlender Schlüssel löscht niemals einen Entwurf. Nur die
Provider-Einrichtung ist betroffen.

## Datenbank-Erweiterungen

Narrare braucht `vector`, `pg_trgm` und `unaccent`. Fehlt eine, verweigert
es beim Start und benennt sie; es läuft nicht halb eingerichtet. Der
Datenbank-Benutzer muss die Erweiterungen anlegen dürfen, und der Server
muss sie tatsächlich mitliefern. Nutze ein pgvector-Image oder installiere
die Erweiterung in deine PostgreSQL, wie unter [deine eigene
Datenbank](install.md#deine-eigene-datenbank) beschrieben.

## Aktualisieren, Dump und Wiederherstellen

Narrare migriert sein eigenes Schema beim Start. Bevor es ausstehende
Revisionen anwendet, schreibt es einen `pg_dump` nach `/backups`, aber nur,
wenn die Datenbank bereits Tabellen hält. Dieser Dump ist ein
Sicherheitsnetz, kein Backup-Plan: Nimm deine eigene Kopie vor einer
Aktualisierung.

- **Ein fehlgeschlagener Dump stoppt die Aktualisierung.** Kann der Dump
  nicht schreiben — ein falscher Eigentümer auf `/backups`, eine volle
  Platte — verweigert Narrare die Migration und benennt den Pfad. Behebe die
  Ursache und starte den Container erneut; das Schema ist unverändert.
- **Das Backups-Volume ist das Backup.** In der Compose-Installation ist es
  das Volume `backups`; im Einzelcontainer das bei `/backups` gemountete
  Verzeichnis. Eine Kopie dieses Volumes (und des Datenbank-Volumes) ist ein
  vollständiges Backup.
- **Stelle in die Datenbank wieder her, die du überschreiben willst.** Der
  Dump ist ein `pg_dump`-Custom-Archiv. Stelle ihn mit dem `pg_restore` des
  Images wieder her, das Version 18 ist und jeden Server ab 16 liest.
  `--clean` ersetzt, was der Dump enthält.

Die exakten Befehle und der Name des Compose-Netzes stehen unter
[Aktualisieren](install.md#aktualisieren) und
[Wiederherstellen](install.md#wiederherstellen).

## Der Provider antwortet nicht

Der Fehlertext nennt meist, welcher dieser Fälle eintrat:

- **„Der Endpunkt ist nicht erreichbar."** Prüfe die Basis-URL und ob der
  Dienst läuft. Läuft Narrare in einem Container und das Modell auf dem
  Host, zeigt `localhost` auf den Container; nutze eine Adresse, die der
  Container erreichen kann — die mitgelieferten Installationen bilden den
  Host als `host.docker.internal` ab, und bei Unraid behält ein vorhandener
  Container seine gespeicherten `ExtraParams` über Image-Aktualisierungen
  hinweg, sodass dieser Name erst auflöst, wenn der Container aus der
  aktualisierten Vorlage neu angelegt wird.
- **„Der Provider hat den hinterlegten Schlüssel nicht akzeptiert."** Ersetze
  den Schlüssel des Providers unter **Einstellungen → KI-Regeln**. Der
  hinterlegte Schlüssel wird niemals wieder gezeigt.
- **„Für den Provider dieser Aufgabe ist kein Schlüssel hinterlegt."** Der
  Schlüssel wurde entfernt, der Schlüsselspeicher wurde geleert, oder
  `NARRE_SECRET_KEY` wurde geändert. Gib ihn erneut ein.
- **„Der sichere Schlüsselspeicher des Systems hat die Anfrage abgelehnt."**
  Kein nutzbarer Schlüsselspeicher und kein geheimer Schlüssel sind
  eingerichtet; siehe [den Abschnitt zum geheimen
  Schlüssel](#der-geheime-schlüssel-fehlt-wurde-geändert-oder-ist-verloren).
- **„Der Provider hat versagt."** Der Provider antwortete mit einem Fehler.
  Versuche es erneut und prüfe dann den eigenen Status oder das Kontingent
  des Providers.

**Verbindung testen** auf einer Modell-Karte fragt den Endpunkt direkt ab
und meldet die Latenz oder den Fehlercode. Ein fehlgeschlagener Test
bedeutet Adresse, Schlüssel oder Provider, nicht das Manuskript.

## KI ist ausgeschaltet

**„KI ist für dieses Konto ausgeschaltet. Der Weg zurück führt über
Einstellungen → KI-Regeln."** Der Fortsetzungs-Chip liest „KI ist
ausgeschaltet"; die KI-Regeln-Karte trägt denselben Titel. Das ist der
eigene Schalter des Benutzers, keine kaputte Einrichtung: Jede KI-Aktion
verweigert mit derselben Meldung — Fortsetzung, Extraktion,
Konsistenzprüfung, Interview und Quellensuche sind ausgeschaltet, bis du sie
wieder einschaltest.

Die Behebung ist der Schalter selbst. Öffne **Einstellungen → KI-Regeln**;
die Treiber-Karte im Abschnitt **System-Diagnose** liest **KI wieder
einschalten**. Das Einschalten braucht keine
Bestätigung. Ist noch kein Provider eingerichtet, liest die Karte dann
**Kein Modell eingerichtet** und verlinkt zum Provider-Abschnitt, wo ein
Provider und ein Modell hinzugefügt werden. KI wieder auszuschalten geht
durch dieselbe Bestätigung wie die Projekt-Einrichtung („Ohne KI
fortfahren?").

Eine frische Installation erreicht diesen Zustand absichtlich: Der Link
**Ohne KI fortfahren** des Einrichtungs-Assistenten
stellt die Instanz nach einer Bestätigung ohne KI ein, und derselbe
Schalter ist ihr Weg zurück.

## Ein Modell oder eine Aufgabe ist nicht eingerichtet

- **„Für diese Aufgabe ist noch kein Provider eingerichtet."** Weise der
  Aufgabe unter **Einstellungen → KI-Regeln → Kaskadierte Modell-Zuweisung
  nach Aufgaben** ein Modell zu, oder richte zuerst einen Provider und ein
  Modell ein.
- **Kein Einbettungsmodell ist eingerichtet.** Eine Quelle hochzuladen, zu
  suchen und Chat-Zitate sagen das und verlinken zu **Einstellungen →
  KI-Regeln**. Die Instanz startet dennoch.
- **„Das Modell dieser Aufgabe ist nicht mehr eingerichtet."** Das Modell
  wurde gelöscht oder sein Provider wurde entfernt. Registriere es erneut
  oder zeige die Aufgabe auf ein anderes Modell. Eine Aufgabe ohne
  Zuweisung folgt der Kaskade.
- **„An diesem Provider hängen noch Modelle."** Bewege oder lösche diese
  Modelle, bevor du den Provider löschst.
- **„Das ist das Standardmodell."** Mache ein anderes Modell zum Standard,
  bevor du dieses löschst.

Ganz ohne Provider ist der Start gültig und erscheint jede KI-Aktion als
nicht eingerichtet, mit einem Link zu **Einstellungen → KI-Regeln**. Die
Nicht-KI-Oberflächen funktionieren weiter; richte einen echten Endpunkt ein,
wenn du echte Modell-Ausgaben willst.

## Rate-Limits

**„Zu viele Anfragen in kurzer Folge."** Warte das Intervall ab, das die
Meldung nennt, oder bis sich das Kontingent des Providers zurückgesetzt hat.
Der Live-Test des Prompt-Editors erlaubt einen Lauf pro 30-Sekunden-Fenster;
ein zweiter sofortiger Lauf wird abgelehnt, statt gesendet zu werden. Ein
Provider kann außerdem unabhängig von Narrare ein Ratenlimit setzen. Kein Entwurf
geht durch eine Raten-Limit-Ablehnung verloren.

## Das Einbettungsmodell hat sich geändert

Die Quellen-Seite sagt „Das Einbettungsprofil hat gewechselt." und markiert
die betroffenen Dokumente als „Auf altem Stand": Sie sind von Suche und Chat
ausgeschlossen, bis sie verschoben werden. Das ist Absicht — Vektoren, die
ein Modell erzeugt hat, lassen sich nicht mit Vektoren eines anderen
vergleichen — und nichts geht verloren: Die Dokumente und ihre Texte sind
weiterhin da, und der Upload funktioniert weiter.

War der Wechsel ein in der Anwendung aktiviertes Profil, ist die Behebung
die der Anwendung selbst: Drücke **Neu einbetten (n)** auf der
Quellen-Seite — oder **Erneut starten** im Einbettungs-Abschnitt nach einem
Stopp — und der Hintergrund-Job bettet die veralteten Dokumente einzeln in
die Generation des aktiven Profils neu ein, jedes verschobene Dokument sofort
wieder durchsuchbar. Nichts wird erneut hochgeladen.

Ein geändertes Umgebungs-Modell ist die Ausnahme. *(2026-12-06: Die
Installation macht diesen Tausch selbst.)* Die Anwendung verwaltet ein über
`NARRE_EMBEDDING_*` gesetztes Modell nicht — es zu ändern markiert kein
Dokument und startet keinen Job. Der Reparatur-Weg ist dennoch die
Anwendung: Aktiviere ein Profil unter **Einstellungen → KI-Regeln →
Einbettung** — jedes Umgebungs-Dokument zählt dann veraltet, und der
Hintergrund-Job bewegt den Korpus in die Generation dieses Profils. Auf der
Umgebungs-Ebene belassen gelten die alten Regeln: Eine Breitenänderung
verweigert Suche und Upload rund, und ein Tausch gleicher Breite vermischt
zwei Modelle still. Der Rest der Anwendung ist unberührt.

Wähle für eine neue Instanz das Modell vor dem ersten Upload:
`granite-embedding:278m` hat die beste Erste-Treffer-Rate gemessen (R@1
0.833), und der [Einbettungs-Abschnitt](install.md#einbettungen) hat die
Einstellungen und den Bericht.

## Die Oberfläche meldet den lokalen Dienst als nicht erreichbar

Eine Seite, die die API nicht erreichen kann, sagt das und hält deinen Text,
wo er ist:

- **Das Bücherregal konnte nicht geladen werden.** Der lokale Dienst
  antwortet nicht. Prüfe, ob der Container läuft, und versuche es dann
  erneut.
- **Automatische Sicherung fehlgeschlagen.** Die Wörter bleiben im Editor,
  bis ein erneuter Versuch gelingt. Der Speicher-Indikator der Shell sagt
  **Sicherung fehlgeschlagen**; ein Szenenwechsel oder Routenwechsel fragt,
  bevor er den ungesicherten Entwurf verwirft.
- **Eine Fortsetzung schlug fehl.** Die vorhandene Prosa bleibt unberührt;
  **Erneut versuchen** startet einen neuen Versuch.
- **Eine Änderung geschah anderswo.** Eine Meldung, dass sich die Struktur
  oder der Datensatz in einem anderen Fenster geändert hat, bedeutet, dass
  die Seite eine ältere Kopie hält. Lade die frische Kopie und wiederhole die
  Änderung.
