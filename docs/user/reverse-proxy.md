# Reverse proxy and TLS

Narrare has no login, and the fixed local user is not authentication. The
image binds `0.0.0.0`, and the compose file publishes the port on every host
interface, while the origin guard refuses only cross-origin browser writes.
The boundary is therefore the API port: everyone who can reach that port has
your access. Keep it on a trusted network — localhost, your home network or a
VPN — or put a TLS-terminating, authenticating reverse proxy in front of it,
and do not expose it to the internet as it is. The
[security policy](../../SECURITY.md#threat-model) states this threat model in full.

## Putting a reverse proxy in front

The proxy is the TLS-terminating, authenticating layer in front of Narrare;
the browser then opens the proxy's own `https://…` origin. That origin is not
covered by the defaults, so name it exactly in `NARRE_ALLOWED_ORIGINS`:
state-changing browser requests are refused unless their `Origin` is allowed.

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

A proxy is one way to hold the boundary, not the only one. The
[security policy](../../SECURITY.md#threat-model) names the alternatives:

- publish the port on localhost, or restrict it with the host firewall,
  unless you mean to share the instance;
- keep it on a trusted network — localhost, your home network, or a VPN —
  so the API port is reachable only there.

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
