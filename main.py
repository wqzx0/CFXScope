"""CFXScope — public FiveM server listings by WQZX."""

from __future__ import annotations

import argparse
import ctypes
import ipaddress
import json
import math
import os
import re
import shutil
import sys
import textwrap
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit

import requests
from colorama import Fore, Style
from pystyle import Colorate

VERSION = "1.0.0"
LISTING = "https://frontend.cfx-services.net/api/servers/single/"
UNAVAILABLE = "Unavailable"
MAX_BYTES = 8 * 1024 * 1024
JOIN = re.compile(r"(?:(?:https://)?cfx\.re/join/)?([a-z0-9]{6,7})/?", re.I | re.ASCII)
BANNER = """ ██████╗███████╗██╗  ██╗    ███████╗ ██████╗ ██████╗ ██████╗ ███████╗
██╔════╝██╔════╝╚██╗██╔╝    ██╔════╝██╔════╝██╔═══██╗██╔══██╗██╔════╝
██║     █████╗   ╚███╔╝     ███████╗██║     ██║   ██║██████╔╝█████╗
██║     ██╔══╝   ██╔██╗     ╚════██║██║     ██║   ██║██╔═══╝ ██╔══╝
╚██████╗██║     ██╔╝ ██╗    ███████║╚██████╗╚██████╔╝██║     ███████╗
 ╚═════╝╚═╝     ╚═╝  ╚═╝    ╚══════╝ ╚═════╝ ╚═════╝ ╚═╝     ╚══════╝"""
PRIMARY = "\033[1;38;2;232;237;247m"
SECONDARY = "\033[38;2;158;173;197m"
ACCENT = "\033[1;38;2;154;189;255m"
RULE = "\033[38;2;73;86;111m"
CURSOR = "\033[1;38;2;125;213;255m"


def supports_terminal_controls() -> bool:
    if not sys.stdout.isatty() or os.getenv("TERM") == "dumb":
        return False
    if os.name != "nt":
        return True

    # Native VT processing preserves RGB sequences that older Colorama converters misread.
    kernel = ctypes.windll.kernel32
    kernel.GetStdHandle.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.GetStdHandle(-11))
    mode = ctypes.c_uint()
    if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    return bool(kernel.SetConsoleMode(handle, mode.value | 0x0004))


TERMINAL_CONTROLS = supports_terminal_controls()
COLOR = TERMINAL_CONTROLS and not os.getenv("NO_COLOR")


class ListingError(Exception):
    """The public listing service did not return usable data."""


class RateLimited(ListingError):
    def __init__(self, seconds: int) -> None:
        self.seconds = seconds
        super().__init__(f"CFX rate limit reached. Wait at least {seconds} seconds.")


def parse_code(value: str) -> str:
    match = JOIN.fullmatch(value.strip())
    if not match:
        raise ValueError("Enter a 6- or 7-character join code or a cfx.re/join/ link.")
    return match.group(1).lower()


def clean(value: object) -> str | None:
    """Remove FiveM colors, terminal escapes and invisible control characters."""
    if not isinstance(value, str):
        return None
    value = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", value)
    value = re.sub(r"\^(?:[0-9]|#[a-fA-F0-9]{6})|~[a-zA-Z]~", "", value)
    value = "".join(" " if c.isspace() else c for c in value
                    if c.isspace() or unicodedata.category(c)[0] != "C")
    return " ".join(value.split()) or None


def number(value: object) -> int | None:
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    return None


def flag(value: object) -> bool | None:
    text = str(value).strip().lower()
    if text in {"true", "1", "on", "yes", "enabled", "infinity", "legacy"}:
        return True
    if text in {"false", "0", "off", "no", "disabled"}:
        return False
    return None


def published_endpoints(data: dict[str, Any], variables: dict[str, Any]) -> list[str] | None:
    if flag(variables.get("sv_endpointprivacy")) or flag(variables.get("sv_lan")):
        return None
    entries = data.get("connectEndPoints")
    if not isinstance(entries, list):
        return None
    results = []
    for entry in entries:
        if not isinstance(entry, str) or not re.fullmatch(r"(?:[0-9.]+|\[[0-9a-fA-F:]+\]):[0-9]{1,5}", entry):
            continue
        host, port = entry.rsplit(":", 1)
        try:
            address = ipaddress.ip_address(host.strip("[]"))
        except ValueError:
            continue
        if not address.is_global or address.is_multicast or address.is_reserved or not 1 <= int(port) <= 65535:
            continue
        if entry not in results:
            results.append(entry)
    return results or None


