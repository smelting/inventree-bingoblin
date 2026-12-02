# Pricing API

Supplier prices are InvenTree's own **supplier price breaks** (`SupplierPriceBreak`: quantity, unit price, currency) on the supplier part, so InvenTree's pricing tab, part pricing and BOM costing use them. BinGoblin keeps no prices of its own.

```mermaid
flowchart LR
    A[Receive or check a bag] -->|the bag's SKU| P[(Supplier price breaks)]
    S[Scheduled refresh<br/>every 30 min, small batch] -->|exact SKU only| P
    P --> I[InvenTree pricing,<br/>BOM costing]
    S -->|obsolete / not listed| F[Flag in metadata<br/>+ supplier part Note]
```

| Method | Path | Needs | Does |
|---|---|---|---|
| POST | `identify/` | signed in | The card's price table: `digikey.supplier_prices` (below). |
| POST | `receive/`, `stock-check/`, `part-check/` | the write's own permission, plus `purchase_order.add` and `purchase_order.delete` for the prices | Saves the bag's SKU's prices: `supplier_prices[]`. |
| GET | `pricing/status/` | signed in | Settings › Pricing: settings, last and next run, due counts, flagged parts. |
| POST | `pricing/refresh/` | staff | Runs one budgeted batch now and answers when it is done. |

Paths are under `/plugin/bingoblin/`. A refusal answers 200 with its `outcome` and writes nothing.

## Prices from each supplier

| Supplier | Read from | Currency | Example |
|---|---|---|---|
| DigiKey | `ProductVariations[].StandardPricing[]` `{BreakQuantity, UnitPrice}` of the variation whose number is the SKU | `SearchLocaleUsed.Currency` (USD for the US site) | `1+ $0.10, 10+ $0.027` |
| Mouser | `PriceBreaks[]` `{Quantity, Price, Currency}`; `Price` is display text such as `$0.21` or `0,21 €` | each break's `Currency` | `1+ $0.21, 10+ $0.152` |
| LCSC | `productPriceList[]` `{ladder, usdPrice}` | USD | `1+ $0.0076, 100+ $0.0034` |

The supplier's own currency is stored; nothing is converted. A currency InvenTree does not have enabled (Admin Center › Pricing › currency codes) is not stored, and the old breaks stay.

## The `supplier_prices` of `identify/`

`digikey.supplier_prices` is the matched SKU's prices, or null (an MPN-verified bag, or a supplier that gave none):

```json
{"currency": "USD", "breaks": [{"quantity": 1, "unit_price": "0.1"}, {"quantity": 10, "unit_price": "0.027"}]}
```

`unit_price` is a decimal string, as the supplier stated it. The card shows the first six breaks.

## `supplier_prices[]` of a receive or check

