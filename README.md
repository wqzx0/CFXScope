<h1 align="center">CFXScope</h1>

<p align="center">Look up public FiveM server listings using a CFX join code or link.</p>

<p align="center">Python 3.11+ · CLI · <a href="https://github.com/wqzx0">WQZX</a></p>

<p align="center">
  <img src="assets/preview.webp" alt="CFXScope terminal showing a FiveM server listing and available actions">
</p>

## Features

- Accepts a six- or seven-character CFX join code or a `cfx.re/join/` link.
- Displays server identity, online player counts, free slots, advertised endpoints, location, tags, FXServer build, game build, version, OneSync and community links when available.
- Shows public player display names and published hosting provider, hosting location and txAdmin port fields.
- Lists public resources and exports UTF-8 JSON or plain text.
- Handles missing fields, timeouts, rate limits and invalid input.

## Installation

Use Python 3.11 or later on Windows or Linux. From the project directory, create a virtual environment and install the dependencies.

**Windows PowerShell**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

**Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py
```

## Usage

Start `main.py` without arguments for interactive mode. Enter a code or link, then select **1** to view resources, **2** or **3** to export, **4** for a new lookup, **5** to view public player names, or **0** to exit. Ctrl+C cancels the session.

Resource and player views show the full public list in its original order, with a count and numbered entries. The actions menu follows each list. When CFX repeats the generic `Player` label, the viewer marks the names as unavailable. Exports retain the published labels.

New lookup clears the terminal view and, on supported terminals, the scrollback for that tab. Saved exports remain on disk.

For a single report, pass the join code as an argument. Each form below uses an illustrative code. Substitute a current code from the public FiveM listing.

```text
python main.py https://cfx.re/join/abcdef
python main.py cfx.re/join/abcdef
python main.py abcdef
```

Exports go to `exports/<code>.json` and `exports/<code>.txt` under the current working directory. Re-exporting replaces the corresponding file. JSON uses `null` for missing fields. Set `NO_COLOR=1` to disable ANSI styling.

## Example output

```text
Server lookup  /  v1.0.0                                         WQZX
─────────────────────────────────────────────────────────────────────

CFX join link or code                                    exit to quit
❯  abc
• Enter a 6- or 7-character join code or a cfx.re/join/ link.
```

## Data and limitations

The player count comes from the listing. The displayed roster can be shorter when names are withheld. Both export formats include published display names only, without player identifiers, IP addresses or profile links.

The server build is the FXServer artifact number. The game build is the configured GTA V build. Hosting details and the txAdmin port are shown only when explicitly published. CFXScope does not infer a provider from an IP address, guess a port or test an admin interface.

CFXScope sends a single HTTPS request per lookup to the [public CFX listing service](https://frontend.cfx-services.net/). It reads published listing fields only. It never contacts game servers, resolves hostnames to discover addresses, requests player profiles or attempts to bypass privacy controls. Only public IP-and-port pairs explicitly advertised in `connectEndPoints` qualify for display.

The status comes from the listing. **Online (listed)** means a listing was seen within five minutes, not that a connection was tested. A missing listing can mean an invalid code, an offline server or an unlisted server. The country is shown only when published. Information may be incomplete or stale. Rate-limit replies pause further lookups in the current session.

This independent utility is unaffiliated with Cfx.re or FiveM.

## License

[MIT](LICENSE)
