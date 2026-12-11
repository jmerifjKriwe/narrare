# Import und Export

Narrare kann ein Buch als tragbares Archiv aus einer Instanz herausnehmen,
und ein Betreiber kann ein solches Archiv über die API in eine andere
Instanz einbringen. Nur der Weg hinaus hat eine Tür in der Oberfläche:
**Es gibt keinen Import-Knopf in diesem Build.** Aus dem Regal zu exportieren
ist der normale Benutzer-Weg; zu importieren und auf dem Server in ein
Verzeichnis zu exportieren sind unten beschriebene Betreiber-Aktionen.

## Ein Manuskript exportieren

Öffne das Schnell-Menü eines Buches im Bücherregal — aus dem Regal-Helden
oder einer Buch-Karte — und wähle **Exportieren**. Das Buch lädt als
ZIP-Datei namens `<title-slug>.zip` herunter (der Slug seines Titels),
und die Letzter-Export-Zeile des Menüs zeigt das Export-Datum.

Das Archiv hält das ganze Buch im Austausch-Format von Narrare: einen
`metadata.json`-Index (Titel, Autor, Genre, Klappentext und Sprache, wenn
vorhanden — plus ein nur zur Anzeige dienendes `title_en`, wenn vorhanden —
die Kapitel in ihrer Reihenfolge und die Beziehungen zwischen
Wissensbasis-Einträgen nach Name), eine Markdown-Datei pro Kapitel unter
`chapters/`, deren Frontmatter Titel und Position des Kapitels trägt und
seine `id` und seinen `updated`-Stempel, wenn es sie hat, und eine
Markdown-Datei pro Wissensbasis-Eintrag unter `kb/`, deren Frontmatter Typ,
Name, Aliasse und Schlagworte trägt, ebenso mit `id` und `updated`, wenn
vorhanden. Sonst wird nichts gepackt: Die ZIP ist der Text des Buches und
seine Wissens-Einträge, außerhalb von Narrare als schlichte Dateien lesbar.

## Ein Projekt zwischen Instanzen verschieben

Ein Projekt zu verschieben bedeutet, es auf der Quell-Instanz zu exportieren
und das Archiv auf der Ziel-Instanz zu importieren. Die Export-Hälfte ist
der Regal-Download oben; auf einem Server, den du kontrollierst, kannst du
auch direkt in ein Verzeichnis exportieren.

### Server-Pfade in der paketierten Installation

Ein Server-Pfad ist ein Pfad, wie er im Container von Narrare gesehen wird,
kein Pfad auf dem Host. Das paketierte Image läuft als UID 99 (GID 100), und
die Release-Compose-Datei mountet nur das Volume `backups` unter `/backups`
und das Volume `models` unter `/var/lib/narrare/models`: Es gibt kein
allgemeines Datenverzeichnis für Archive, und ein Verzeichnis, das nur auf
dem Host existiert, ist für die API unsichtbar. Ein Pfad-Export in einen
nicht gemounteten, nicht beschreibbaren Ort wird als nicht beschreibbar
abgelehnt, und ein Pfad-Import von dort wird als nicht lesbares Verzeichnis
abgelehnt. Mounte ein eigenes Archiv-Verzeichnis, bevor du den Pfad-Modus
nutzt:

Lege das Verzeichnis auf dem Host mit UID 99 (GID 100) des Containers als
Eigentümer an, sodass Narrare Exporte hineinschreiben und Importe daraus
lesen kann — zum Beispiel mit
`install -d -o 99 -g 100 /srv/narrare/archives`, ausgeführt von einem
Benutzer, der diese Eigentümerschaft übertragen darf — und füge dann diese Zeile
zur `volumes`-Liste des `app`-Service in `docker-compose.release.yml` hinzu,
neben die bestehenden `backups`- und `models`-Zeilen:

```yaml
      - /srv/narrare/archives:/archives
```

Das Bearbeiten der Compose-Datei allein mountet nichts im laufenden
Container. Wende die Änderung an — zum Beispiel mit
`docker compose -f docker-compose.release.yml up -d`, wie in der
Installationsanleitung — sodass der Container des `app`-Services mit dem
zusätzlichen Volume neu erstellt wird, bevor du die Archiv-Beispiele
unten nutzt.

Für den Einzelcontainer erstelle ihn neu und übergib stattdessen
`-v /srv/narrare/archives:/archives`; ein laufender Container kann keinen
zusätzlichen Mount erhalten. Die unten verwendeten Container-Pfade
— `/archives/exports/…` und `/archives/imports/…` — sind dann dieselben
Verzeichnisse auf dem Host unter `/srv/narrare/archives/…`: Hole einen
Pfad-Export dort ab und lege ein Import-Verzeichnis dort ab, lesbar für
UID 99. Außerhalb eines Containers nutze anstelle des gemounteten
`/archives` jedes beliebige Verzeichnis, in das der Narrare-Prozess
schreiben (Export) oder aus dem er lesen (Import) kann.

Auf einem Server mit diesem Mount kannst du direkt in ein Verzeichnis
exportieren:

```bash
curl -X POST http://localhost:8000/api/writing/novels/<novel_id>/export \
  -H 'Content-Type: application/json' \
  -d '{"mode": "path", "path": "/archives/exports/my-book"}'
```

