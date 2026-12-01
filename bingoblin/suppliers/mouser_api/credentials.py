"""The Mouser Search API key from a development .env file, read with the DigiKey credentials' minimal .env reader."""

from pathlib import Path

from ..digikey_api.credentials import parse_dotenv_text

MOUSER_SEARCH_API_KEY_VARIABLE = 'MOUSER_SEARCH_API_KEY'


def mouser_search_api_key_from_dotenv_file(dotenv_path: Path) -> str | None:
    """None when the file is missing or the variable is absent or empty. Callers never print or log the key."""
    if not dotenv_path.is_file():
        return None
    return parse_dotenv_text(dotenv_path.read_text(encoding='utf-8')).get(MOUSER_SEARCH_API_KEY_VARIABLE) or None
