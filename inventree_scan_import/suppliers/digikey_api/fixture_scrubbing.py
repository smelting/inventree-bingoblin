"""Make a recorded DigiKey response safe to commit: no account, customer, pricing-agreement or credential data."""

ACCOUNT_SPECIFIC_KEYS = frozenset({'AccountIdUsed', 'CustomerIdUsed', 'MyPricing'})
BULKY_KEYS_TRIMMED_FROM_FIXTURES = frozenset(
    {'FilterOptions', 'AppliedParametricFiltersDto', 'MediaLinks', 'ChildCategories'}
)
STANDARD_PRICING_BREAKS_KEPT = 2
REQUEST_TRACE_KEYS = frozenset({'correlationId', 'RequestId'})


def scrubbed_for_fixture(value: object, forbidden_substrings: tuple[str, ...] = ()) -> object:
    """Drops account-specific and bulky keys, keeps two price breaks, and blanks any string holding a forbidden
    substring (the client id, secret or token); request trace ids are replaced too."""
    if isinstance(value, dict):
        scrubbed = {}
        for key, item in value.items():
            if key in ACCOUNT_SPECIFIC_KEYS or key in BULKY_KEYS_TRIMMED_FROM_FIXTURES:
                continue
            if key in REQUEST_TRACE_KEYS:
                scrubbed[key] = '<scrubbed>'
                continue
            if key == 'StandardPricing' and isinstance(item, list):
                item = item[:STANDARD_PRICING_BREAKS_KEPT]
            scrubbed[key] = scrubbed_for_fixture(item, forbidden_substrings)
        return scrubbed
    if isinstance(value, list):
        return [scrubbed_for_fixture(each, forbidden_substrings) for each in value]
    if isinstance(value, str) and any(secret and secret in value for secret in forbidden_substrings):
        return '<scrubbed>'
    return value
