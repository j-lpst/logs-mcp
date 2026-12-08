import os
import re
import shutil
import subprocess
from datetime import datetime
from typing import Annotated, Optional

from fastmcp import FastMCP

mcp = FastMCP("logs-mcp")

MAX_LINES = 80
MAX_OUTPUT_CHARS = 5000 # hard output-size guard (long lines, binary files)

# please remember to keep tool descriptions in sync with README.md!

# truncate `text` to MAX_OUTPUT_CHARS, keeping the most recent portion (or the
# oldest, depending on which end holds the newest entries).
def _cap_chars(text: str, tail: bool = True) -> tuple[str, str]:
    if len(text) > MAX_OUTPUT_CHARS:
        kept = text[-MAX_OUTPUT_CHARS:] if tail else text[:MAX_OUTPUT_CHARS:]
        return kept, (
            f"Warning: output exceeded {MAX_OUTPUT_CHARS} characters; showing only a portion. "
            "Use a narrower query (a `grep`, or a tighter `since`/`until` time window) to see the rest.\n"
        )
    return text, ""

# timestamp prefixes used to find entry boundaries in journal output:
# the default human-readable format ("Mon Dec 08 12:34:56 ...") and the
# JSON format's microsecond realtime timestamp field.
def _find_journalctl() -> Optional[str]:
    # resolve the binary explicitly so we don't depend on PATH at runtime.
    return os.environ.get("JOURNALCTL") or shutil.which("journalctl") or next(
        (p for p in ("/usr/bin/journalctl", "/bin/journalctl", "/usr/sbin/journalctl", "/sbin/journalctl") if os.path.exists(p)),
        None,
    )

_SYSLOG_TS = re.compile(r"^[A-Z][a-z]{2} +\d{1,2} \d{2}:\d{2}:\d{2}")
_JSON_TS = re.compile(r'"__REALTIME_TIMESTAMP":"(\d+)"')

# extract the timestamp of the oldest entry shown in truncated journal output
# and format it for `--until`, so the agent can page back to older entries.
def _journal_boundary_until(text: str, reverse: bool, as_json: bool) -> str:
    lines = text.splitlines()
    if as_json:
        idxs = [i for i, ln in enumerate(lines) if _JSON_TS.search(ln)]
        if not idxs:
            return ""
        i = idxs[-1] if reverse else idxs[0]
        us = int(_JSON_TS.search(lines[i]).group(1))
        return datetime.fromtimestamp(us / 1_000_000).strftime("%Y-%m-%d %H:%M:%S")
    # default syslog format: `Mon DD HH:MM:SS host ...`; continuation lines and
    # boot separators carry no timestamp and are skipped.
    idxs = [i for i, ln in enumerate(lines) if _SYSLOG_TS.match(ln)]
    if not idxs:
        return ""
    i = idxs[-1] if reverse else idxs[0]
    return _SYSLOG_TS.match(lines[i]).group(0)