def community_link(value: object, discord: bool) -> str | None:
    text = clean(value)
    if not text or len(text) > 2048 or any(c.isspace() for c in text):
        return None
    if "://" not in text:
        text = "https://" + text
    try:
        url = urlsplit(text)
        host = url.hostname or ""
        if url.scheme not in {"http", "https"} or url.username or url.password or "\\" in text:
            return None
        if not re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,63}", host):
            return None
        if discord:
            invite = url.path.strip("/")
            if host in {"discord.com", "www.discord.com", "discordapp.com"}:
                invite = invite.removeprefix("invite/") if invite.startswith("invite/") else ""
            elif host not in {"discord.gg", "www.discord.gg"}:
                return None
            if not re.fullmatch(r"[A-Za-z0-9_-]+", invite):
                return None
            return "https://discord.gg/" + invite
        return text
    except ValueError:
        return None


def listing_status(data: dict[str, Any]) -> str | None:
    explicit = flag(data.get("online"))
    if explicit is not None:
        return "Online" if explicit else "Offline"
    status = clean(data.get("status"))
    if status and status.lower() in {"online", "offline"}:
        return status.title()
    seen = clean(data.get("lastSeen"))
    if not seen:
        return None
    try:
        last = datetime.fromisoformat(seen.replace("Z", "+00:00"))
        if last.tzinfo is None:
            return None
        age = (datetime.now(UTC) - last).total_seconds()
    except (ValueError, OverflowError):
        return None
    return "Online (listed)" if -60 <= age <= 300 else "Last seen " + last.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def server_build(data: dict[str, Any], version: str | None) -> int | None:
    build = number(data.get("serverBuild"))
    if build is not None:
        return build
    # FXServer advertises its artifact number as the last component of v1.0.0.N.
    match = re.search(r"\bFXServer\S*\s+(?:SERVER\s+)?v\d+\.\d+\.\d+\.(\d+)\b", version or "", re.I)
    return number(match.group(1)) if match else None


def public_players(data: dict[str, Any]) -> list[str] | None:
    roster = data.get("players")
    if not isinstance(roster, list):
        return None
    names = []
    for player in roster:
        if isinstance(player, dict) and (name := clean(player.get("name"))):
            names.append(name)
    # An empty roster may be withheld even when the listing reports active players.
    return names if names or number(data.get("clients")) == 0 else None


def extract(code: str, data: dict[str, Any]) -> dict[str, Any]:
    raw = data.get("vars")
    variables = {k.lower(): v for k, v in raw.items()} if isinstance(raw, dict) else {}
    if flag(data.get("private")) or flag(variables.get("sv_private")):
        raise ListingError("This listing is private.")
    if variables.get("gamename") not in (None, "", "gta5"):
        raise ListingError("This listing is not a FiveM server.")
    resources = data.get("resources")
    if isinstance(resources, list):
        resources = [name for item in resources if (name := clean(item))]
    else:
        resources = None
    tags = clean(variables.get("tags"))
    sync = flag(variables.get("onesync_enabled", variables.get("onesync")))
    maximum = number(data.get("svMaxclients"))
    if maximum is None:
        maximum = number(data.get("sv_maxclients", variables.get("sv_maxclients")))
    current = number(data.get("clients"))
    version = clean(data.get("server")) or clean(variables.get("version"))
    port = number(variables.get("txadminport", variables.get("txadmin_port")))
    if not port or port > 65535 or flag(variables.get("sv_endpointprivacy")) or flag(variables.get("sv_lan")):
        port = None
    return {
        "name": clean(variables.get("sv_projectname")) or clean(data.get("hostname")),
        "description": clean(variables.get("sv_projectdesc")),
        "join_code": code,
        "status": listing_status(data),
        "endpoints": published_endpoints(data, variables),
        "players": current,
        "max_players": maximum,
        "free_slots": max(0, maximum - current) if maximum is not None and current is not None else None,
        "player_names": public_players(data),
        "owner": clean(data.get("ownerName")),
        "language": clean(variables.get("locale")) or clean(variables.get("language")),
        "country": clean(data.get("country")) or clean(variables.get("country")) or clean(variables.get("sv_country")),
        "tags": [tag.strip() for tag in tags.split(",") if tag.strip()] if tags else None,
        "game_build": number(variables.get("sv_enforcegamebuild")),
        "server_version": version,
        "server_build": server_build(data, version),
        "hosting_provider": clean(data.get("hostingProvider")) or clean(variables.get("hosting_provider"))
                            or clean(variables.get("hoster")),
        "hosting_location": clean(data.get("hostingLocation")) or clean(variables.get("hosting_location"))
                            or clean(variables.get("server_location")),
        "txadmin_port": port,
        "onesync": None if sync is None else "Enabled" if sync else "Disabled",
        "resource_count": len(resources) if resources is not None else None,
        "resources": resources,
        "discord": community_link(variables.get("discord") or variables.get("discord_link"), True),
        "website": community_link(variables.get("website") or variables.get("website_url"), False),
    }