Der Pfad-Modus antwortet mit einer JSON-Quittung, die das geschriebene
Verzeichnis benennt und wie viele Kapitel und Einträge es hält. Das Ziel
darf noch keine Dateien halten: Ein vorhandenes nichtleeres Verzeichnis wird
abgelehnt, statt überschrieben zu werden, sodass ein Export niemals schrumpft,
was ein früherer schrieb.

Die Import-Hälfte hat keine Oberfläche in der Schnittstelle — sie ist ein
API-Aufruf. Als Upload, der ein neues Buch anlegt:

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F archive=@my-book.zip
```

Stattdessen aus einem serverseitigen Verzeichnis mit demselben Layout —
lege das exportierte Verzeichnis auf dem Host unter
`/srv/narrare/archives/imports/my-book` ab, lesbar für UID 99, und benenne
seinen Container-Pfad:

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F path=/archives/imports/my-book
```

Ein vorhandenes Buch zu benennen führt das Archiv in es zusammen, statt ein
neues anzulegen — füge `novel_id` zu beiden Formen hinzu:

```bash
curl -X POST http://localhost:8000/api/writing/novels/import \
  -F archive=@my-book.zip -F novel_id=<existing_novel_id>
```

Genau eine Quelle ist erforderlich — ein `archive`-Upload oder ein
Server-`path`, nicht beide. Ohne `novel_id` wird das Archiv ein neues Buch;
mit ihm führen seine Kapitel und Einträge in das benannte Buch zusammen. Ein
erfolgreicher Import antwortet mit `201` und einem Bericht darüber, was neu,
überarbeitet, bereits aktuell, umbenannt oder als Konflikt abgelehnt war.

Zwei Größen-Limits binden einen Import, und sie messen Verschiedenes. Eine
hochgeladene Archiv-Datei darf höchstens 20.000.000 Bytes groß sein; größere
Uploads werden vor dem Parsen mit `413` abgelehnt. Was auch immer die Quelle
ist, die Dateien des Archivs dürfen zusammen auf höchstens 100.000.000 Bytes
expandieren — eine ZIP aus größtenteils Text kann weit über ihre hochgeladene
Größe hinaus expandieren, also wird die expandierte Summe gesondert gedeckelt
und beim Überschreiten namentlich abgelehnt.

Die Ablehnungen, denen ein Betreiber beim Import begegnet:

- `404` — das von `novel_id` benannte Zusammenführungs-Ziel existiert nicht
  oder gehört nicht dir.
- `409` — `setup required`: Ein Neu-Buch-Import kam an, bevor die
  Ersteinrichtung den Benutzer angelegt hatte, dem seine Zeilen gehören.
  Beende die Einrichtung und versuche es dann erneut.
- `413` — das hochgeladene Archiv ist größer als 20.000.000 Bytes; das Limit
  gilt für die Archiv-Datei selbst, und dasselbe Buch erneut zu exportieren
  gibt dasselbe Archiv, es bleibt also über dem Limit. Lege das exportierte
  Verzeichnis in das gemountete Archiv-Verzeichnis der Ziel-Instanz — auf
  dem Host unter `/srv/narrare/archives/imports/…`, im Container benannt als
  `/archives/imports/…`, wie in dem oben stehenden Abschnitt
  [Server-Pfade in der paketierten Installation](#server-pfade-in-der-paketierten-installation)
  — und importiere es stattdessen über jenen Server-Pfad: Die 20-MB-Prüfung
  gilt nur für Uploads, während die Deckelung von 100.000.000 Bytes für
  Expandiertes weiterhin gilt.
- `422` — die Anfrage oder das Archiv ist schuld, und der Body sagt, welches:
  ein benanntes Feld, wenn von `archive`/`path` beide oder keines gegeben
  waren oder der Server-Pfad kein lesbares Verzeichnis ist, oder die
  beanstandete Archiv-Datei mit dem Grund, wenn das Archiv unlesbar oder
  fehlerhaft ist — einschließlich einer, deren Dateien über 100.000.000 Bytes
  hinaus expandieren.

Bei einem Pfad-Export sind die passenden Ablehnungen `404` für ein Buch, das
nicht existiert, `409` mit dem Code `target_not_empty`, wenn das
Ziel-Verzeichnis bereits Dateien hält, und `422`, das das Feld `path` benennt,
wenn kein Pfad gegeben ist, der Pfad nicht beschreibbar ist oder er eine
vorhandene Datei benennt. Ein Ziel-Verzeichnis, das noch nicht existiert, wird
angelegt.

## Was das nicht ist

Diese Seite handelt vom Verschieben eines Narrare-Projekt-Archivs zwischen
Instanzen. Sie ist kein Manuskript-Import: Ein vorhandenes Manuskript in ein
neues Buch einzubringen ist eine separate Funktion, die dieser Build noch
nicht zeigt — **Bestehendes Manuskript mitbringen** des
Einrichtungs-Assistenten bleibt deaktiviert und sagt das auch, wie der
[Einrichtungs-Abschnitt des Benutzerhandbuchs](guide.md#erster-start-der-einrichtungs-assistent)
festhält. Ein Archiv-Import erwartet Narrarres eigenes Format, das ein Export
schreibt; er liest keine lose Manuskript-Datei.