One row per supplier part the write touched (the bag's supplier part; on an MPN search receive, each ticked one):

```json
{"supplier_part_id": 41, "sku": "RMCF0805FT33R0CT-ND", "outcome": "replaced",
 "message": "RMCF0805FT33R0CT-ND: 2 price breaks in USD saved.", "prices": {"currency": "USD", "breaks": [...]}}
```

| `outcome` | Breaks after |
|---|---|
| `replaced` | Exactly the supplier's. |
| `unchanged` | As they were (they already matched). |
| `no_prices` | As they were: the supplier gave none for this SKU. |
| `currency_not_enabled` | As they were. |
| `refused` | As they were: InvenTree refused a break, and the replacement rolled back. |
| `not_permitted` | As they were: the user lacks `purchase_order.add` or `purchase_order.delete`. The receive itself still happens. |

**Replace, never merge.** A supplier that answered with prices gets exactly those breaks; one that answered without prices, with an error or not at all leaves the old ones. Nothing else of the supplier part changes (SKU, part, supplier, manufacturer part, packaging, pack quantity).

## Supplier part metadata

`metadata.bingoblin_pricing` on the supplier part:

| Key | Meaning |
|---|---|
| `last_attempt_at` | When BinGoblin last asked the supplier (refresh, receive or check). The refresh orders by it. |
| `last_refreshed_at` | When the supplier last answered with prices. |
| `last_outcome`, `last_message` | The last answer, as in the table above, or `failed` / `not_found`. |
| `source` | `refresh`, `receive` or `check`. |
| `currency` | The currency of the stored breaks. |
| `flag` | null, or `{reason, text, flagged_at}`: `obsolete` (the supplier says obsolete, discontinued or end of life) or `not_found` (it no longer lists the SKU). |
| `note_written` | The text BinGoblin put in the supplier part's **Note**. |

While flagged, the supplier part's Note reads `BinGoblin: <text>`, but only when the Note was empty or still holds BinGoblin's earlier text; a note someone typed is never touched. The Note empties again when the flag clears. A failed request leaves the flag as it was.

## The scheduled refresh

```mermaid
sequenceDiagram
    participant Q as InvenTree worker (every 30 min)
    participant B as BinGoblin
    participant S as DigiKey / Mouser / LCSC
    Q->>B: refresh_supplier_prices_on_schedule
    B->>B: take the run lock, read the request log
    loop suppliers take turns, oldest-asked part first
        B->>B: quota left? (per run, per minute, per day)
        B->>S: product of the exact SKU
        S-->>B: prices, lifecycle
        B->>B: replace breaks, record time and flag
    end
    B->>B: keep last_run, give back the lock, log the summary
```

| Setting | Default | |
|---|---|---|
| Refresh supplier prices (`PRICE_REFRESH_ENABLED`) | off | Nothing is asked while off. |
| Price refresh interval (`PRICE_REFRESH_INTERVAL_DAYS`) | Daily | `1`, `7` or `30` days: how old a part's last attempt may get. |
| Refresh DigiKey / Mouser / LCSC prices | on | Per supplier. |

It runs only while InvenTree's **Enable schedule integration** (`ENABLE_PLUGINS_SCHEDULE`) is on and a worker runs.

**Which parts.** Active supplier parts of the DigiKey, Mouser or LCSC supplier company (the plugin settings) whose SKU names one product: not empty, not `N/A`, and for LCSC a `C` number. A part is due when it was never asked, or its last attempt is older than the interval; never-asked parts go first, then the oldest. The product is looked up by the SKU only, never by MPN; an answer that does not list that exact SKU flags the part (`not_found`, or `obsolete` when the product is) and stores nothing.

**Quota.** Each run sends at most:

| Supplier | Per run | Per minute | Per day (BinGoblin's refresh) |
|---|---|---|---|
| DigiKey | 50 | 60 | 900, and stops once DigiKey reports 100 or fewer requests left that day (`X-RateLimit-Remaining`, which also counts bag lookups) |
| Mouser | 25 | 25 (Mouser allows 30) | 900 (Mouser allows 1,000) |
| LCSC | 25 | 25 | 900 |

A run also stops after 45 seconds. "Too many requests", refused credentials or a missing key stops that supplier for the run. The request log is kept in the plugin's metadata for a day. Parts left over wait for the next run (`skipped_for_quota`).

**One run at a time.** A run takes a lock in the plugin's metadata; a lock older than 5 minutes (a killed worker) is taken over.

## 1. `GET pricing/status/`

```json
{
  "enabled": true, "interval_days": 1, "scheduler_enabled": true,
  "next_run": "2026-12-02T10:30:00+00:00", "running_since": null,
  "last_run": {
    "trigger": "manual", "started_at": "...", "finished_at": "...",
    "counts": {"refreshed": 1, "unchanged": 0, "no_prices": 0, "failed": 0, "flagged": 2, "skipped_for_quota": 0},
    "per_supplier": {"DigiKey": {"refreshed": 1, "...": 0, "requests": 3, "stopped_because": null}},
    "message": "1 refreshed, 0 unchanged, 0 without prices, 0 failed, 2 flagged, 0 left for later runs"
  },
  "suppliers": [{"supplier": "DigiKey", "included": true, "problem": null, "due": 0}],
  "flagged": [{"supplier_part_id": 7, "sku": "296-15799-1-ND", "supplier": "DigiKey", "part_id": 3,
               "part_name": "TPS72325DBVT", "reason": "obsolete", "text": "DigiKey lists it as \"Obsolete\". ...",
               "flagged_at": "...", "web_url": "/web/purchasing/supplier-part/7/"}],
  "may_refresh_now": true
}
```

`problem` says why a supplier cannot be asked (no supplier company set, no credentials). `flagged` lists at most 200, newest first.

## 2. `POST pricing/refresh/`

Staff only. Runs one batch exactly as the scheduler would (same settings, quota and lock) and answers:

| `outcome` | |
|---|---|
| `refreshed` | `run` is the summary, `status` the new status. |
| `not_run` | `message` says why: the refresh is off, or a run is already going. |
| `permission_denied` | Not a staff user. |