@mcp.tool(
    name="journalctl",
    description=(
        "Query the systemd journal. Combines journalctl time/field filters with an optional "
        "text `grep` over the rendered output, plus an `exclude` inverse filter that drops "
        "matching lines. `since` and `until` are required: establish a "
        "clear, targeted time window for every query. `reverse` returns newest-first; "
        "`identifier`/`unit`/`level` narrow the results. To page through a large result, "
        "re-issue with a tighter window or add a `grep`; when the output is truncated, the "
        "response includes the exact `until=\"...\"` value to page back to older entries. "
        "Use `list_boots` to discover boot IDs and their dates, then pass one as `boot`. "
        "Maps to the corresponding journalctl flags."
    ),
)
def journalctl(
    since: Annotated[str, f"Lower time bound (required): a date (`{datetime.now():%Y}-01-01`) or relative time (`1 hour ago`, `yesterday`). Maps to `--since`."],
    until: Annotated[str, "Upper time bound (required, same formats as `since`). Maps to `--until`."],
    unit: Annotated[Optional[str], "filter by systemd unit, e.g. `nginx`. Maps to `--unit`."] = None,
    level: Annotated[Optional[str], "minimum severity. One of `emerg`, `alert`, `crit`, `err`, `warning`, `notice`, `info`, `debug`. Maps to `--priority`."] = None,
    identifier: Annotated[Optional[str], "filter by syslog identifier / process name (e.g. `sshd`). Maps to `--identifier`."] = None,
    grep: Annotated[Optional[str], "further filter the rendered output by substring/regex (extended regex, piped through `grep -E`)."] = None,
    exclude: Annotated[Optional[str], "inverse filter: drop every line matching this substring/regex (extended regex, piped through `grep -vE`). Applied after `grep` when both are given."] = None,
    boot: Annotated[Optional[str], "which boot to search. Omitted = the current boot only. `all` = every boot. A boot ID (from `list_boots`) or boot number (`0`, `1`, `-1`, ...) targets a specific boot. Maps to `-b`. Automatically overridden to `all` when a `unit` is given without an explicit boot (unit names can be ambiguous across boots)."] = None,
    list_boots: Annotated[bool, "List the available boots (boot ID plus first/last entry timestamps) instead of querying entries, so a boot ID can be passed as `boot`. The `since`/`until` window is ignored in this mode. Maps to `--list-boots`."] = False,
    reverse: Annotated[bool, "Return entries newest-first. Maps to `--reverse`."] = False,
    json: Annotated[bool, "Emit machine-readable JSON, one object per line. Maps to `--output=json`."] = False,
    catalog: Annotated[bool, "Expand message IDs to full human-readable text from the message catalog. Maps to `-x` / `--catalog`."] = False,
) -> str:
    warning = ""
    if list_boots:
        args = ["--no-pager", "--list-boots"]
    else:
        args = ["--no-pager"]
        if catalog:
            args += ["-x"]
        if json:
            args += ["--output=json"]
        if reverse:
            args += ["--reverse"]
        args += ["--since", since]
        args += ["--until", until]
        if unit:
            args += ["--unit", unit]
        if identifier:
            args += ["--identifier", identifier]
        if level:
            args += ["--priority", level]
        if unit and boot is None:
            boot = "all"
        if boot and boot != "all":
            args += ["-b", boot]

    cmd = _find_journalctl()
    if cmd is None:
        return "journalctl failed: command not found. Is systemd available?"
    try:
        result = subprocess.run([cmd, *args], capture_output=True, text=True, check=False)
        output = result.stdout
        stderr = result.stderr.strip()
        if grep:
            # pipe the text output through grep (extended regex)
            g = subprocess.run(["grep", "-E", grep, "-"], input=output, capture_output=True, text=True, check=False)
            output = g.stdout
        if exclude:
            # drop matching lines (grep -v exits 1 when nothing remains)
            v = subprocess.run(["grep", "-vE", exclude, "-"], input=output, capture_output=True, text=True, check=False)
            output = v.stdout
        output = output.strip()
        if not output:
            if stderr:
                return f"journalctl produced no output (exit code {result.returncode}): {stderr}"
            return warning + "(no journal entries)"
        out_lines = output.splitlines()
        truncated = False
        if len(out_lines) > MAX_LINES:
            # newest entries are at the tail (normal) or the head (with --reverse)
            out_lines = out_lines[:MAX_LINES] if reverse else out_lines[-MAX_LINES:]
            truncated = True
            warning += (
                f"Warning: output exceeded {MAX_LINES} lines; showing only the most recent {MAX_LINES}. "
                "Narrow the query (a tighter `since`/`until` window, `grep`, `unit`, or `identifier`) to see the rest.\n"
            )
        text = "\n".join(out_lines)
        text, w = _cap_chars(text, tail=not reverse)
        warning += w
        if w:
            truncated = True
        if truncated:
            # exact continuation: oldest timestamp shown -> re-issue with until=<that>
            until_hint = _journal_boundary_until(text, reverse, json)
            if until_hint:
                warning += (
                    f'To page back to older entries, call again with until="{until_hint}". '
                    "(Entries at exactly that second may repeat on both pages; none are lost.)\n"
                )
        if stderr:
            text += f"\n[journalctl stderr{', exited with code ' + str(result.returncode) if result.returncode != 0 else ''}: {stderr}]"
        return warning + text
    except FileNotFoundError:
        return "journalctl failed: command not found. Is systemd available?"
    except Exception as e:
        return f"journalctl failed: {e}. Is systemd available and do you have permission?"


if __name__ == "__main__":
    host = os.environ.get("MCP_HOST", "0.0.0.0")
    port = int(os.environ.get("MCP_PORT", 8000))
    mcp.run(transport="http", host=host, port=port, path="/mcp", stateless_http=True)
