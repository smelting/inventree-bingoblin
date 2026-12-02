# Mouser Search API answers used by the tests

Every file here is **hand-written**, not recorded: no Mouser Search API key was available when they were made, and the
tests never call Mouser. Each file is `{"_fixture_provenance", "status_code", "body"}`; `body` follows Mouser's
published Search API v1 schema (`https://api.mouser.com/api/docs/v1`: `SearchResponseRoot`, `MouserPart`,
`ProductAttribute`, `ErrorEntity`). The manufacturer part numbers and Mouser's manufacturer names are real; Mouser part
numbers, descriptions, attribute values, prices (`PriceBreaks`) and URLs are illustrative. `scripts/mouser_api_smoke.py` checks the same
fields against the live API once a key is set.