def lookup(code: str) -> dict[str, Any]:
    code = parse_code(code)
    try:
        with requests.get(LISTING + code, timeout=(4, 10), allow_redirects=False, stream=True,
                          headers={"Accept": "application/json", "User-Agent": f"CFXScope/{VERSION}"}) as response:
            if response.status_code == 429:
                retry = number(response.headers.get("Retry-After"))
                raise RateLimited(max(1, retry if retry is not None else 60))
            if response.status_code in {404, 410}:
                raise ListingError("No public listing found. The code may be invalid, offline or unlisted.")
            if response.status_code != 200:
                raise ListingError(f"CFX listing unavailable (HTTP {response.status_code}).")
            body = bytearray()
            for chunk in response.iter_content(65536):
                body.extend(chunk)
                if len(body) > MAX_BYTES:
                    raise ListingError("The listing exceeded the response size limit.")
            payload = json.loads(body)
    except requests.Timeout as exc:
        raise ListingError("The listing request timed out.") from exc
    except requests.RequestException as exc:
        raise ListingError("Unable to reach the CFX listing service.") from exc
    except (ValueError, RecursionError) as exc:
        raise ListingError("The listing service returned invalid JSON.") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("Data"), dict):
        raise ListingError("No public listing is available for this code.")
    if payload.get("EndPoint", code) != code:
        raise ListingError("The listing did not match the requested code.")
    return extract(code, payload["Data"])


def title(text: str) -> None:
    if not sys.stdout.isatty():
        return
    if os.name == "nt":
        ctypes.windll.kernel32.SetConsoleTitleW(text)
    elif os.getenv("TERM") not in {None, "dumb"}:
        print(f"\033]0;{text}\007", end="", flush=True)


def style(text: str, color: str) -> str:
    return color + text + Style.RESET_ALL if COLOR else text


