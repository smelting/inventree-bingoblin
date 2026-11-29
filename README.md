# Multi-Supplier Scan & Import

InvenTree 1.7.x plugin (package `inventree-scan-import`, module `inventree_scan_import`, plugin slug `scan-import`). Scan DigiKey, Mouser and LCSC packaging with a USB barcode scanner and, eventually, receive the parts into stock without a purchase order.

Status: Milestone 1 of 4. Decoding and review only. The plugin does not yet create stock or parts, and does not call any supplier API.

## What it does now

Adds a **Scan & Receive** navigation item. The page is served at `/web/plugin/scan-import/receive` and takes input from a USB HID keyboard-wedge scanner.

- Decodes DigiKey 2D DataMatrix labels (ISO/IEC 15434 format 06) and bare DigiKey `-ND` part number barcodes.
- Shows supplier SKU, manufacturer part number (MPN), quantity, lot, date code, country, warnings, and the raw scan as typed (control characters shown as GS, RS, EOT; a backtick stays a backtick).
- A garbled scan is shown as a red **Garbled scan — rescan this label**; its fields appear only struck through under an "unreliable, not used" disclosure.
- A **Scanner setup** tab: a step-by-step wizard for a supported scanner (NETUM C750) that shows one Code 128 code at a time, reads each setting back from the scanner, and judges a test scan that names the missing setting. Nothing typed there reaches the Receive queue.
- Manual entry of supplier (DigiKey, Mouser or LCSC) plus SKU, for parts whose barcode is not readable. No format check is made for Mouser and LCSC. DigiKey SKUs not ending in `-ND` get a warning.
- Scans are queued in order and decoded one at a time. None are dropped, even when scanning faster than the server answers.
- Mouser and LCSC barcodes are not decoded yet; scanning one reports an error and asks for manual entry.

The decode endpoint is `POST /plugin/scan-import/scan/` (authenticated users only). It takes either `barcode`, or `supplier` plus `supplier_sku`.

### Field identity rules

| DataMatrix field | Meaning |
|---|---|
| `30P` | DigiKey part number (supplier SKU) |
| `1P` | Manufacturer part number (MPN) |
| `P` | Customer part number, or the DigiKey part number when the order has none |

`P` and `1P` are never confused. Uncertain fields are left blank with a warning, never guessed. For example, a `P` that is not in `-ND` form, with no `30P`, is reported as the customer part number and the SKU stays blank.

## Roadmap

| Milestone | Scope |
|---|---|
| 1 (this version) | Scan page, DigiKey decoding, manual entry, scan queue |
| 2 | DigiKey API lookup and matching: manufacturer + MPN first, then supplier SKU, no fuzzy merging |
| 3 | Atomic creation of Part, ManufacturerPart, SupplierPart and StockItem, and stock add |
| 4 | Mouser and LCSC labels |

## Installation (Docker)

Requires InvenTree 1.7.0 or later, with `INVENTREE_PLUGINS_ENABLED=True` in the container environment. The frontend bundle is prebuilt into `inventree_scan_import/static`, so no Node is needed.

### Option A: from the InvenTree plugin menu

1. Sign in as a superuser. Open **Admin Center > Plugins** and click the **Install Plugin** button above the plugin table.
2. Fill in:

   | Field | Value |
   |---|---|
   | Package Name | `inventree-scan-import` |
   | Source URL | `git+https://github.com/smelting/inventree-scan-import.git` |
   | Version | leave empty |

   The Source URL must start with `git+https://`. A plain `https://` URL is treated as a package index, not a git repository, and the install fails.
3. Tick **Confirm plugin installation** and click **Install**. InvenTree installs the package with pip, records it in `plugins.txt`, reloads plugins and collects the plugin's static files.
4. Keep **Check Plugins on Startup** enabled in **Admin Center > Plugin settings**. The container's Python environment is rebuilt on every start, and this setting reinstalls everything in `plugins.txt`.

