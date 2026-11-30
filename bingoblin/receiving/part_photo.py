"""Give a part its supplier's product photo as the InvenTree part image (Part.image): a part the receive just created,
or a part whose part check (checking/part_check.py) ticked adding or replacing its photo.

Runs after the receive's or check's transaction committed and its lock was released (ReceiveView and PartCheckView
call it), so the download never holds the lock, and a write that rolled back never downloaded or stored anything:
there is no media file to orphan. A replaced image's old file is left in place, since InvenTree lets several parts
share one image file.
The file is stored and the part saved in one small transaction of its own; if that save fails, the stored file (and
its thumbnail and preview variations) is deleted again. Never raises: every failure becomes a short notice for the
receive's notices, and the part simply stays without an image.
"""

import logging
from dataclasses import dataclass

from django.core.files.base import ContentFile
from django.db import transaction

from part.models import Part

from ..suppliers.product_photos import (
    ProductPhotoDownloader,
    ProductPhotoRefused,
    ProductPhotoSource,
    clean_photo_from,
    photo_file_name_for,
)

logger = logging.getLogger('bingoblin')


@dataclass(frozen=True)
class PartPhotoOutcome:
    """attached is true when the part now has the supplier's photo; notice says why not, else None."""

    attached: bool
    notice: str | None = None


def part_photo_notice(supplier_name: str, reason: str, which_part: str = 'the new part') -> str:
    return f'{supplier_name}\'s product photo was not added to {which_part}: {reason}'


def _stored_on_part(part_id: int, file_name: str, image_bytes: bytes) -> None:
    part = Part.objects.get(pk=part_id)
    try:
        with transaction.atomic():
            part.image.save(file_name, ContentFile(image_bytes), save=False)
            part.save()
    except Exception:
        if part.image:
            part.image.delete(save=False)
        raise


def attach_product_photo_to_part(
    part_id: int,
    manufacturer_part_number: str,
    source: ProductPhotoSource,
    downloader: ProductPhotoDownloader,
    which_part: str = 'the new part',
) -> PartPhotoOutcome:
    """which_part names the part in a notice ("the new part", "the part")."""
    try:
        clean_photo = clean_photo_from(downloader.downloaded_photo_bytes(source))
        _stored_on_part(
            part_id, photo_file_name_for(manufacturer_part_number, clean_photo.file_extension), clean_photo.image_bytes
        )
    except ProductPhotoRefused as refusal:
        logger.info('bingoblin: no photo for part %s: %s', part_id, refusal)
        return PartPhotoOutcome(attached=False, notice=part_photo_notice(source.supplier_name, str(refusal), which_part))
    except Exception as error:
        logger.exception('bingoblin: storing the product photo of part %s failed', part_id)
        return PartPhotoOutcome(
            attached=False,
            notice=part_photo_notice(
                source.supplier_name, f'InvenTree could not store it ({type(error).__name__}).', which_part
            ),
        )
    return PartPhotoOutcome(attached=True)
