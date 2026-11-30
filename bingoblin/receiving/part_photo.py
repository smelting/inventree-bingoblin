"""Give a part the receive just created its supplier's product photo as the InvenTree part image (Part.image).

Runs after the receive's transaction committed and its lock was released (ReceiveView calls it), so the download never
holds the lock, and a receive that rolled back never downloaded or stored anything: there is no media file to orphan.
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


def part_photo_notice(supplier_name: str, reason: str) -> str:
    return f'{supplier_name}\'s product photo was not added to the new part: {reason}'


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
    part_id: int, manufacturer_part_number: str, source: ProductPhotoSource, downloader: ProductPhotoDownloader
) -> PartPhotoOutcome:
    try:
        clean_photo = clean_photo_from(downloader.downloaded_photo_bytes(source))
        _stored_on_part(
            part_id, photo_file_name_for(manufacturer_part_number, clean_photo.file_extension), clean_photo.image_bytes
        )
    except ProductPhotoRefused as refusal:
        logger.info('bingoblin: no photo for part %s: %s', part_id, refusal)
        return PartPhotoOutcome(attached=False, notice=part_photo_notice(source.supplier_name, str(refusal)))
    except Exception as error:
        logger.exception('bingoblin: storing the product photo of part %s failed', part_id)
        return PartPhotoOutcome(
            attached=False,
            notice=part_photo_notice(source.supplier_name, f'InvenTree could not store it ({type(error).__name__}).'),
        )
    return PartPhotoOutcome(attached=True)