Install from the menu fails with "plugin installation is disabled" when `INVENTREE_PLUGIN_NOINSTALL` is set, or when plugins are not enabled; use option B in that case.

### Option B: through `plugins.txt`

1. Add one line to `plugins.txt` in the InvenTree data volume (the directory holding `config.yaml`):

   ```text
   inventree-scan-import @ git+https://github.com/smelting/inventree-scan-import.git
   ```

   A built wheel placed in the data volume also works, for example `/home/inventree/data/inventree_scan_import-0.1.0-py3-none-any.whl`.
2. Restart the server and worker containers with **Check Plugins on Startup** enabled, or install immediately:

   ```bash
   docker compose run --rm inventree-server invoke plugins
   ```

   If the page does not load its script after an upgrade, run `invoke static` in the server container.

### Then, for either option

1. In **Admin Center > Plugin settings** enable:
   - Enable URL integration (`ENABLE_PLUGINS_URL`)
   - Enable interface integration (`ENABLE_PLUGINS_INTERFACE`)
2. In **Admin Center > Plugins**, find "Scan & Import" and activate it.
3. Collect the plugin's static files. InvenTree copies them only for plugins that are already active, so a plugin installed and then activated has none yet:

   ```bash
   docker compose exec inventree-server invoke static
   ```

   Restarting the server and worker containers does the same while **Check Plugins on Startup** is enabled. Skipping this step shows "Failed to load module: .../static/plugins/scan-import/ReceivePage.js" on the page.
4. Reload the web page. **Scan & Receive** appears as a tab in the top navigation bar.

To pin a version instead of tracking `main`, append a tag or commit hash to the URL, for example `git+https://github.com/smelting/inventree-scan-import.git@v0.1.0`.

## Scanner setup

USB HID keyboard-wedge mode, Enter as the terminating suffix. A DataMatrix carries the control characters GS, RS and EOT, which a keyboard has no keys for. Prefer a scanner configured never to type Alt codes: on Windows an Alt+Numpad code can leave Shift or Alt stuck, which garbles scans and fires Chrome shortcuts.

| Separator form | Status |
|---|---|
| GS typed as a backtick, other control characters dropped | Recommended. The plugin turns `` ` `` back into GS inside a `` [)>06` `` envelope |
| Ctrl chords (Ctrl+] GS, Ctrl+^ RS, Ctrl+D EOT) | Accepted |
| Windows Alt codes, or their glyphs `↔` `▲` `♦` | Accepted, but can desynchronize Shift/Alt |
| Dropped without replacement | Fields recovered from label structure, with a warning; some may stay blank |

The scanner's keyboard layout must match the Windows keyboard layout, since the backtick is sent as a key position (and is a dead key on some layouts).

**Garbled scans.** Shifted header (`{)>`, repaired automatically), dropped, repeated or reordered characters, truncated tail. The page flags them red and uses nothing from them. Rescan.

### NETUM C750

Open **Scan & Receive > Scanner setup**. The wizard shows exactly one code on screen at a time, since the C750 imager reads whichever code is closest to its aim.

- **Check my scanner** reads the keyboard speed and the replacement rule, then judges a test scan. It changes nothing; when all pass the page says "Scanner is configured".
- **Configure step by step** runs each step as a set phase (scan the set code, press "I scanned it (it beeped)") and a check phase (scan the read code; the scanner types its reply, which is judged as soon as its Enter arrives). A passed check advances after about a second; a failed one says what is wrong and leads back to the set code. With no reply after 6 s the page hints to scan the code shown.

The stepper above the wizard marks the passed steps and jumps back to any step. Every keystroke on this tab goes to the wizard, even when focus has drifted elsewhere on the page.

