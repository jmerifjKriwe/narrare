# Reverse proxy and TLS

Narrare has no login, and the fixed local user is not authentication: every
request that reaches the API is the local owner, whether it arrives through a
proxy or straight at the port. The image binds `0.0.0.0`, and the compose
file publishes the port on every host interface, while the origin guard
refuses only cross-origin browser writes — a request with no `Origin` header
passes it. Anyone who can reach port 8000 directly therefore has owner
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

### Restrict direct access to the backend port

A proxy alone does not secure an exposed backend. Anyone who can still reach
the published Narrare port directly bypasses the proxy's authentication
entirely and has owner access — naming the proxy origin in
`NARRE_ALLOWED_ORIGINS` does not prevent this, because that setting governs
browser `Origin` headers on writes, while a direct request with no `Origin`
passes the guard and every request is the local owner. When authentication
lives at the proxy, direct access to the backend port must therefore be
restricted to the proxy — plus any trusted clients you deliberately allow,
knowing each of them has owner access without going through the proxy:

- **Proxy on the same host** — publish the port on loopback only. In the
  compose file, replace the `ports` entry with:

  ```yaml
  - "127.0.0.1:${NARRE_PORT:-8000}:8000"
  ```

  For the single container, publish with `-p 127.0.0.1:8000:8000` instead of
  `-p 8000:8000`. A proxy running on the host then reaches Narrare at
  `127.0.0.1:<port>`, and nothing off the host can reach the port directly.

- **Proxy in a separate container or on another host** — restrict the
  published port with the host firewall or the cloud security group, so it
  accepts connections only from the proxy's source address (and from any
  trusted clients you deliberately keep). This keeps the proxy's own
  connection working while everyone else is turned away from the port;
  a loopback bind would cut a proxy on another host off instead, so use
  the source restriction in this topology.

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

A wrong or missing origin shows up as refused writes, not as a page that
will not load: safe reads still work, while creating, saving and setup fail
with `403` and `cross-origin request refused`. The
[troubleshooting page's 403 section](troubleshooting.md#every-browser-write-is-refused-with-403)
lists the cases — LAN address, reverse proxy, several origins, IPv6 — and
what to name for each.

## A separate warning about model endpoints

A proxy in front of Narrare does not change the rule for a model endpoint
reached over the network. The environment tier accepts an `http://` endpoint
on another machine, but over `http://` the key it asks for crosses the LAN
in cleartext, so use a throwaway value the server accepts, never a real
secret; a provider profile created in the app refuses a non-loopback
`http://` endpoint and needs `https://`. The
[environment tier section](install.md#chat-models-from-the-environment) has
the details.
