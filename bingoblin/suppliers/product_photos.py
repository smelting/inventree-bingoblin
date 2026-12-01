"""Download a supplier's product photo safely and turn it into clean image bytes for an InvenTree part image.

Supplier-neutral: a supplier's product only says where its photo is (ProductPhotoSource.photo_url), and
PRODUCT_PHOTO_HOSTS_BY_SUPPLIER says which hosts that supplier serves photos from. Each supplier plugs in by adding
its hosts there and passing its product's photo URL; nothing else changes.

Every rule refuses with ProductPhotoRefused, whose message is a short plain sentence for the receive's notices:
- https only; a protocol-relative URL ("//host/x.jpg") gets https. The host must be on the supplier's allowlist.
- Redirects are followed only to the same host over https, at most MAXIMUM_PHOTO_REDIRECTS times.
- The whole download, connect included, must finish within PHOTO_DOWNLOAD_TOTAL_SECONDS, and the body may not exceed
  MAXIMUM_PHOTO_BYTES (checked against Content-Length and again while streaming, so a lying server is cut off).
- Any answer but 200 is refused.
- Pillow must recognise a JPEG, PNG, WebP or GIF (its first frame) of at most MAXIMUM_PHOTO_PIXELS. The picture is
  decoded and encoded again (JPEG stays JPEG, the rest become PNG), shrunk to MAXIMUM_PHOTO_SIDE_PIXELS when larger,
  so no metadata and nothing appended to the file (a polyglot payload) survives.

ProductPhotoDownloader.session_factory is the network seam: tests pass a fake session, and the browser tests' fake
DigiKey patches requests.Session.request, which the default factory's sessions use.
"""

import io
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from ..scanner.scanned_label import Supplier

PRODUCT_PHOTO_HOSTS_BY_SUPPLIER: dict[Supplier, frozenset[str]] = {
    Supplier.DIGIKEY: frozenset({'mm.digikey.com'}),
    Supplier.LCSC: frozenset({'assets.lcsc.com'}),
    Supplier.MOUSER: frozenset({'www.mouser.com'}),
}
PHOTO_DOWNLOAD_TOTAL_SECONDS = 10.0
PHOTO_CONNECT_TIMEOUT_SECONDS = 5.0
MAXIMUM_PHOTO_BYTES = 5 * 1024 * 1024
MAXIMUM_PHOTO_REDIRECTS = 3
MAXIMUM_PHOTO_PIXELS = 40_000_000
MAXIMUM_PHOTO_SIDE_PIXELS = 2048
PHOTO_DOWNLOAD_CHUNK_BYTES = 64 * 1024
ACCEPTED_PILLOW_FORMATS = frozenset({'JPEG', 'PNG', 'WEBP', 'GIF'})
REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
PHOTO_FILE_NAME_STEM_MAXIMUM_LENGTH = 80
PHOTO_REQUEST_HEADERS = {'Accept': 'image/jpeg, image/png, image/webp, image/gif'}


class ProductPhotoRefused(Exception):
    """The photo cannot be used; str(error) is a short plain sentence naming why."""


@dataclass(frozen=True)
class ProductPhotoSource:
    """Where one supplier product's photo is (None when the supplier has none) and the hosts it may come from."""

    supplier_name: str
    photo_url: str | None
    allowed_hosts: frozenset[str]


def product_photo_source_for(supplier: Supplier, photo_url: str | None) -> ProductPhotoSource:
    """A supplier without an allowlist gets an empty one, so its photos are refused until hosts are added."""
    return ProductPhotoSource(
        supplier_name=supplier.value,
        photo_url=(photo_url or '').strip() or None,
        allowed_hosts=PRODUCT_PHOTO_HOSTS_BY_SUPPLIER.get(supplier, frozenset()),
    )


def checked_photo_url(photo_url: str | None, allowed_hosts: frozenset[str]) -> str:
    """The https URL to download, or ProductPhotoRefused for no URL, another scheme or a host not on the allowlist."""
    url = (photo_url or '').strip()
    if not url:
        raise ProductPhotoRefused('The supplier has no product photo for this part.')
    if url.startswith('//'):
        url = 'https:' + url
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').lower()
    except ValueError:
        raise ProductPhotoRefused('The supplier\'s photo link is not a valid link.') from None
    if parts.scheme.lower() != 'https':
        raise ProductPhotoRefused('The supplier\'s photo link is not https, so it was not downloaded.')
    if parts.username or parts.password or host not in allowed_hosts:
        raise ProductPhotoRefused(f'The photo host "{host or "?"}" is not one this plugin downloads from.')
    return url


def photo_url_is_downloadable(source: ProductPhotoSource) -> bool:
    try:
        checked_photo_url(source.photo_url, source.allowed_hosts)
    except ProductPhotoRefused:
        return False
    return True


@dataclass(frozen=True)
class CleanPhoto:
    """Re-encoded image bytes and the file extension that matches them ("jpg" or "png")."""

    image_bytes: bytes
    file_extension: str


def requests_session():
    import requests

    return requests.Session()