| Step | Set code | Read code | Expected reply |
|---|---|---|---|
| 1 | `%KB#SP1` (factory top speed, ~4 ms per key) | `%KB#SP` | `KB SP=1` |
| 2 | `$DATA#7000#` (clear replacement rules) | `$DATA#700A#` | `nul` |
| 3 | `` $DATA#7001\x1D01`# `` (GS becomes a backtick; `\x1D` is four literal characters) | `$DATA#700A#` | `` -` ``, still preceded by GS (or its Alt code) until step 4 |
| 4 | `$KEY#M3` (control characters below 0x20 are not typed at all) | `$DATA#700A#` | exactly `` -` ``, with no Alt key presses |
| Test scan | DigiKey 2D label | | `` [)>06`P…`1P…`…`20Z000… `` and Enter, in one burst of ~1 s, no Alt, no control characters |

Replies verified on a C750 (each ends with Enter):

| Read code | Reply | Meaning |
|---|---|---|
| `%KB#SP` | `KB SP=1` | Factory top speed |
| `%KB#SP` | `KB SP=4` | Speed 4 |
| `%KB#SP` | `KB SP=15` | Slowest speed: a label arrives in ~20-character chunks with ~2 s pauses |
| `$DATA#700A#` | `nul` | No replacement rule |
| `$DATA#700A#` | `` -` `` | GS becomes a backtick, plain-key mode on (GS itself is dropped) |
| `$DATA#700A#` | GS as an Alt code, then `` -` `` | GS becomes a backtick, but control characters are still Alt codes (`$KEY#M0`) |
| `$LAN#` | `Language=EN` | |
| `$KB#OS` | `Windows` | |

**Pitfall: `%KB#SP?` is not a read code.** The manual lists it as "read keyboard speed", but it sets the slowest speed (15). The page never shows it; the read code is `%KB#SP`. If labels arrive in slow bursts, run step 1 again.

**Use the USB cable.** Over the 2.4G receiver or Bluetooth, some computers drop characters from a label or leave Shift stuck, at every keyboard speed. Every failed check and test scan on the page says to connect the cable.

- The scanner keeps one replacement rule; each new rule overwrites the previous one. A failed rule check leads back to step 2.
- **Undo** (collapsed at the bottom) shows the factory codes `$KEY#M0` (Alt codes again) and `$DATA#7000#` (no replacement) one at a time, with a Next button.
- Long dense Code 128 symbols (~40 characters) do not scan off a monitor; these codes are at most 18 characters and drawn on whole device pixels.

## Development

