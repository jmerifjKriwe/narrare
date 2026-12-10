# Reverse Proxy und TLS

Narrare hat keine Anmeldung, und der feste lokale Benutzer ist keine
Authentifizierung. Das Image bindet `0.0.0.0`, und die Compose-Datei
veröffentlicht den Port auf jeder Host-Schnittstelle, während der
Origin-Wächter nur Cross-Origin-Browser-Writes ablehnt. Die Grenze ist
daher der API-Port: Jeder, der diesen Port erreichen kann, hat deinen
Zugriff. Halte ihn in einem vertrauenswürdigen Netz — localhost, dein
Heimnetz oder ein VPN — oder setze einen TLS-terminierenden,
authentifizierenden Reverse Proxy davor und exponiere ihn nicht so, wie er
ist, ans Internet. Die
[Sicherheitsrichtlinie](../../../SECURITY.md#threat-model) sagt dieses
Bedrohungsmodell vollständig aus.

## Einen Reverse Proxy davorsetzen

Der Proxy ist die TLS-terminierende, authentifizierende Schicht vor Narrare;
der Browser öffnet dann den eigenen `https://…`-Origin des Proxys. Dieser
Origin ist von den Standards nicht abgedeckt, benenne ihn also exakt in
`NARRE_ALLOWED_ORIGINS`: Zustandsändernde Browser-Anfragen werden abgelehnt,
sofern ihr `Origin` nicht erlaubt ist.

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

Ein Proxy ist ein Weg, die Grenze zu halten, nicht der einzige. Die
[Sicherheitsrichtlinie](../../../SECURITY.md#threat-model) nennt die
Alternativen:

- veröffentliche den Port auf localhost oder schränke ihn mit der
  Host-Firewall ein, sofern du die Instanz nicht teilen willst;
- halte ihn in einem vertrauenswürdigen Netz — localhost, deinem Heimnetz
  oder einem VPN — sodass der API-Port nur dort erreichbar ist.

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
