# Reverse Proxy und TLS

Narrare hat keine Anmeldung, und der feste lokale Benutzer ist keine
Authentifizierung: Jede Anfrage, die die API erreicht, ist der lokale
Eigentümer, ob sie über einen Proxy oder direkt am Port ankommt. Das Image
bindet `0.0.0.0`, und die Compose-Datei veröffentlicht den Port auf jeder
Host-Schnittstelle, während der Origin-Wächter nur
Cross-Origin-Browser-Writes ablehnt — eine Anfrage ohne `Origin`-Header
passiert ihn. Jeder, der Port 8000 direkt erreichen kann, hat also Zugriff
als Eigentümer, mit Proxy oder ohne. Halte diesen Port in einem
vertrauenswürdigen Netz — localhost, deinem Heimnetz oder einem VPN — und
schränke, wenn ein TLS-terminierender, authentifizierender Reverse Proxy
davorsteht, den direkten Zugriff auf den Backend-Port wie unten beschrieben
ein, damit der Proxy nicht umgangen werden kann. Exponiere ihn nicht so, wie
er ist, ans Internet. Die
[Sicherheitsrichtlinie](../../../SECURITY.md#threat-model) sagt dieses
Bedrohungsmodell vollständig aus.

## Einen Reverse Proxy davorsetzen

Der Proxy ist die TLS-terminierende, authentifizierende Schicht vor Narrare;
der Browser öffnet dann den eigenen `https://…`-Origin des Proxys. Dieser
Origin ist von den Standards nicht abgedeckt, benenne ihn also exakt in
`NARRE_ALLOWED_ORIGINS`: Zustandsändernde Browser-Anfragen werden abgelehnt,
sofern ihr `Origin` nicht erlaubt ist.

### Direkten Zugriff auf den Backend-Port einschränken

Ein Proxy allein sichert ein exponiertes Backend nicht. Jeder, der den
veröffentlichten Narrare-Port weiterhin direkt erreichen kann, umgeht die
Authentifizierung des Proxys vollständig und hat Zugriff als Eigentümer —
den Proxy-Origin in `NARRE_ALLOWED_ORIGINS` zu benennen verhindert dies
nicht, denn diese Einstellung regelt die `Origin`-Header des Browsers bei
Writes, während eine direkte Anfrage ohne `Origin` den Wächter passiert und
jede Anfrage der lokale Eigentümer ist. Wenn die Authentifizierung beim
Proxy liegt, muss der direkte Zugriff auf den Backend-Port daher auf den
Proxy beschränkt sein — plus auf alle vertrauenswürdigen Clients, die du
bewusst zulässt, in dem Wissen, dass jeder von ihnen Zugriff als Eigentümer
hat, ohne über den Proxy zu gehen:

- **Proxy auf demselben Host** — veröffentliche den Port nur auf Loopback.
  Ersetze in der Compose-Datei den `ports`-Eintrag durch:

  ```yaml
  - "127.0.0.1:${NARRE_PORT:-8000}:8000"
  ```

  Für den Einzelcontainer veröffentliche stattdessen mit
  `-p 127.0.0.1:8000:8000` statt mit `-p 8000:8000`. Ein auf dem Host
  laufender Proxy erreicht Narrare dann unter `127.0.0.1:<port>`, und nichts
  außerhalb des Hosts kann den Port direkt erreichen.

- **Proxy in einem eigenen Container oder auf einem anderen Host** —
  schränke den veröffentlichten Port mit der Host-Firewall oder der
  Cloud-Sicherheitsgruppe ein, sodass er Verbindungen nur von der
  Quelladresse des Proxys annimmt (und von allen vertrauenswürdigen Clients,
  die du bewusst beibehältst). Dies hält die eigene Verbindung des Proxys
  funktionsfähig, während alle anderen vom Port abgewiesen werden; eine
  Loopback-Bindung würde einen Proxy auf einem anderen Host stattdessen
  abschneiden, verwende in dieser Topologie also die Quellen-Einschränkung.

Setze für die Compose-Installation den Proxy-Origin in `.env`:

```dotenv
# Die Adresse, die du im Browser öffnest, durch den Proxy:
NARRE_ALLOWED_ORIGINS=https://narrare.example.com
```

Ist `NARRE_ALLOWED_ORIGINS` ungesetzt, leitet die Compose-Datei sie aus
`NARRE_PORT` für beide Loopback-Schreibweisen ab. Ein expliziter Wert
**ersetzt** diese abgeleitete Liste, nimm also `http://localhost:<NARRE_PORT>`
und `http://127.0.0.1:<NARRE_PORT>` selbst auf, wenn Loopback-Zugriff auf
einem eigenen Port weiterhin gewollt ist, neben dem Proxy-Origin.

Übergib für den Einzelcontainer denselben Origin als Flag:

```bash
-e NARRE_ALLOWED_ORIGINS=https://narrare.example.com
```

Dort sind die Loopback-Origins auf den Ports 3100 und 8000 die einzigen
Standards, der Proxy-Origin muss also zusätzlich benannt werden.

Ein Origin ist `scheme://host[:port]`. Mehrere Origins sind kommagetrennt,
und IPv6-Hosts behalten ihre Klammern, zum Beispiel `http://[::1]:8000`.
Jedes andere Schema, jeder Host oder jeder veröffentlichte Port neben den
Loopback-Origins muss exakt benannt werden — ein Proxy-Origin eingeschlossen.

## Unraid

Unraid fragt `NARRE_ALLOWED_ORIGINS` als Pflichtfeld ab. Trage dort den
exakten Origin ein, den du tatsächlich aufrufst; ein Reverse Proxy nutzt seinen eigenen
`https://…`-Origin. Bis das Feld mit der Adresse übereinstimmt, die du
tatsächlich öffnest, werden Einrichtung und jeder Browser-Write mit 403
abgelehnt. Der [Unraid-Abschnitt](install.md#unraid) hat das Feld im Kontext.

## Alternativen zu einem Proxy

Ohne Proxy halte die Grenze direkt, wie die
[Sicherheitsrichtlinie](../../../SECURITY.md#threat-model) es beschreibt:

- veröffentliche den Port auf localhost oder schränke ihn mit der
  Host-Firewall ein, sofern du die Instanz nicht teilen willst;
- halte ihn in einem vertrauenswürdigen Netz — localhost, deinem Heimnetz
  oder einem VPN — sodass der API-Port nur dort erreichbar ist.

Mit einem Proxy werden diese Einschränkungen durch ihn nicht ersetzt: Die
Loopback-Bindung oder die oben beschriebene Quellen-Einschränkung per
Firewall/Sicherheitsgruppe ist weiterhin erforderlich, weil jeder, der den
Backend-Port direkt erreichen kann, Zugriff als Eigentümer hat, ohne die
Authentifizierung des Proxys zu durchlaufen.

So oder so bleibt der API-Port die Grenze: Jeder, der ihn erreichen kann,
hat deinen Zugriff, weil keine Anmeldung dahintersteht.

## Wenn jeder Write mit 403 abgelehnt wird

Ein falscher oder fehlender Origin zeigt sich als abgelehnte Writes, nicht
als eine Seite, die nicht lädt: Sichere Lesezugriffe funktionieren
weiterhin, während Erstellen, Speichern und Einrichtung mit `403` und
`cross-origin request refused` fehlschlagen. Der
[403-Abschnitt der Fehlerbehebungs-Seite](troubleshooting.md#jeder-browser-write-wird-mit-403-abgelehnt)
listet die Fälle — LAN-Adresse, Reverse Proxy, mehrere Origins, IPv6 — und
was für jeden zu benennen ist.

## Eine gesonderte Warnung zu Modell-Endpunkten

Ein Proxy vor Narrare ändert die Regel für einen über das Netz erreichten
Modell-Endpunkt nicht. Die Umgebungs-Ebene akzeptiert einen `http://`-
Endpunkt auf einer anderen Maschine, aber über `http://` quert der
Schlüssel, den sie fordert, das LAN im Klartext, nimm also einen
Wegwerf-Wert, den der Server akzeptiert, niemals ein echtes Geheimnis; ein
in der Anwendung angelegtes Provider-Profil verweigert einen
Nicht-Loopback-`http://`-Endpunkt und braucht `https://`. Der
[Abschnitt zur Umgebungs-Ebene](install.md#chat-modelle-aus-der-umgebung)
hat die Details.