Needs `git`, [`uv`](https://docs.astral.sh/uv/) and network access.

```bash
scripts/create_inventree_test_environment.sh   # clones InvenTree 1.7.4 into .dev/, uv venv (Python 3.14),
                                               # installs requirements, dev requirements, and this plugin editable
scripts/run_tests.sh                           # full suite through InvenTree's test runner (sqlite)
scripts/run_tests.sh inventree_scan_import.tests.test_plugin_integration   # one module
```

Override with `INVENTREE_TARGET_VERSION` or `PYTHON_VERSION` when creating the environment.

Decoding unit tests only (pure Python, no InvenTree database):

```bash
.dev/venv/bin/python -m unittest inventree_scan_import.tests.test_barcode_decoding
```

Build the frontend (writes into `inventree_scan_import/static`):

```bash
cd frontend
npm install
npm run build     # tsc -b && vite build --emptyOutDir
npm run dev       # vite dev server using vite.dev.config.ts
```

React and Mantine are provided by the InvenTree frontend at runtime and are externals in the bundle. Commit the rebuilt `static/` directory, since installs rely on it.

### Browser tests

Playwright tests in `e2e/` type scans into the real Scan & Receive page of a throwaway InvenTree 1.7.4 and check the decode request the page posts. Keystrokes go through the Chrome DevTools Protocol (`Input.dispatchKeyEvent`), so they are trusted events at scanner speed (about 1 key per ms), and Chrome inserts text natively. They live outside the plugin package, so `scripts/run_tests.sh` does not pick them up.

`scripts/create_inventree_test_environment.sh` installs Playwright and Chromium. Without root, missing Chromium libraries are unpacked into `.dev/` by `scripts/provide_chromium_system_libraries.sh`; with root, `sudo .dev/venv/bin/playwright install-deps chromium` is the cleaner fix.

```bash
scripts/run_browser_tests.sh                   # prepare and start InvenTree, run e2e/ headless, stop it
scripts/run_browser_tests.sh -k recorded -x    # extra arguments go to pytest (--headed, -k, -x, ...)
scripts/start_inventree_dev_server.sh          # just the server: http://127.0.0.1:8765, admin / scan-import-e2e-throwaway
SCAN_IMPORT_BUNDLE_GIT_REF=f67eef2 scripts/run_browser_tests.sh   # test the page bundle as committed at a git ref
BROWSER_TEST_CPU_THROTTLING_RATE=6 scripts/run_browser_tests.sh   # slow the page's CPU like a weak PC
```

The server keeps its data in `.dev/e2e-data` (sqlite) and is prepared idempotently: migrations, admin user, URL and interface plugin integration enabled, plugin activated, static files collected, and InvenTree's prebuilt web frontend downloaded once with `invoke frontend-download --tag 1.7.4`. `run_browser_tests.sh` reuses a server already listening on `BROWSER_TEST_SERVER_PORT` (default 8765), so restart that server after rebuilding the frontend.

Scans come from two places:

- `e2e/recordings/*.json`: real scanner sessions captured in Windows Chrome. Each holds the keystrokes with their timing, the barcode they type, and every browser event Windows logged. `e2e/test_keystroke_replay_fidelity.py` checks that the replay fires exactly those events.

`e2e/test_scanner_setup_tab.py` screenshots every setup barcode at device scale 1, 1.25 and 2 and decodes it with zxing-cpp, which must return its exact content.
- `keystrokes_typing_barcode()` in `e2e/keystroke_scripts.py`: any barcode string, for example from `inventree_scan_import/tests/barcode_payloads.py`, with a separator mode (Windows Alt code delivered only as keypress, Alt-code glyph inserted, control character inserted, Ctrl chord) and an inter-key delay.

To add a recording, log a scan in Windows Chrome with a page that writes `+Xms keydown key=... code=... mods=...` lines (keydown, keypress, beforeinput, input, keyup), then convert it, replacing order and invoice numbers with same-length dummies:

```bash
.dev/venv/bin/python e2e/convert_windows_key_event_log.py scan-log.txt e2e/recordings/<name>.json \
    --description "What was scanned, the scanner and its settings" \
    --replace-digits 1K<real-sales-order>=1K10000001 --replace-digits 10K<real-invoice>=10K200000002
```

### Layout

- `inventree_scan_import/plugin.py`: plugin registration, scan URL, receive page route and navigation item.
- `inventree_scan_import/scanner/`: pure-Python decoding with no Django dependency (keyboard-wedge normalization, ISO/IEC 15434 envelope, DigiKey parsing).
- `inventree_scan_import/api/scan_views.py`: the scan endpoint.
- `inventree_scan_import/tests/barcode_payloads.py`: real captures from a USB scanner, byte for byte (dropped separators, shifted header, dropped characters, truncated tails), plus separator-intact scans from InvenTree's own supplier barcode tests. Add new misbehaving scans here with a test.
- `frontend/src/`: the receive page (`ReceivePage.tsx`), keyboard-wedge capture (`keyboardWedgeCapture.ts`), the Scanner setup tab (`ScannerSetupTab.tsx`), scanner profiles as data (`scannerSetupProfiles.ts`; add a scanner model there), test-scan diagnosis (`testScanDiagnosis.ts`) and a Code 128 Code Set B encoder (`code128.ts`, `Code128Barcode.tsx`). Unit tests: `cd frontend && npm test`.
- `e2e/`: Playwright browser tests, keystroke recordings and the CDP keystroke replay.

## License

MIT. See [LICENSE](LICENSE).
