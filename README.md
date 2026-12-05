# BinGoblin for InvenTree

*A goblin that sorts your loose parts into their bins.*

Formerly named inventree-scan-import.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![InvenTree](https://img.shields.io/badge/InvenTree-%E2%89%A5%201.7.0-blue.svg)](https://inventree.org)
[![Python](https://img.shields.io/badge/python-%E2%89%A5%203.11-blue.svg)](pyproject.toml)

Scan the bags from your component orders with a USB barcode scanner and receive them into InvenTree stock. No typing, no purchase order.

![A scanned DigiKey bag on the BinGoblin page: what Receive will create, the part parameters from DigiKey, category and quantity](docs/images/scan-and-receive.png)

## Why

If you build a lot of boards, you order a lot of loose parts. Each order is a pile of small bags, and typing every one into InvenTree is slow and error-prone. The labels on those bags already carry everything InvenTree needs: the supplier part number, the manufacturer part number, the quantity and the lot. This plugin reads them.

It is built around one rule: **the component's identity must be right.** The manufacturer part number (MPN) is the canonical identity. Values are compared exactly. Nothing is guessed. When the plugin is not certain, it asks you.

## Features

| Supplier | Scan and decode labels | Look up and match | Receive into stock |
|---|---|---|---|
| DigiKey | Yes: picked and prepacked bags (2D DataMatrix), and the 1D part number barcode | Yes, via the DigiKey API | Yes |
| Mouser | Yes: the 2D DataMatrix on Mouser bags | Yes, via the Mouser Search API (free key) | Yes |
| LCSC | Yes: the QR code on LCSC bags | Yes, via LCSC's public product data (no key needed) | Yes |
| Texas Instruments (TI 2D label) | Yes: the DataMatrix on TI's own reel, tube, tray and bag labels | Yes: at DigiKey, by the TI part number with manufacturer Texas Instruments | Yes, as a DigiKey part |
| No supplier (MPN only) | Type the MPN: "Manufacturer part number" in the manual entry | Yes: searched at DigiKey and Mouser at once (LCSC cannot be searched by MPN) | Yes, with no supplier part unless you tick one |

- **BinGoblin page** in the InvenTree web UI. Scans queue in order and none are dropped, even if you scan faster than the server answers.
- **DigiKey lookup.** Every good scan is checked against DigiKey's Product Information API. A label that disagrees with DigiKey waits until you choose, per difference, the label's value, DigiKey's or (for the MPN, after confirming you checked the bag) a typed one; the choices are recorded with the stock item or check. A cut-tape number DigiKey no longer lists is recognised as the same part in other packaging. When DigiKey knows neither the part number nor the MPN on the label, an MPN ending in parentheses (`SM02B-ZESS-TB(LF)(SN)`) is searched again without them, and you confirm the part found.
- **Mouser lookup.** A Mouser bag is looked up by its MPN with Mouser's Search API, exactly. The manufacturer name on the label (often short, like "TI") must agree with Mouser's through an exact name or a remembered pick, or you are asked. Several Mouser part numbers for one MPN make you pick. Manufacturer, category, attributes and photo come from Mouser, and Mouser is its own supplier company with its own remembered choices. Needs a free Mouser Search API key in the plugin settings.
- **LCSC lookup.** An LCSC bag is looked up by its LCSC part number (C17168) on LCSC's public product data; no account or key is needed. A label whose MPN or part number LCSC does not confirm waits for the same per-difference choice. Manufacturer, category, parameters and photo come from LCSC, and LCSC is its own supplier company with its own remembered choices.
- **TI 2D labels.** Texas Instruments' own label names no supplier part, so BinGoblin searches DigiKey for exactly its TI part number (1P, suffixes such as `R` or `/NOPB` kept) made by Texas Instruments, and receives it as that DigiKey part: DigiKey supplier part, parameters, photo and prices, the packaging (Cut Tape, Tape & Reel, Digi-Reel) picked by you. No exact match means nothing is received; the card says so. The lot (31T), date code (D) and ship trace code (1T) are recorded, and the country (23L) becomes its two-letter code. Checked against real TI-store labels (0.19.1); the receipt key (1P, 1T, 31T) stays provisional. See the [TI labels](https://github.com/smelting/inventree-bingoblin/wiki/TI-Labels) wiki page.
- **Manufacturer part number search.** For a bag with no supplier label, pick "Manufacturer part number" and type the MPN. DigiKey and Mouser are searched at the same time, each only when configured, and a failing one never stops the other. Only an exact MPN counts (case and surrounding spaces aside; `#PBF` or `-TR` variants are different parts). One manufacturer is used as is; several are shown for you to pick, with nothing preselected; none lets you type the manufacturer or retry with a supplier part number. You pick which supplier's data fills the card (DigiKey by default). No supplier part is added unless you tick "Also add <supplier> <SKU> as a supplier part". LCSC is left out: it offers MPN search only through its keyed partner API. See the [MPN search](https://github.com/smelting/inventree-bingoblin/wiki/MPN-Search) wiki page.
- **Matching to your InvenTree data.** Existing manufacturers, parts and DigiKey supplier parts are found by exact values. Similar manufacturer names are suggested, never picked for you.
- **One-click receive.** Creates whatever is missing (manufacturer, part, manufacturer part, supplier part) plus a new stock item for the bag, in one all-or-nothing transaction. Or adds a stock item to an existing part.
- **Product photos.** A new part gets DigiKey's product photo as its part image, checked and re-encoded first. A photo problem never stops a receive; the card says why it was skipped. A receive never changes an existing part; Part check can (below).
- **Part parameters.** A new part gets DigiKey's parameters (resistance, tolerance, package, ...) in the InvenTree parameter templates you made. A template with DigiKey's parameter name is filled; any other DigiKey parameter can be mapped to a template once, on the card. Numbers with units are stored only when certain, never guessed. Every template of the part's category is accounted for: one no supplier filled is shown on the card to type in (an LCSC or Mouser bag first gets DigiKey's value for it, labelled "from DigiKey"), and Receive waits until each is filled or you tick "leave the rest empty". A receive never changes an existing part; Part check can (below).
- **Stock check mode.** Scan a bag you already have, type what you counted, and BinGoblin records it on the stock item that bag was received into, through InvenTree's own stock count (with a tracking entry). Before and after quantities are shown.
- **Part check mode.** Scan a bag of an existing part to compare its parameters and photo with DigiKey. Missing values are ticked, values that differ are shown side by side and left unticked, and only what you tick is written. Use it to fix parts received before 0.4.1, whose values had doubled units.
- **Fill from supplier on the part page.** InvenTree's own part page gets a "Fill from supplier" panel: the same part check, without a bag. It uses the part's DigiKey supplier part by default, else its Mouser or LCSC one, else its MPN and manufacturer; with several to choose from you pick. Preview shows the matched product and why, then the ticks; Apply writes only what you tick.
- **Starter categories.** One click creates a recommended electronics category tree: 17 families, 74 leaves and 217 parameter templates named after DigiKey's parameters, with the LCSC and Mouser names for the same parameters and categories. Only what is missing is created, and nothing is changed or deleted. A receive then fills a template from a supplier's differently named parameter (a "starter alias"), and suggests the starter leaf for a DigiKey, LCSC or Mouser category nobody has picked yet. You confirm the suggestion before it is used.
- **Supplier prices.** A receive or check saves the supplier's quantity price breaks for the bag's SKU as InvenTree supplier price breaks, in the supplier's currency, and the card shows the price table. An optional periodic refresh keeps every DigiKey, Mouser and LCSC supplier part's prices current inside each supplier's quota and flags parts the supplier reports obsolete or no longer lists. See [Supplier prices](#supplier-prices).
- **Remembered choices.** Your manufacturer, category and parameter-mapping picks are remembered and reused on later scans. You can list and forget them.
- **Sticky stock location.** Choose a location once; each card can override it.
- **Retry safety.** A retried Receive (after a lost network answer) returns the earlier result instead of saving the bag twice.
- **Duplicate bag detection.** A bag that was already received is flagged, with a link to the earlier stock item so you can adjust or check it out in InvenTree.
- **Garbled-scan detection.** Keyboard-wedge scanners sometimes drop or mangle characters. Such scans are shown in red and never used.
- **Scanner setup tab** with a guided, self-checking setup for the NETUM C750.
- **Manual entry** of a supplier part number when a label will not scan.

## Requirements

- InvenTree **1.7.0 or later**, with plugins enabled.
- For DigiKey bags: a DigiKey API app (free). See [DigiKey API setup](#digikey-api-setup). LCSC bags need nothing.
- A USB 2D barcode scanner in keyboard (HID keyboard-wedge) mode that can read DataMatrix codes.
- A desktop browser for the BinGoblin page.

The frontend is prebuilt into the package, so no Node.js is needed to install it.

## Install

The package is installed from this git repository.

**From the InvenTree plugin manager** (Admin Center > Plugins > Install Plugin):

| Field | Value |
|---|---|
| Package Name | `inventree-bingoblin` |
| Source URL | `git+https://github.com/smelting/inventree-bingoblin.git` |

The Source URL must start with `git+https://`.

**With pip**, in the Python environment InvenTree runs in:

```bash
pip install git+https://github.com/smelting/inventree-bingoblin.git
```

**With Docker**, add this line to `plugins.txt` in your InvenTree data directory and restart the server and worker containers (with **Check Plugins on Startup** enabled):

```text
inventree-bingoblin @ git+https://github.com/smelting/inventree-bingoblin.git
```

Then, in every case:

1. In **Admin Center > Plugin settings**, enable **URL integration** and **interface integration**.
2. In **Admin Center > Plugins**, activate **BinGoblin**.
3. Collect static files (`invoke static`, or restart with **Check Plugins on Startup** enabled).
4. Reload the page. **BinGoblin** appears in the top navigation bar.

Details, version pinning and troubleshooting: [Installation](https://github.com/smelting/inventree-bingoblin/wiki/Installation).

## DigiKey API setup

1. Sign in at [developer.digikey.com](https://developer.digikey.com/) and create an organization if you have none.
2. Create a **Production** app and subscribe it to **Product Information v4**. Sandbox apps return test data.
3. Copy the app's **Client ID** and **Client Secret**.
4. In InvenTree, open **Admin Center > Plugins > BinGoblin** and enter them as **DigiKey client ID** and **DigiKey client secret**.

Both are protected settings: InvenTree shows them as `***` and never sends them back to the browser. A change applies at the next scan, with no restart. The plugin uses client credentials only, so there is no DigiKey login or callback URL.

Optional: turn off **Add product photos to parts** (`DOWNLOAD_PART_PHOTOS`, on by default) if new parts should not get DigiKey's product photo as their image, and Part check should not offer it. Photos are downloaded only over https from `mm.digikey.com`.

Optional: set **DigiKey supplier company** to the supplier in InvenTree that is DigiKey. If it is empty, the plugin uses the only supplier named like "DigiKey", or creates one called "DigiKey" on the first receive.

LCSC needs no setup. **Look up LCSC parts** (`LCSC_LOOKUPS`, on by default) can switch LCSC lookups off; an LCSC bag then stops with "LCSC lookups are switched off". **LCSC supplier company** (`LCSC_SUPPLIER_COMPANY`) works like the DigiKey one, with "LCSC". LCSC photos are downloaded only over https from `assets.lcsc.com`. BinGoblin asks LCSC at most 30 times a minute and remembers each answer for 15 minutes. More: [LCSC](https://github.com/smelting/inventree-bingoblin/wiki/LCSC).

More: [DigiKey API Setup](https://github.com/smelting/inventree-bingoblin/wiki/DigiKey-API-Setup).

## Parameters

A receive fills parameter templates you made; it never creates one. The **Starter categories** tab can create a set of templates for you, once. To set them up:

1. Open **Admin Center > Parameters** and add a template per value you want on your parts, for example **Resistance**, **Tolerance**, **Package**.
2. Set **Model Type** to **Part** (or leave it empty for every model). Templates for other models, and disabled ones, are not offered.
3. Give numeric templates **units** (`ohm`, `F`, `H`, `A`, `V`, `W`) so InvenTree can sort and filter parts by value. InvenTree shows a value followed by the template's units, so BinGoblin stores the number with at most an SI prefix: "51 Ohms" from DigiKey is stored as `51` (shown "51 ohm"), "1500 pF" in an F template as `1500p` (shown "1500p F"). Leave units empty for text such as Tolerance or Package; the text is stored as DigiKey writes it.
4. Receive a new part. Templates whose name matches DigiKey's parameter name fill on their own. Open "N DigiKey parameters not filled" on the card to see why the others were skipped, and map one to a template (or skip it always). The pick is remembered when you press Receive; list or forget picks on the **Parameter mapping** tab.

Templates attached to the part's category (Admin Center > Part Categories, category parameters) are added too, as InvenTree does for a new part, and filled from DigiKey when they match. A category template that no supplier filled gets an input on the card: a select for a template with choices, Yes/No for a checkbox, a value in the template's units (checked by the server, `4.7k`, `100n`), or text; the category's default value is prefilled. For an LCSC or Mouser bag, DigiKey is asked for the same part first (exact MPN, same manufacturer, all packaging variants agreeing, only when DigiKey credentials are set), and its values are prefilled labelled "from DigiKey". Receive waits until every input is filled or you tick **Leave the rest empty**; Part check offers the templates a part lacks the same way. One that stays empty (no default value, nothing from DigiKey) is left off the new part, unless you turn on the plugin setting **Keep empty category parameters** (`KEEP_EMPTY_CATEGORY_PARAMETERS`, off by default). A starter set per part type: [Parameters](https://github.com/smelting/inventree-bingoblin/wiki/Parameters), or let the **Starter categories** tab create one for you ([below](#starter-categories)).

**One template per quantity.** A part gets each quantity once: LCSC's "Package" and DigiKey's "Package / Case" fill the same template, and the category's own templates are matched first. Older parts with two templates for one quantity can be merged on **Settings > Duplicate parameters** (preview, tick the parts, merge; deleting the emptied template is a separate step). API: [docs/api/duplicate-parameters.md](docs/api/duplicate-parameters.md).

## Starter categories

No category tree yet? Open **BinGoblin > Settings > Starter categories**.

1. **Pick the leaves you stock.** Families are ticked as a whole, or one leaf at a time. Expand a leaf to see its parameter templates, each with its units and a badge: **new**, **exists** or **conflict**.
2. **Choose where it goes.** Use **Under** to pick a parent category; the default is the top level.
3. **Create.** Press **Create selected**, check the summary, and press **Create**.

The tree has two levels, such as `Capacitors / MLCC`:

- **Families are structural** and hold no parts.
- **Templates sit on the leaves only.**
- **Numeric templates have units** (`ohm`, `F`, `H`, `V`, `A`, `W`, `Hz`), so InvenTree can sort parts by value.

Existing categories and templates are reused by name. Conflicts are reported and skipped, never changed:

- a template with other units;
- a template that is disabled or a checkbox;
- a leaf that is structural.

If an existing family, or the parent you picked, is not structural, it is flagged. It is changed only if you tick **Make structural**, and InvenTree allows that only when no part sits directly in it.

Creating needs a staff account with the `part_category.add` role, or a superuser.

More: [Starter Categories](https://github.com/smelting/inventree-bingoblin/wiki/Starter-Categories). API: [docs/api/starter-categories.md](docs/api/starter-categories.md).

## Supplier prices

Prices are InvenTree's own supplier price breaks, so InvenTree's part pricing and BOM costing use them.

| When | What happens |
|---|---|
| Scan | The card shows the supplier's price table for the label's SKU. |
| Receive, stock check, part check | The supplier part's price breaks become the supplier's (needs `purchase_order.add` and `purchase_order.delete`). |
| Periodic refresh (off by default) | Every 30 minutes a small batch of due supplier parts, oldest first: at most 50 DigiKey, 25 Mouser and 25 LCSC per run, 900 per supplier per day, and DigiKey stops at its last 100 requests of the day. |
| No answer, an error, no prices | The old prices stay. Replace, never merge. |
| Obsolete, or SKU no longer listed | The part is flagged (metadata and its Note) and listed on **Settings > Pricing**; its SKU is never changed. |

Turn the refresh on in the plugin settings (**Refresh supplier prices**, interval daily, weekly or monthly, per-supplier switches). It needs InvenTree's **Enable schedule integration** and a running worker. **Settings > Pricing** shows the last and next run, the counts, the flagged parts and, for staff, **Refresh now**.

More: [Pricing](https://github.com/smelting/inventree-bingoblin/wiki/Pricing). API: [docs/api/pricing.md](docs/api/pricing.md).

## Quick start

1. **Enable the plugin** and enter your DigiKey credentials (above).
2. **Set up your scanner.** Open **BinGoblin > Settings > Scanner setup**. For a NETUM C750, follow the guided steps. For another scanner, see [Supported scanners](#supported-scanners).
3. **Choose a stock location** at the top of the **Scan** tab.
4. **Scan a bag.** Each scan becomes a card. The plugin decodes the label, looks it up at DigiKey and matches it to InvenTree.
5. **Answer any question** on the card, for example which manufacturer or which category.
6. **Press Receive.** Nothing is written to InvenTree before you do. The card turns green and links to the new stock item.

Card outcomes and what to do about each: [Scanning and Receiving](https://github.com/smelting/inventree-bingoblin/wiki/Scanning-and-Receiving).

## Stock check and part check

The toggle at the top of the **Scan** tab picks what a scan does: **Receive** (the default), **Stock check** or **Part check**. The browser remembers the choice, and each card keeps the mode it was scanned in. A check finds the part as a receive does (by the DigiKey supplier part, otherwise by MPN and manufacturer); when that is not certain, or the part does not exist, the card says why and nothing is written (a missing part can be switched to Receive on the card).
A typed manufacturer part number can be checked too: the part is found by MPN and manufacturer, and a stock check lets you pick the stock item.

- **Stock check** needs the InvenTree permission `stock.change`. The stock item this bag was received into is chosen; otherwise pick one from the part's stock items. Type the count (or press *Use label quantity*) and press **Record count**.
- **Part check** needs `part.change`. Nothing is written until **Apply ticked changes**. Missing parameters and a reformat of the same value are ticked; a different value is not. A part without an image is offered DigiKey's photo, ticked; replacing an existing image is offered unticked.

Details: [Check Mode](https://github.com/smelting/inventree-bingoblin/wiki/Check-Mode).

### On the part page

No bag at hand? Open the part in InvenTree and pick the **Fill from supplier** panel. It lists the part's DigiKey, Mouser and LCSC supplier parts and its manufacturer parts, preselects one only when it is certain which (DigiKey first, then Mouser, then LCSC, then the MPN and manufacturer), and says why. **Preview** identifies the product exactly as a scan would, names it, and shows the part check: empty values ticked, differing ones unticked, the photo when the part has none, the category's missing parameters to fill or leave. When the product is not certain, or is another part, nothing is offered. Viewing needs `part.view`, **Apply ticked changes** needs `part.change`, and the DigiKey requests kept in reserve for scanning are never spent here. What was applied is recorded in the part's metadata, as for a part check.

![The Fill from supplier panel on a part page: the matched KEMET capacitor, a differing tolerance left unticked, missing values ticked](docs/images/part-page-fill-preview.png)

Details: [Part Page](https://github.com/smelting/inventree-bingoblin/wiki/Part-Page) and [docs/api/part-fill.md](docs/api/part-fill.md).

## Supported scanners

Any USB 2D scanner that works as a keyboard (HID keyboard-wedge) and ends each scan with Enter should work.

- **NETUM C750:** guided profile on the Scanner setup tab. It shows one setup code at a time, reads each setting back from the scanner and checks a test scan.
- **Other scanners:** configure them to type the DataMatrix group separator (GS) as a backtick, or as Ctrl+], and not to use Alt codes. The scanner's keyboard layout must match your computer's.

Tips:

- **Prefer the USB cable.** Over a 2.4 GHz dongle or Bluetooth, some computers drop characters or leave Shift stuck.
- Use the scanner's fastest keyboard speed. A slow speed delivers a label in chunks.
- A red **Garbled scan** card means characters were lost on the way in. Rescan.

More: [Scanner Setup](https://github.com/smelting/inventree-bingoblin/wiki/Scanner-Setup).

## Roadmap

| Milestone | Scope | Status |
|---|---|---|
| 1 | Scan page, DigiKey label decoding, scanner setup | Done |
| 2 | DigiKey API lookup, matching to InvenTree, remembered manufacturers | Done |
| 3 | Receive: create records and stock atomically, remembered categories, duplicate detection | Done in 0.3.0 |
| 4 | LCSC labels (done in 0.6.0); Mouser labels | Done in 0.12.0 |
| 5 | Stock check and part check modes on the scan page | Done in 0.5.0 |
| 6 | Starter categories: a recommended category tree with parameter templates | Done in 0.7.0 |
| 7 | BinGoblin page with Scan and Settings tabs | Done in 0.8.0 |
| 8 | Manufacturer part number search for bags with no supplier label | Done in 0.16.0 |
| 9 | Fill from supplier on InvenTree's part page | Done in 0.17.0 |
| 10 | Supplier prices: price breaks on receive and check, periodic refresh | Done in 0.18.0 |
| 11 | TI 2D labels, received as DigiKey parts | Done in 0.19.0; real TI-store labels (7K, N fields) in 0.19.1 |
| Later | Bulk part check, check out stock from a rescan | Planned |

## Documentation

The [wiki](https://github.com/smelting/inventree-bingoblin/wiki) covers installation, scanner setup, how matching works, exactly what gets created in InvenTree, permissions, supported label fields, troubleshooting and the design decisions.

## Contributing

Bug reports and pull requests are welcome. Please [open an issue](https://github.com/smelting/inventree-bingoblin/issues) first for larger changes. A scan that decodes wrongly is most useful with the raw scan text from the card (replace order and invoice numbers with dummies).

The development setup (a throwaway InvenTree with a fake DigiKey API, the test suites and the frontend build) is described in [Development](https://github.com/smelting/inventree-bingoblin/wiki/Development).

## License

MIT. See [LICENSE](LICENSE).