BANNER_WIDTH = max(map(len, BANNER.splitlines()))
INITIAL_MARGIN = max(0, (shutil.get_terminal_size().columns - BANNER_WIDTH) // 2)


def layout() -> tuple[str, int]:
    columns = shutil.get_terminal_size().columns
    width = min(columns, BANNER_WIDTH)
    # Keep subsequent lists aligned with the report when the window grows.
    margin = min(INITIAL_MARGIN, (columns - width) // 2) if sys.stdout.isatty() else 0
    return " " * margin, width


def message(symbol: str, text: str) -> None:
    margin, width = layout()
    color = {"-": Fore.LIGHTRED_EX, "!": Fore.LIGHTYELLOW_EX, "+": Fore.LIGHTGREEN_EX}[symbol]
    for line in textwrap.wrap(text, max(1, width - 2)):
        print(margin + style("• ", color) + line)


def clear_screen(*, history: bool = False) -> None:
    if TERMINAL_CONTROLS:
        # Clear the visible screen on view changes and scrollback only on New lookup.
        print("\033[2J\033[H" + ("\033[3J" if history else ""), end="", flush=True)


def banner() -> None:
    clear_screen()
    margin, width = layout()
    if width >= BANNER_WIDTH:
        palette = ["178;231;255", "164;216;255", "151;201;255",
                   "137;185;255", "124;170;255", "110;155;255"]
        art = Colorate.Vertical(palette, BANNER) + Style.RESET_ALL if COLOR else BANNER
        print()
        print(textwrap.indent(art, margin))
    else:
        print(margin + style("CFXScope", ACCENT))
    print()
    label = f"Server lookup  /  v{VERSION}"
    author = "WQZX"
    if len(label) + len(author) + 1 <= width:
        print(margin + style(label.ljust(width - len(author)), SECONDARY) + style(author, PRIMARY))
    else:
        print(margin + style(label, SECONDARY))
    print(margin + style("─" * width, RULE))


def prompt(label: str, hint: str = "") -> str:
    margin, width = layout()
    line = style(label, PRIMARY)
    if hint and len(label) + len(hint) + 1 <= width:
        line += " " * (width - len(label) - len(hint)) + style(hint, SECONDARY)
    print(margin + line)
    return margin + style("❯", CURSOR) + "  "


@contextmanager
def spinner() -> Iterator[None]:
    label = "Retrieving server information..."
    if not COLOR:
        yield
        return
    margin, width = layout()
    label = label[:max(1, width - 2)]
    stopped = threading.Event()

    def animate() -> None:
        frames = "|/-\\"
        index = 0
        while not stopped.is_set():
            print(f"\r{margin}{style(frames[index % len(frames)], CURSOR)} {style(label, SECONDARY)}", end="", flush=True)
            index += 1
            stopped.wait(0.1)

    worker = threading.Thread(target=animate, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stopped.set()
        worker.join()
        print("\r\033[2K", end="", flush=True)


def fields(report: dict[str, Any]) -> dict[str, list[tuple[str, object]]]:
    def joined(key: str) -> str | None:
        return ", ".join(report[key]) if report[key] else None

    players, maximum = report["players"], report["max_players"]
    counts = None if players is None and maximum is None else (
        f"{players if players is not None else UNAVAILABLE}/{maximum if maximum is not None else UNAVAILABLE}"
    )
    return {
        "Server": [
            ("Name", report["name"]), ("Description", report["description"]),
            ("Status", report["status"]), ("Join Code", report["join_code"]),
            ("Players online", counts), ("Free slots", report["free_slots"]),
            ("Owner", report["owner"]), ("Language", report["language"]),
            ("Country", report["country"]), ("Tags", joined("tags")),
        ],
        "Hosting": [
            ("Provider", report["hosting_provider"]), ("Host location", report["hosting_location"]),
            ("Endpoint", joined("endpoints")), ("txAdmin port", report["txadmin_port"]),
        ],
        "Technical": [
            ("Server Build", report["server_build"]),
            ("Game Build", report["game_build"]), ("Server Version", report["server_version"]),
            ("OneSync", report["onesync"]), ("Resources", report["resource_count"]),
        ],
        "Community": [("Discord", report["discord"]), ("Website", report["website"])],
    }


def section_header(title: str, width: int, terminal: bool) -> str:
    rule = "─" * max(0, width - len(title) - 2)
    if terminal:
        return style(title, ACCENT) + "  " + style(rule, RULE)
    return title + "  " + rule


def render(report: dict[str, Any], terminal: bool) -> str:
    margin, width = layout() if terminal else ("", 92)
    lines = []
    for section, rows in fields(report).items():
        lines.append(margin + section_header(section, width, terminal))
        for label, raw in rows:
            text = str(raw) if raw is not None else UNAVAILABLE
            name = label.ljust(16)
            if terminal:
                name = style(name, SECONDARY)
            wrapped = textwrap.wrap(text, max(1, width - 16))
            for index, value in enumerate(wrapped):
                if terminal:
                    value = style(value, SECONDARY if raw is None else PRIMARY)
                lines.append(margin + (name if index == 0 else " " * 16) + value)
        lines.append("")
    return "\n".join(lines)


def numbered_list(names: list[str] | None, empty_message: str) -> str:
    if names is None:
        return UNAVAILABLE
    if not names:
        return empty_message
    return "\n".join(f"{i:>4}  {name}" for i, name in enumerate(names, 1))


def export(report: dict[str, Any], extension: str) -> Path:
    code = parse_code(report["join_code"])
    folder = Path("exports")
    folder.mkdir(exist_ok=True)
    destination = folder / f"{code}.{extension}"
    if extension == "json":
        content = json.dumps(report, ensure_ascii=False, indent=2)
    else:
        resources = numbered_list(report["resources"], "No resources listed.")
        players = numbered_list(report["player_names"], "No players online.")
        content = (f"CFXScope {VERSION} / WQZX\n\n{render(report, False)}"
                   f"\nPublic Players\n{players}\n\nPublic Resources\n{resources}")
    destination.write_text(content + "\n", encoding="utf-8")
    return destination


def show_list(title: str, names: list[str] | None, empty_message: str) -> None:
    clear_screen()
    margin, width = layout()
    heading = f"{title}  /  {len(names)}" if names is not None else title
    print(margin + section_header(heading, width, True))
    if not names:
        print(margin + style(UNAVAILABLE if names is None else empty_message, SECONDARY))
    else:
        generic_names = title == "Players" and sum(name.casefold() == "player" for name in names) > 1
        if generic_names:
            note = "CFX supplied the same Player label for multiple entries."
            for line in textwrap.wrap(note, width):
                print(margin + style(line, SECONDARY))
            print()
        digits = max(2, len(str(len(names))))
        for index, name in enumerate(names, 1):
            number = style(str(index).zfill(digits), ACCENT)
            separator = style("  ·  ", RULE)
            label = "Name unavailable" if generic_names and name.casefold() == "player" else name
            print(f"{margin}{number}{separator}{style(label, SECONDARY if label != name else PRIMARY)}")
    print()


def menu(report: dict[str, Any]) -> bool:
    actions = [("1", "View resources"), ("2", "Export JSON"), ("3", "Export TXT"),
               ("4", "New lookup"), ("5", "View players"), ("0", "Exit")]
    while True:
        margin, width = layout()
        print(margin + section_header("Actions", width, True))
        columns = min(3, max(1, width // 18))
        cell = width // columns
        for start in range(0, len(actions), columns):
            row = actions[start:start + columns]
            entries = [style(key, ACCENT) + "  " + style(label.ljust(cell - 3), PRIMARY)
                       for key, label in row]
            print(margin + "".join(entries))
        print()
        choice = input(prompt("Select an option")).strip()
        if choice == "0":
            return False
        if choice == "4":
            clear_screen(history=True)
            return True
        if choice == "1":
            show_list("Resources", report["resources"], "No resources listed.")
        elif choice == "5":
            show_list("Players", report["player_names"], "No players online.")
        elif choice in {"2", "3"}:
            try:
                path = export(report, "json" if choice == "2" else "txt")
                message("+", f"Saved {path}")
            except OSError as exc:
                message("-", f"Export failed: {exc.strerror or 'Unable to write the file.'}")
        else:
            message("!", "Select an option from 0 to 5.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Read public FiveM server listings by CFX join code.")
    parser.add_argument("code", nargs="?", help="CFX join link or code for a single lookup")
    parser.add_argument("--version", action="version", version=f"CFXScope {VERSION}")
    args = parser.parse_args()
    interactive = args.code is None
    retry_after = 0.0
    try:
        while True:
            title("CFXScope | Server lookup")
            if interactive:
                banner()
                print()
                value = input(prompt("CFX join link or code", "exit to quit")).strip()
                if value.lower() in {"exit", "quit", "0"}:
                    return 0
            else:
                value = args.code
            try:
                code = parse_code(value)
                remaining = math.ceil(retry_after - time.monotonic())
                if remaining > 0:
                    raise RateLimited(remaining)
                title(f"CFXScope | Looking up {code}")
                with spinner():
                    report = lookup(code)
            except (ValueError, ListingError) as exc:
                if isinstance(exc, RateLimited) and retry_after <= time.monotonic():
                    retry_after = time.monotonic() + exc.seconds
                message("-", str(exc))
                if not interactive:
                    return 2 if isinstance(exc, ValueError) else 1
                input(layout()[0] + "Press Enter to continue...")
                continue
            title(f"CFXScope | {code}")
            if interactive:
                clear_screen()
            print(render(report, True))
            if not interactive or not menu(report):
                return 0
    except EOFError:
        return 0
    except KeyboardInterrupt:
        print()
        message("!", "Lookup cancelled.")
        return 130
    finally:
        title("CFXScope")


if __name__ == "__main__":
    raise SystemExit(main())
