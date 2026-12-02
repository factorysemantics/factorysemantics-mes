#!/usr/bin/env python3
"""Every name this PC and this account go by, as this shell and this Python read them.

`fsmes fleet create` records `socket.gethostname()` and `getpass.getuser()`
beside a plant, and every later verb compares them letter for letter. On
2026-12-02 a Windows PC upgraded from 0.3.1 to 0.6.0 was refused its own
plant: "created on <this PC> by <this user>; this is ...". Both releases read
the names the same way, so whatever differed came from the PC: the shell (the
user name is read from environment variables first), the Python, or the way
Windows spells a name. This prints each of them, so two runs from two shells
can be laid side by side.

Run it with any Python, from any shell: it imports nothing of ours.
"""

from __future__ import annotations

import getpass
import os
import platform
import socket
import sys


def windows_names() -> dict[str, str]:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    out: dict[str, str] = {}
    # COMPUTER_NAME_FORMAT: 0 NetBIOS, 1 DnsHostname, 2 DnsDomain,
    # 3 DnsFullyQualified, 4 PhysicalNetBIOS, 5 PhysicalDnsHostname.
    for code, label in ((0, "NetBIOS"), (1, "DnsHostname"), (3, "DnsFullyQualified"),
                        (5, "PhysicalDnsHostname")):
        size = wintypes.DWORD(256)
        buf = ctypes.create_unicode_buffer(256)
        ok = kernel32.GetComputerNameExW(code, buf, ctypes.byref(size))
        out[f"GetComputerNameExW({label})"] = buf.value if ok else f"<failed {ctypes.get_last_error()}>"
    size = wintypes.DWORD(256)
    buf = ctypes.create_unicode_buffer(256)
    ok = advapi32.GetUserNameW(buf, ctypes.byref(size))
    out["GetUserNameW"] = buf.value if ok else f"<failed {ctypes.get_last_error()}>"
    return out


def main() -> None:
    shell = sys.argv[1] if len(sys.argv) > 1 else "?"
    said = {
        "socket.gethostname()": socket.gethostname(),
        "platform.node()": platform.node(),
        "getpass.getuser()": getpass.getuser(),
    }
    try:
        said["os.getlogin()"] = os.getlogin()
    except OSError as exc:
        said["os.getlogin()"] = f"<{exc}>"
    for key in ("LOGNAME", "USER", "LNAME", "USERNAME", "COMPUTERNAME", "USERDOMAIN"):
        said[f"${key}"] = os.environ.get(key, "<unset>")
    if sys.platform == "win32":
        said.update(windows_names())
    print(f"== {shell}, Python {sys.version.split()[0]} at {sys.executable}")
    for key, value in said.items():
        print(f"  {key:36} {value!r}")


if __name__ == "__main__":
    main()
