# Multi-Supplier Scan & Import

InvenTree 1.7.x plugin (package `inventree-scan-import`, module `inventree_scan_import`, plugin slug `scan-import`). Scan DigiKey, Mouser and LCSC packaging with a USB barcode scanner and, eventually, receive the parts into stock without a purchase order.

Status: Milestone 1 of 4. Decoding and review only. The plugin does not yet create stock or parts, and does not call any supplier API.

## What it does now

Adds a **Scan & Receive** navigation item. The page is served at `/web/plugin/scan-import/receive` and takes input from a USB HID keyboard-wedge scanner.

- Decodes DigiKey 2D DataMatrix labels (ISO/IEC 15434 format 06) and bare DigiKey `-ND` part number barcodes.
- Shows supplier SKU, manufacturer part number (MPN), quantity, lot, date code, country, warnings, and the raw scan (control characters shown as GS, RS, EOT).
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

Requires InvenTree 1.7.0 or later. The frontend bundle is prebuilt into `inventree_scan_import/static`, so no Node is needed.

1. Add the package to `plugins.txt` in the InvenTree data volume (the directory holding `config.yaml`). Either form works:

   ```text
   # from git
   inventree-scan-import @ git+https://<your-git-host>/inventree-scan-import.git

   # or from a built wheel placed in the data volume
   /home/inventree/data/inventree_scan_import-0.1.0-py3-none-any.whl
   ```

2. Enable plugin support in the container environment:

   ```text
   INVENTREE_PLUGINS_ENABLED=True
   ```

3. Restart the containers (server and worker). In containers the plugin virtual environment is ephemeral, so keep **Check Plugins on Startup** enabled in the plugin settings; it reinstalls `plugins.txt` on every start. To install immediately instead:

   ```bash
   docker compose run --rm inventree-server invoke plugins
   ```

   The InvenTree docs do not require `invoke static` for plugin installs. If the page does not load its script after an upgrade, run `invoke static` in the server container.

4. In **Admin Center > Plugin settings** enable:
   - Enable URL integration (`ENABLE_PLUGINS_URL`)
   - Enable interface integration (`ENABLE_PLUGINS_INTERFACE`)

5. In **Admin Center > Plugins**, find "Scan & Import" and activate it, then reload the web page. "Scan & Receive" appears in the navigation.

## Scanner setup

The page needs the scanner in USB HID keyboard-wedge mode, with Enter as the terminating suffix.

**Group separators.** Many scanners drop the GS (ASCII 29) separators of a DataMatrix code in wedge mode. When they are lost, the plugin recovers DigiKey fields from label structure, but warns, and some fields (for example the MPN when the label does not repeat the DigiKey part number) may stay blank. Best fix: configure the scanner to send control characters as Ctrl chords or glyphs.

| Character | Send as | Also accepted |
|---|---|---|
| GS (29) | Ctrl+] | Alt-code glyph `↔` |
| RS (30) | Ctrl+^ | Alt-code glyph `▲` |
| EOT (4) | Ctrl+D | Alt-code glyph `♦` |

**Garbled scans.** When keyboard-wedge speed is too high, scans can arrive with a shifted header (`{)>` instead of `[)>`; this one is repaired automatically), dropped characters, repeated characters or a truncated tail. Lower the scanner's inter-character delay or transmit speed. Rescan whenever a warning says the scan may be garbled or a field could not be located.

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

### Layout

- `inventree_scan_import/plugin.py`: plugin registration, scan URL, receive page route and navigation item.
- `inventree_scan_import/scanner/`: pure-Python decoding with no Django dependency (keyboard-wedge normalization, ISO/IEC 15434 envelope, DigiKey parsing).
- `inventree_scan_import/api/scan_views.py`: the scan endpoint.
- `inventree_scan_import/tests/barcode_payloads.py`: real captures from a USB scanner, byte for byte (dropped separators, shifted header, dropped characters, truncated tails), plus separator-intact scans from InvenTree's own supplier barcode tests. Add new misbehaving scans here with a test.
- `frontend/src/`: the receive page (`ReceivePage.tsx`) and Ctrl-chord capture (`keyboardWedgeCapture.ts`).

## License

MIT. See [LICENSE](LICENSE).
