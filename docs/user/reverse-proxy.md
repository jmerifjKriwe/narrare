# Reverse proxy and TLS

Narrare has no login, and the fixed local user is not authentication: every
request that reaches the API is the local owner, whether it arrives through a
proxy or straight at the port. The image binds `0.0.0.0` inside the container.
The release compose file publishes the port on `127.0.0.1` by default.
The origin guard refuses cross-origin browser writes and every request — reads included —
whose Host hostname is not one of the deployment's allowed origins (see
`NARRE_ALLOWED_ORIGINS` below). A request with no `Origin` header passes
the Origin check, but never with an unconfigured Host. Anyone who can reach port 8000 directly therefore has owner
access, proxy or no proxy. Keep that port on a trusted network — localhost,
your home network or a VPN — and, when a TLS-terminating, authenticating
reverse proxy stands in front of it, restrict direct access to the backend
port as described below, so the proxy cannot be bypassed. Do not expose the
port to the internet as it is. The
[security policy](../../SECURITY.md#threat-model) states this threat model in full.

## Putting a reverse proxy in front

The proxy is the TLS-terminating, authenticating layer in front of Narrare;
the browser then opens the proxy's own `https://…` origin. That origin is not
covered by the defaults, so name it exactly in `NARRE_ALLOWED_ORIGINS`:
state-changing browser requests are refused unless their `Origin` is allowed.
The proxy must also forward the external `Host` header unchanged (for
Nginx: `proxy_set_header Host $host;`) — a request that arrives with the
backend's container name or IP as its Host is refused with `403`, the page
itself included.

### Restrict direct access to the backend port

A proxy alone does not secure an exposed backend. Anyone who can still reach
the published Narrare port directly bypasses the proxy's authentication
entirely and has owner access — naming the proxy origin in
`NARRE_ALLOWED_ORIGINS` does not prevent this, because that setting governs
browser `Origin` headers on writes and the `Host` name on every request,
while a direct request with no `Origin` but a configured `Host` passes the
guard and every request is the local owner. When authentication
lives at the proxy, direct access to the backend port must therefore be
restricted to the proxy — plus any trusted clients you deliberately allow,
knowing each of them has owner access without going through the proxy:

- **Proxy running directly on the host** — leave `NARRE_BIND_IP` unset in
  the current release compose file, or use `-p 127.0.0.1:8000:8000` for a
  single container. Forward to `http://127.0.0.1:8000`, adjusting the port
  to match `NARRE_PORT`.
- **Proxy in another container on the same host** — remove the entire
  `ports` block from `app` and put the proxy and `app` on a shared private
  Docker network. For example, add the proxy as a service in the same
  Compose project on its default network and forward to `http://app:8000`.
  Publish only the proxy's ports. Keep untrusted containers off this network.
  For a single container omit `-p` and forward to `http://narrare:8000` on
  their shared user-defined network.
- **Proxy on another host** — first restrict the published port to the
  proxy's source address with a firewall that filters Docker traffic or a
  security group. Set `NARRE_BIND_IP` to the backend host's private address
  (for example `192.168.1.50`) and forward to that address and `NARRE_PORT`.

For the compose installation, set the proxy origin in `.env`:

```dotenv
# The address you open in the browser, through the proxy:
NARRE_ALLOWED_ORIGINS=https://narrare.example.com
```

When `NARRE_ALLOWED_ORIGINS` is unset, the compose file derives it from
`NARRE_PORT` for both loopback spellings. An explicit value **replaces** that
derived list, so include `http://localhost:<NARRE_PORT>` and
`http://127.0.0.1:<NARRE_PORT>` yourself when loopback access on a custom port
is still wanted, alongside the proxy origin.

For the single container, pass the same origin as a flag:

```bash
-e NARRE_ALLOWED_ORIGINS=https://narrare.example.com
```

There the loopback origins on ports 3100 and 8000 are the only defaults, so
the proxy origin must be named in addition.

An origin is `scheme://host[:port]`. Several origins are comma-separated, and
IPv6 hosts keep their brackets, for example `http://[::1]:8000`. Every other
scheme, host or published port besides the loopback origins must be named
exactly — a proxy origin included.

## Unraid

Unraid asks for `NARRE_ALLOWED_ORIGINS` as a required field. Enter the exact
origin you browse there; a reverse proxy uses its own `https://…` origin.
Until the field matches the address you actually open, setup and every
browser write are refused with 403. The
[Unraid section](install.md#unraid) has the field in context.

## Alternatives to a proxy

Without a proxy, hold the boundary directly, as the
[security policy](../../SECURITY.md#threat-model) describes:

- publish the port on localhost, or restrict it with the host firewall,
  unless you mean to share the instance;
- keep it on a trusted network — localhost, your home network, or a VPN —
  so the API port is reachable only there.

With a proxy, these restrictions are not replaced by it: the loopback bind
or the firewall/security-group source restriction above is still required,
because anyone who can reach the backend port directly has owner access
without passing the proxy's authentication.

Either way, the API port remains the boundary: anyone who can reach it has
your access, because there is no login behind it.

## When every write is refused with 403

A wrong or missing origin shows up in two shapes. If the name or address in
the browser bar is not configured at all, the guard refuses the page itself
— every request, reads included — with `403` and `cross-origin request
refused`. If the Host name is configured but the browser's `Origin` is not
(for example the page arrives through a proxy origin that is not named),
the page loads while creating, saving and setup fail with the same `403`. The
[troubleshooting page's 403 section](troubleshooting.md#every-browser-write-is-refused-with-403)
lists the cases — LAN address, reverse proxy, several origins, IPv6 — and
what to name for each.

## Draft recovery and TLS

Narrare keeps unsaved scene text as a deliberate local copy in the browser
profile that wrote it — the offline draft recovery. The reader for those
copies lives at the fixed address `/recovery/` on the same origin and is
served by the app itself; it needs no extra proxy route. What it needs from
the deployment is a **secure context**: a service worker can only prepare
the reader for offline use on `https://` origins and on `http://localhost`
/`http://127.0.0.1` (loopback). Choose the deployment accordingly:

- **Loopback or trusted LAN over HTTPS** — the recovery reader prepares and
  answers offline. Behind a TLS-terminating proxy, name the proxy origin in
  `NARRE_ALLOWED_ORIGINS` as described above; install the certificate in
  the operating system's or browser profile's trust store the normal way.
  Do not launch the browser with certificate-error bypass flags — a bypassed
  certificate defeats the origin identity the recovery is built on.
- **Plain HTTP on a non-loopback LAN address** — the browser refuses service
  workers there, so the offline rescue cannot prepare and `/recovery/`
  answers only while the server is reachable. Nothing pretends otherwise:
  the reader names the limit when it is opened, and the editor offers an
  immediate text export beside it. Use a trusted HTTPS proxy (or loopback
  access) if offline recovery matters on that device.

Two honest boundaries hold on every deployment. The local copies belong to
one browser profile on one device: another person at the same browser can
read them, and clearing the browser's site data removes them. And recovery
never crosses origins, profiles or devices — a draft written on one machine
is not visible on another, no matter how the proxy is set up.

## A separate warning about model endpoints

A proxy in front of Narrare does not change the rule for a model endpoint
reached over the network. The environment tier accepts an `http://` endpoint
on another machine, but over `http://` the key it asks for crosses the LAN
in cleartext, so use a throwaway value the server accepts, never a real
secret. A provider profile created in the app needs `https://` for a public
host and for suffix-named hosts such as `ollama.lan`; plain `http://` is
accepted only for a private IP literal (for example `192.168.1.20`) or one
of the exact local names, so on a private IP literal the key may be a
placeholder value too. The
[environment tier section](install.md#chat-models-from-the-environment) has
the details.
