# logs-mcp

An MCP server for querying a Linux server's logs. It runs over HTTP and exposes
one tool: `journalctl`. The server listens on `http://0.0.0.0:8000/mcp`; the
bind host and port are overridable with the `MCP_HOST` and `MCP_PORT`
environment variables.

## Tools

### `journalctl`

Queries the systemd journal. Combines `journalctl` field filters with an
optional text `grep` over the rendered output, plus an `exclude` inverse
filter that drops matching lines.

The `since` and `until` parameters are required. Every query has to establish a
clear, targeted time window, which keeps results relevant and output bounded.

#### Required

- `since` (string) — lower time bound: a date (`2027-01-01`) or relative time
  (`1 hour ago`, `yesterday`). Maps to `--since`.
- `until` (string) — upper time bound (same formats as `since`). Maps to
  `--until`.

#### Optional

- `unit` (string) — filter by systemd unit, e.g. `nginx`. Maps to
  `--unit`.
- `level` (string) — minimum severity. One of `emerg`, `alert`,
  `crit`, `err`, `warning`, `notice`, `info`, `debug`. Maps to `--priority`.
- `identifier` (string) — filter by syslog identifier / process name
  (e.g. `sshd`). Maps to `--identifier`.
- `grep` (string) — further filter the rendered output by substring or
  extended regex (piped through `grep -E`).
- `exclude` (string) — inverse filter: drop every line matching this
  substring or extended regex (piped through `grep -vE`). Applied after
  `grep` when both are given.
- `boot` (string) — which boot to search. Omitted means the current
  boot only; `all` means every boot; a boot ID (from `list_boots`) or boot
  number (`0`, `1`, `-1`, ...) targets a specific boot. Maps to `-b`. When a
  `unit` is given without an explicit `boot`, `boot` is automatically widened
  to `all`, because unit names can be ambiguous across boots.
- `list_boots` (boolean, default `false`) — list the available boots (boot ID
  plus first/last entry timestamps) instead of querying entries, so a boot ID
  can be passed as `boot`. The `since`/`until` window is ignored in this mode.
  Maps to `--list-boots`.
- `reverse` (boolean, default `false`) — return entries newest-first. Maps to
  `--reverse`.
- `json` (boolean, default `false`) — emit machine-readable JSON, one object
  per line. Maps to `--output=json`.
- `catalog` (boolean, default `false`) — expand message IDs to full
  human-readable text from the message catalog. Maps to `-x` / `--catalog`.

Outputs larger than X amount of lines are truncated to the most recent X lines,
with a warning; narrow the window to see the rest. A hard Y-character cap with a
warning guards against long lines and binary data. When the output is truncated,
the response includes the exact `until` value (the oldest timestamp shown) to
use for paging back to older entries.

## Installation

### Container (recommended)

Run `podman compose up` from the project root. The included Containerfile and
compose.yml build and configure the server.

### Locally (dev only)

Install `fastmcp` with pip, then run `python mcp-server.py`.

## Full journal access in a rootless container

The container gets the full journal history, all boots and rotated files
included, by running with `--userns=host` and `--group-add keep-groups`
(expressed as `userns_mode: host` and `group_add: keep-groups` in compose.yml).

In the default rootless user namespace, host system group IDs such as
`systemd-journal` cannot be mapped into the container. The journal files, which
are `640 root:systemd-journal`, then stay unreadable, and `journalctl` sees only
a partial view: per-user journals carry a per-UID POSIX ACL, but system files do
not.

`--userns=host` removes the GID mapping entirely, and `keep-groups` joins the
invoking user's supplementary groups. The journal files then become
group-readable inside the container. No sudo is needed, and the host needs no
configuration changes.
