# Narrare installieren

Narrare ist ein Container-Image. Es liefert die Oberfläche und die API auf
Port `8000` aus und braucht eine PostgreSQL mit der Erweiterung `vector`.
Woher diese Datenbank kommt, ist die einzige zu treffende Wahl:

| Deine Situation | Nimm |
| --- | --- |
| Du willst es in einer Minute laufen haben | [die Compose-Installation](#die-compose-installation) — die Datenbank kommt mit |
| Du betreibst bereits eine Postgres | [deine eigene Datenbank](#deine-eigene-datenbank) — ein Container, vier Werte |
| Du betreibst Unraid | [Unraid](#unraid) — eine Vorlage, ein Container |

Nach der Installation behandelt das [Benutzerhandbuch](guide.md) die
Anwendung selbst. Wird ein Start, ein Browser-Write oder eine Aktualisierung
abgelehnt, nennt die [Fehlerbehebungs-Seite](troubleshooting.md) die Ursache.

Jeder Weg braucht ein Geheimnis und ein beschreibbares Verzeichnis:

```bash
# Erzeuge den Schlüssel einmal. Er verschlüsselt die Provider-Schlüssel, die
# du in der Anwendung speicherst — im Einrichtungs-Assistenten oder unter
# Einstellungen → KI-Regeln. Ein neuer Schlüssel macht die alten unlesbar,
# also halte ihn bei deinen Backups.
docker run --rm --entrypoint /app/.venv/bin/python \
  ghcr.io/jmerifjkriwe/narrare:latest \
  -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

KI ist optional, und der erste Start fragt selbst danach: Der
Verbindungsschritt („Verbindung") des Einrichtungs-Assistenten nimmt ein
Sprachmodell — eine Voreinstellung oder deinen eigenen Endpunkt-Eintrag —
und ein Einbettungsmodell für die Quellensuche: entweder einen Katalog-Download,
der sich hinter der Gemma-Lizenz-Checkbox freischaltet, oder deinen eigenen
Endpunkt. Beide Verbindungen werden getestet, bevor der Assistent
fortfährt. Der ausdrückliche Weg vorbei ist „Ohne KI fortfahren": Nach einer
Bestätigung stellt er die Instanz ohne KI ein, und jede KI-Aktion bleibt
ausgeschaltet, bis du KI unter **Einstellungen → KI-Regeln** wieder
einschaltest. Ein Schlüssel, den du im Assistenten eingibst, braucht einen
Ablageort: den Schlüsselspeicher des Betriebssystems, wenn einer verfügbar
ist, sonst die Verschlüsselung mit `NARRE_SECRET_KEY` — mit beidem nicht
verweigert die Einrichtung den Schlüssel und benennt, was fehlt. Modelle
lassen sich auch nach dem ersten Start unter **Einstellungen → KI-Regeln**
hinzufügen oder ändern; der Abschnitt [Einbettungen](#einbettungen) erklärt
die Einbettungs-Seite, und die Umgebungsvariablen unten bleiben die
headlose Alternative.

## Die Compose-Installation

Für eine Maschine ohne eigene PostgreSQL. Lade
`docker-compose.release.yml` aus der Wurzel des Repos herunter, lege sie in
ein leeres Verzeichnis und schreibe eine `.env` daneben:

```dotenv
NARRE_SECRET_KEY=<der oben erzeugte Schlüssel>
# Optional: Ändere den Port oder die Datenbank-Zugangsdaten.
# NARRE_PORT=8000
# NARRE_DB_PASSWORD=narrare
# KI ist optional. Der Einrichtungs-Assistent fragt beim ersten Start nach den
# Modellen; diese Variablen richten stattdessen eines headlos ein. Lasse sie
# ungesetzt und richte ein Modell nach dem ersten Start in Einstellungen →
# KI-Regeln ein.
# Ein Einbettungsmodell kann hier auch benannt werden — siehe Einbettungen unten.
# NARRE_EMBEDDING_PROVIDER=openai-compatible
# NARRE_EMBEDDING_MODEL=...
# Ein Nicht-Loopback-Hostname oder eine LAN-IP, oder ein Reverse Proxy, muss
# außerdem als Browser-Origin benannt werden (scheme://host[:port]; IPv6 in
# Klammern):
# NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000
```

```bash
docker compose -f docker-compose.release.yml up -d
```

Ist `NARRE_ALLOWED_ORIGINS` ungesetzt, leitet die Compose-Datei sie aus
`NARRE_PORT` für beide Loopback-Schreibweisen ab, sodass geänderte Ports
lokale Browser-Writes weiter funktionieren. Ein explizites
`NARRE_ALLOWED_ORIGINS` **ersetzt** diese abgeleitete Liste: Nimm
`http://localhost:<NARRE_PORT>` und `http://127.0.0.1:<NARRE_PORT>` selbst
auf, wenn Loopback-Zugriff auf einem eigenen Port gewollt ist, plus jeden
Nicht-Loopback-Hostnamen oder jede LAN-IP (zum Beispiel
`http://192.168.1.50:8000`) oder Reverse-Proxy-Origin
(`scheme://host[:port]`, kommagetrennt für mehrere; IPv6-Hosts behalten ihre
Klammern, zum Beispiel `http://[::1]:8000`).

`NARRE_IMAGE` in `.env` pinnt das Image; lasse es weg, und es folgt
`ghcr.io/jmerifjkriwe/narrare:latest`. Um einen exakten Build zu pinnen, ziehe
ihn per Digest, wenn die Release-Notizen einen verzeichnen — tag-gebaute
Releases ab v0.6.2 verzeichnen den Digest des aus ihrem Tag gebauten und vor
der Veröffentlichung geprüften Images — mit
`docker pull ghcr.io/jmerifjkriwe/narrare@sha256:…`, und setze `NARRE_IMAGE`
auf diesen Digest. v0.6.0 und v0.6.1 verzeichnen keinen Digest.

Öffne <http://localhost:8000> (oder den Port, den du als `NARRE_PORT` gesetzt
hast). Zwei Volumes werden angelegt: `pgdata` hält die Datenbank, `backups`
hält den Dump, der vor jeder Schema-Aktualisierung genommen wird. Beide
gehören dir — eine Kopie von ihnen ist ein vollständiges Backup.

## Deine eigene Datenbank

Ein Container. Narrare spricht mit der Datenbank über sechs Variablen, von
denen drei erforderlich sind:

| Variable | Bedeutung |
| --- | --- |
| `NARRE_DB_HOST` | Hostname oder IP des Servers, wie vom Container aus gesehen |
| `NARRE_DB_NAME` | eine vorhandene, leere Datenbank |
| `NARRE_DB_USER` | ein Benutzer, der darin Tabellen **und Erweiterungen** anlegen darf |
| `NARRE_DB_PASSWORD` | optional; ein Server mit Trust-Authentifizierung braucht keines |
| `NARRE_DB_PORT` | optional, Standard `5432` |
| `NARRE_DB_SSLMODE` | optional: `disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full` |

`NARRE_DATABASE_URL` (eine vollständige URL) überschreibt alle sechs, wenn du
einen Wert lieber hast.

**Die Datenbank muss `vector`, `pg_trgm` und `unaccent` bereitstellen
können.** Ein schlichtes `postgres:17`-Image kann das nicht: Es liefert kein
pgvector mit. Prüfe, bevor du startest:

```sql
SELECT name FROM pg_available_extensions WHERE name IN ('vector', 'pg_trgm', 'unaccent');
```

Drei Zeilen bedeuten, Narrare kann starten. Wird Narrare angewiesen, gegen
einen Server zu starten, der sie nicht bereitstellen kann, verweigert es beim
Start und benennt die fehlende Erweiterung; es läuft nicht halb eingerichtet.

```bash
docker run -d --name narrare --restart unless-stopped -p 8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e NARRE_DB_HOST=192.168.1.10 \
  -e NARRE_DB_NAME=narrare \
  -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD='…' \
  -e NARRE_SECRET_KEY='…' \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare:latest
```

Erreichst du es über einen Nicht-Loopback-Hostnamen oder eine LAN-IP (zum
Beispiel `http://192.168.1.50:8000`) oder über einen Reverse Proxy, füge
`-e NARRE_ALLOWED_ORIGINS=http://192.168.1.50:8000` hinzu: Zustandsändernde
Browser-Anfragen werden abgelehnt, sofern ihr `Origin` nicht erlaubt ist,
und die Loopback-Origins auf den Ports 3100 und 8000 sind die einzigen
Standards. Ein Reverse Proxy nutzt seinen eigenen `https://…`-Origin —
siehe [Reverse Proxy und TLS](reverse-proxy.md), wie du einen
TLS-terminierenden, authentifizierenden Proxy vor Narrare setzt. Jeder
veröffentlichte Port außer 8000 ändert den Browser-Origin; setze
`NARRE_ALLOWED_ORIGINS=http://<host>:<port>` entsprechend.

## Die Release-Prüfung

Narrare kann dir sagen, wann ein neueres Release existiert. Sie ist optional,
und zwei Variablen steuern sie:

| Variable | Bedeutung |
| --- | --- |
| `NARRE_UPDATE_CHECK_URL` | optional; die Release-Quelle. Setze sie auf `off`, um die Prüfung abzuschalten |
| `NARRE_UPDATE_CHECK_CACHE_SECONDS` | optional; wie lange eine Antwort gecacht wird, Standard `3600`. `0` schaltet den Cache ab |

Die Compose-Installation leitet beide aus `.env` weiter, mit der öffentlichen
Release-URL und einer Stunde als ihren Standards.

## Einbettungen

Dokumentensuche und Chat-Zitate werden von einem Einbettungsmodell gerankt.
Es ist optional: Ohne eines startet Narrare, und Suche, Upload und
Chat-Zitate sagen, dass kein Einbettungsmodell eingerichtet ist, und
verlinken zu **Einstellungen → KI-Regeln**. Der normale Weg ist ein Profil
in der Anwendung: **Einstellungen → KI-Regeln → Einbettung** listet den
Katalog, lädt einen Eintrag in das Modell-Verzeichnis herunter — jede Karte
nennt zuerst ihr RAM- und Platten-Minimum, und der Download verweigert eine
Platte, die ihn nicht halten kann — und aktiviert das Profil. Die
Umgebungsvariablen unten sind die headlose Alternative: eine Installation,
die vor dem ersten Start eingerichtet wird, oder ohne einen Browser zur
Hand.

- `fake` ist ein Entwicklungs-Werkzeug für Tests und schlüssellose Demos. Es
  braucht keinen Schlüssel und ist deterministisch, aber es trifft Wörter,
  nicht Bedeutung; es läuft nur mit `NARRE_ALLOW_FAKE=1`, niemals in einer
  normalen Installation.
- `openai-compatible` nutzt ein echtes Modell über die OpenAI-förmige
  `/embeddings`-API. Es braucht `NARRE_EMBEDDING_MODEL`; ein ferner Endpunkt
  braucht außerdem `NARRE_EMBEDDING_API_KEY`, während ein Server auf dieser
  Maschine keines braucht. `NARRE_EMBEDDING_BASE_URL` hat den Standard
  `https://api.openai.com/v1`, und `NARRE_EMBEDDING_DIMENSIONS` bittet einen
  Anbieter, der Kürzung unterstützt, optional um weniger als die nativen Dimensionen
  des Modells. `NARRE_EMBEDDING_BATCH_SIZE` legt fest, wie viele Texte eine
  Anfrage trägt; 16 ist ein Ausgangspunkt — senke ihn, wenn dein Modell
  langsam ist.

`openai-compatible` erreicht ein Modell über einen Endpunkt, den du betreibst
oder mietest: Ollama, llama.cpp, vLLM oder eine Cloud-API. Das Modell, das
in unserem [Einbettungs-Benchmark](../../superpowers/reports/embedding-eval/RESULTS.md)
auf dem v2-Korpus am besten gemessen hat, ist `granite-embedding:278m`: R@1
0.833 bei 768 Dimensionen und die kleinste gemessene Parameterzahl auf diesem
Korpus. Eine Endpunkt-Einrichtung, die es ausliefert:

```dotenv
NARRE_EMBEDDING_PROVIDER=openai-compatible
NARRE_EMBEDDING_BASE_URL=http://192.168.1.20:11434/v1
NARRE_EMBEDDING_MODEL=granite-embedding:278m
# Ein Container erreicht den Endpunkt-Host über eine Adresse wie diese;
# innerhalb des Containers ist 127.0.0.1 der Container selbst. Jeder
# Nicht-Loopback-Host braucht einen Schlüssel, auch wenn der Server seinen
# Wert ignoriert. Ohne Container braucht http://127.0.0.1:11434/v1 keinen.
NARRE_EMBEDDING_API_KEY=local-model
```

Das sind Einstellungen für einen eigenen Endpunkt; nichts hier ist ein
Standard. Ohne `NARRE_EMBEDDING_PROVIDER` startet die Instanz
uneingerichtet, und die KI-Oberflächen, die einbetten, sagen das auch.

Die Compose-Installation leitet alle sechs Einstellungen aus `.env` weiter;
der Einzelcontainer nimmt sie als `-e`-Flags. Ein Korpus gehört zu einer
Generation, und ein Profilwechsel in der Anwendung ist der Wechsel zwischen
Generationen: Ein anderes Profil zu aktivieren markiert jedes Dokument des
alten als veraltet — von Suche und Chat ausgeschlossen, in der veralteten
Zahl des Abschnitts gezählt — und der Hintergrund-Neueinbettungs-Job bewegt
sie nacheinander in die neue Generation, jedes bewegte Dokument sofort wieder
durchsuchbar. Der Job startet in der Anwendung, über die Schaltfläche
**Neu einbetten (n)** der Quellen-Seite oder den Einbettungs-Abschnitt
selbst; nichts wird erneut hochgeladen.

*(2026-12-06: Ein geändertes Umgebungs-Modell ist der eigene Tausch der
Installation.)* Die Anwendung verwaltet ein über `NARRE_EMBEDDING_*` gesetztes
Modell nicht — kein Profil deckt es ab und kein Job folgt einer Änderung. Der
Reparatur-Weg ist dennoch die Anwendung: Aktiviere ein Profil unter
**Einstellungen → KI-Regeln → Einbettung**, jedes Umgebungs-Dokument zählt
veraltet, und der Hintergrund-Job bewegt den Korpus in die Generation dieses
Profils. Auf der Umgebungs-Ebene belassen gelten die alten Regeln: Eine
Breitenänderung verweigert Suche und Upload rund, und zwei Modelle gleicher
Breite sind für den Wächter ununterscheidbar, sodass ein Tausch gleicher
Breite ihre Vektoren still vermischt — der Profil-Weg hat keine solche
Blindstelle, weil jedes Profil seine eigene Generation ist.

## Chat-Modelle aus der Umgebung

Ein unter **Einstellungen → KI-Regeln** eingerichtetes Modell ist der normale
Weg. Die Umgebungs-Ebene ist eine Alternative für eine headlose Installation:
Sie liest `NARRE_LLM_PROVIDER` und, wenn er `openai-compatible` benennt, den
Endpunkt darunter. Mit keinem von beiden startet die Instanz uneingerichtet,
und jede KI-Aktion sagt, dass kein Modell eingerichtet ist, und verlinkt zu
**Einstellungen → KI-Regeln**. Der eigene Schalter des Benutzers liest vor
dieser Ebene: Eine mit „Ohne KI fortfahren" eingerichtete Instanz hält jedes
Modell aus — auch ein umgebungskonfiguriertes — bis KI unter
**Einstellungen → KI-Regeln** wieder eingeschaltet wird.

```dotenv
NARRE_LLM_PROVIDER=openai-compatible
NARRE_LLM_BASE_URL=http://192.168.1.20:11434/v1
NARRE_LLM_MODEL=llama3.1
# Jeder Nicht-Loopback-Host braucht auf dieser Ebene einen Schlüssel, auch
# wenn der Server seinen Wert ignoriert; nur localhost, 127.0.0.1, ::1 und
# host.docker.internal dürfen ihn auslassen.
NARRE_LLM_API_KEY=local-model
```

Die Compose-Installation leitet alle vier Werte aus `.env` weiter; der
Einzelcontainer nimmt sie als `-e`-Flags. `NARRE_LLM_BASE_URL` hat den
Standard `https://api.openai.com/v1` — richtig für einen Cloud-Anbieter,
falsch für einen LAN-Server. `NARRE_LLM_MODEL` ist erforderlich, sobald
`openai-compatible` benannt ist, und eine LAN-Installation muss außerdem ihre
eigene Basis-URL setzen: Ein Modell und Schlüssel ohne eine senden jede
Anfrage an OpenAI.

Die Ebene unterscheidet sich von einem Provider-Profil in einem Punkt, der
für ein selbstgehostetes Modell im LAN zählt: Die Umgebungs-Ebene akzeptiert
einen `http://`-Endpunkt auf einer anderen Maschine — sie fordert dort einen
Schlüssel, aber kein TLS. Über `http://` ist dieser Schlüssel nur ein
Platzhalter: Er quert das LAN im Klartext, also nimm einen Wegwerf-Wert, den
der Server akzeptiert, niemals ein echtes Geheimnis. Ein in der Anwendung
angelegtes Provider-Profil verweigert einen Nicht-Loopback-`http://`-
Endpunkt, weil der Schlüssel im Klartext über das Netz ginge; dieser Weg
braucht `https://`. Ein nur-HTTP-LAN-Modell ist daher über diese Ebene
erreichbar und nicht über ein Profil.

## Unraid

Die Vorlage liegt im Repo unter `deploy/unraid/narrare.xml`. Füge sie über
**Docker → Add Container** hinzu oder füge ihre Adresse in das
Vorlagen-Feld ein. Sie fragt nach den sechs Datenbank-Variablen oben, plus
`NARRE_SECRET_KEY`, einem Host-Pfad für `/backups` (zum Beispiel
`/mnt/user/appdata/narrare/backups`) und dem erforderlichen
`NARRE_ALLOWED_ORIGINS` (die optionalen `openai-compatible`-Felder für
Einbettungen und die Umgebungs-Chat-Ebene sitzen unter **advanced**). KI
bleibt optional: Eine Instanz ohne Provider startet und sagt, dass kein
Modell eingerichtet ist.

Die WebUI von Unraid ist normal eine LAN-Adresse, die die
Loopback-Standards nicht abdecken. Trage bei einer neuen Installation den
exakten Origin ein, den du tatsächlich aufrufst, zum Beispiel
`http://192.168.1.50:8000` (`scheme://host[:port]`, kommagetrennt für
mehrere; IPv6-Hosts behalten ihre Klammern). Setze bei einer Aktualisierung
von einem früheren Release dasselbe Feld auf die Adresse, die du
tatsächlich öffnest; bis sie übereinstimmt, werden Einrichtung und jeder
Browser-Write mit 403 abgelehnt. Ein Reverse Proxy nutzt seinen eigenen
`https://…`-Origin — siehe [Reverse Proxy und TLS](reverse-proxy.md). Die
gespeicherten `ExtraParams` des Containers folgen derselben
Aktualisierungs-Regel: Ein vorhandener Container behält die, mit denen er
angelegt wurde, über Image-Aktualisierungen hinweg, sodass die Zuordnung
`--add-host=host.docker.internal:host-gateway`, die diese Vorlage trägt, nur
erscheint, wenn der Container aus der aktualisierten Vorlage neu angelegt
wird.

Die Datenbank ist *nicht* Teil der Vorlage: Zeige `NARRE_DB_HOST` auf den
Container-Namen deiner Postgres (beide Container im selben Docker-Netz) oder
auf die Adresse des Hosts. Diese Postgres muss pgvector haben — die übliche
`postgresql16`-Vorlage hat es nicht, also nutze ein pgvector-Image oder füge
die Erweiterung hinzu.

## Aktualisieren

Die Anwendung migriert ihr eigenes Schema beim Start und schreibt, bevor sie
irgendeine Revision anwendet, einen `pg_dump` nach `/backups`. Sonst ist
nichts nötig:

```bash
docker compose -f docker-compose.release.yml pull
docker compose -f docker-compose.release.yml up -d
```

Ein Einzelcontainer wird **neu angelegt, nicht neu gestartet**: `docker
restart` behält das alte Image und seine Umgebung, aktualisiert also nicht.
Ziehe ihn, entferne ihn und führe ihn mit den Flags, die er bereits hatte,
erneut aus:

```bash
docker pull ghcr.io/jmerifjkriwe/narrare:latest
docker rm -f narrare
docker run -d --name narrare --restart unless-stopped -p 8000:8000 \
  --add-host=host.docker.internal:host-gateway \
  -e NARRE_DB_HOST=… \
  -e NARRE_DB_NAME=narrare \
  -e NARRE_DB_USER=narrare \
  -e NARRE_DB_PASSWORD='…' \
  -e NARRE_SECRET_KEY='…' \
  -v /srv/narrare/backups:/backups \
  ghcr.io/jmerifjkriwe/narrare:latest
```

Behalte deine vorhandenen Datenbank-Werte. Eine Aktualisierung braucht keine
KI-Variable: Eine Instanz ohne Provider startet und sagt, dass kein Modell
eingerichtet ist. Eine Ausnahme braucht deine Hand: Eine Installation, die
noch `NARRE_LLM_PROVIDER=fake` oder `NARRE_EMBEDDING_PROVIDER=fake` aus einem
früheren Release trägt (die Unraid-Vorlage lieferte früher die erstere als
Standard mit), muss diese Werte entfernen — oder durch echte Provider
ersetzen — bevor das neue Image startet. Die Fake-Antwort läuft nur unter
`NARRE_ALLOW_FAKE=1`, und die API verweigert ein explizites `fake` ohne den
Schalter und benennt beide Variablen.

Zwei Dinge zu wissen:

- **Nimm zuerst deine eigene Kopie.** Der automatische Dump läuft nur, wenn
  ausstehende Revisionen existieren und die Datenbank bereits Tabellen hält;
  er ist ein Sicherheitsnetz, kein Backup-Plan.
- **Ein fehlgeschlagener Dump stoppt die Aktualisierung.** Kann `pg_dump`
  nicht schreiben (ein falscher Eigentümer auf `/backups`, eine volle
  Platte), verweigert Narrare die Migration und sagt, welcher Pfad
  fehlschlug. Das ist Absicht: Eine Aktualisierung ohne wiederherstellbare
  Kopie ist das eine, was diese Anwendung niemals still tut.

## Wiederherstellen

Die Compose-Installation hält die Dumps in einem benannten Volume, der
Einzelcontainer in dem Verzeichnis, das du gemountet hast. So oder so ist die
Datei ein `pg_dump`-Custom-Archiv:

```bash
# compose: narrare_backups ist das Volume, das die Datei deklariert
docker run --rm -v narrare_backups:/backups:ro --entrypoint ls \
  ghcr.io/jmerifjkriwe/narrare:latest -l /backups
# Einzelcontainer: der Pfad, den du an -v übergeben hast
ls /srv/narrare/backups        # narrare-20261106T180300123456.dump
```

`pg_restore` muss die Datenbank erreichen können, und das Image trägt Version
18 davon (neu genug für jeden Server ab 16). Führe es aus dem Image aus, im
Netz deiner Datenbank, mit den Backups schreibgeschützt gemountet:

```bash
docker run --rm --network narrare_default \
  -v narrare_backups:/backups:ro \
  --entrypoint pg_restore ghcr.io/jmerifjkriwe/narrare:latest \
  --clean --no-owner \
  --dbname='postgresql://narrare:PASSWORD@postgres:5432/narrare' \
  /backups/narrare-20261106T180300123456.dump
```

`--clean` ersetzt, was der Dump enthält, stelle also in die Datenbank wieder
her, die du überschreiben willst. `narrare_default` ist das Netz des
Compose-Projekts; bei einem Einzelcontainer nimm das Netz, auf dem deine
PostgreSQL ist, und ihren Container-Namen oder Host.
