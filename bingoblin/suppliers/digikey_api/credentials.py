"""DigiKey app credentials and a minimal .env reader for development (no python-dotenv dependency)."""

from dataclasses import dataclass, field
from pathlib import Path

CLIENT_ID_VARIABLE = 'DIGIKEY_CLIENT_ID'
CLIENT_SECRET_VARIABLE = 'DIGIKEY_CLIENT_SECRET'


@dataclass(frozen=True)
class DigiKeyCredentials:
    """repr shows neither value, so a credentials object in a traceback or log leaks nothing."""

    client_id: str = field(repr=False)
    client_secret: str = field(repr=False)


def parse_dotenv_text(text: str) -> dict[str, str]:
    """KEY=VALUE lines; blank lines, '#' comments and an 'export ' prefix are ignored; one pair of quotes is removed."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped_line = line.strip()
        if not stripped_line or stripped_line.startswith('#') or '=' not in stripped_line:
            continue
        name, _, value = stripped_line.removeprefix('export ').partition('=')
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        values[name.strip()] = value
    return values


def digikey_credentials_from_dotenv_file(dotenv_path: Path) -> DigiKeyCredentials | None:
    """None when the file is missing or either variable is absent or empty."""
    if not dotenv_path.is_file():
        return None
    values = parse_dotenv_text(dotenv_path.read_text(encoding='utf-8'))
    client_id = values.get(CLIENT_ID_VARIABLE, '')
    client_secret = values.get(CLIENT_SECRET_VARIABLE, '')
    if not client_id or not client_secret:
        return None
    return DigiKeyCredentials(client_id=client_id, client_secret=client_secret)