class ProductPhotoDownloader:
    """session_factory returns an object with requests.Session's request(); clock is time.monotonic in production."""

    def __init__(
        self,
        session_factory: Callable[[], object] = requests_session,
        clock: Callable[[], float] = time.monotonic,
        total_seconds: float = PHOTO_DOWNLOAD_TOTAL_SECONDS,
        maximum_bytes: int = MAXIMUM_PHOTO_BYTES,
    ):
        self.session_factory = session_factory
        self.clock = clock
        self.total_seconds = total_seconds
        self.maximum_bytes = maximum_bytes

    def downloaded_photo_bytes(self, source: ProductPhotoSource) -> bytes:
        """The raw body of the photo, or ProductPhotoRefused; nothing is read past maximum_bytes or the deadline."""
        import requests

        url = checked_photo_url(source.photo_url, source.allowed_hosts)
        deadline = self.clock() + self.total_seconds
        session = self.session_factory()
        try:
            for _ in range(MAXIMUM_PHOTO_REDIRECTS + 1):
                remaining_seconds = self._remaining_seconds(deadline)
                try:
                    response = session.request(
                        'GET',
                        url,
                        headers=PHOTO_REQUEST_HEADERS,
                        timeout=(min(PHOTO_CONNECT_TIMEOUT_SECONDS, remaining_seconds), remaining_seconds),
                        allow_redirects=False,
                        stream=True,
                    )
                except requests.Timeout:
                    raise ProductPhotoRefused('The photo download timed out.') from None
                except requests.RequestException as error:
                    raise ProductPhotoRefused(f'The photo could not be downloaded ({type(error).__name__}).') from None
                try:
                    if response.status_code in REDIRECT_STATUS_CODES:
                        url = self._same_host_redirect_target(url, response.headers.get('location'))
                        continue
                    if response.status_code != 200:
                        raise ProductPhotoRefused(f'The photo server answered HTTP {response.status_code}.')
                    return self._body_within_limits(response, deadline)
                finally:
                    response.close()
            raise ProductPhotoRefused('The photo link redirected too many times.')
        finally:
            close = getattr(session, 'close', None)
            if close is not None:
                close()

    def _remaining_seconds(self, deadline: float) -> float:
        remaining_seconds = deadline - self.clock()
        if remaining_seconds <= 0:
            raise ProductPhotoRefused('The photo download timed out.')
        return remaining_seconds

    @staticmethod
    def _same_host_redirect_target(current_url: str, location: str | None) -> str:
        if not location:
            raise ProductPhotoRefused('The photo server redirected without saying where.')
        target = urljoin(current_url, location.strip())
        current_host = (urlsplit(current_url).hostname or '').lower()
        try:
            checked_photo_url(target, frozenset({current_host}))
        except ProductPhotoRefused:
            raise ProductPhotoRefused('The photo link redirected to another host, so it was not followed.') from None
        return target

    def _body_within_limits(self, response, deadline: float) -> bytes:
        import requests

        too_large = ProductPhotoRefused(f'The photo is larger than {self.maximum_bytes // (1024 * 1024)} MB.')
        declared_length = (response.headers.get('content-length') or '').strip()
        if declared_length.isdigit() and int(declared_length) > self.maximum_bytes:
            raise too_large
        body = bytearray()
        try:
            for chunk in response.iter_content(chunk_size=PHOTO_DOWNLOAD_CHUNK_BYTES):
                body.extend(chunk)
                if len(body) > self.maximum_bytes:
                    raise too_large
                self._remaining_seconds(deadline)
        except requests.Timeout:
            raise ProductPhotoRefused('The photo download timed out.') from None
        except requests.RequestException as error:
            raise ProductPhotoRefused(f'The photo download broke off ({type(error).__name__}).') from None
        return bytes(body)


def clean_photo_from(raw_bytes: bytes) -> CleanPhoto:
    """Raises ProductPhotoRefused unless raw_bytes is a JPEG, PNG, WebP or GIF picture Pillow can fully decode."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    not_an_image = ProductPhotoRefused('The supplier\'s photo is not a JPEG, PNG, WebP or GIF image.')
    try:
        with Image.open(io.BytesIO(raw_bytes), formats=sorted(ACCEPTED_PILLOW_FORMATS)) as opened:
            source_format = opened.format
            if opened.width * opened.height > MAXIMUM_PHOTO_PIXELS:
                raise ProductPhotoRefused('The supplier\'s photo has too many pixels.')
            opened.seek(0)
            opened.load()
            picture = ImageOps.exif_transpose(opened)
    except ProductPhotoRefused:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError, EOFError):
        raise not_an_image from None
    if source_format not in ACCEPTED_PILLOW_FORMATS:
        raise not_an_image
    picture.thumbnail((MAXIMUM_PHOTO_SIDE_PIXELS, MAXIMUM_PHOTO_SIDE_PIXELS))
    encoded = io.BytesIO()
    if source_format == 'JPEG':
        picture.convert('RGB').save(encoded, format='JPEG', quality=90, optimize=True)
        return CleanPhoto(encoded.getvalue(), 'jpg')
    has_transparency = picture.mode in ('RGBA', 'LA', 'PA') or 'transparency' in picture.info
    picture.convert('RGBA' if has_transparency else 'RGB').save(encoded, format='PNG', optimize=True)
    return CleanPhoto(encoded.getvalue(), 'png')


def photo_file_name_for(manufacturer_part_number: str, file_extension: str) -> str:
    """Only letters, digits, dot, dash and underscore from the MPN; never empty, never starting with a dot."""
    stem = re.sub(r'[^A-Za-z0-9._-]+', '_', manufacturer_part_number or '').strip('._-')
    stem = stem[:PHOTO_FILE_NAME_STEM_MAXIMUM_LENGTH].strip('._-') or 'part'
    return f'{stem}.{file_extension}'


product_photo_downloader = ProductPhotoDownloader()
