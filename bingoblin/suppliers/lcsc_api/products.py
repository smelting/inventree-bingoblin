"""LCSC's product JSON mapped onto the plugin's product model (suppliers/digikey_api/products.py), values verbatim.

The answer of GET https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=<C-number> is
{"code": 200, "msg": null, "ok": true, "result": {...}}; result is null when LCSC has no such part. From result:

- productCode: the LCSC part number, the product's one variation, packaged as productArrange ("Tape & Reel (TR)").
- productModel: the manufacturer part number. brandId and brandNameEn: LCSC's manufacturer id and name.
- productDescEn, else productIntroEn (LCSC leaves productDescEn null on some parts): the description;
  productIntroEn is also kept as the detailed description.
- pdfUrl: the datasheet. productImages[0]: the photo (assets.lcsc.com, checked by suppliers/product_photos.py).
- parentCatalogList ({catalogId, catalogNameEn}, outermost first) then catalogId / catalogName: the category path,
  so the deepest category is LCSC's own catalogId.
- productCycle: the lifecycle text ("normal" for a part LCSC sells as usual), reported verbatim when it is anything else.
- paramVOList: the parameters, paramNameEn and paramValueEn. A parameter's id is the number in its paramCode
  ("param_11205_n" is 11205), the same across LCSC's products; a code without that form, or one that two parameters
  of the same product share, gives no id, so nothing is ever remembered for it.

A field the identity check depends on (productCode, productModel, brandId, brandNameEn) that is missing or of another
type, or any field of an unexpected type, makes the whole answer malformed: nothing is read from a partial answer.
"""

import re

from ...scanner.scanned_label import Supplier
from ..digikey_api.products import (
    DigiKeyCategory,
    DigiKeyManufacturer,
    DigiKeyProduct,
    DigiKeyProductParameter,
    DigiKeyProductVariation,
)
from .errors import LcscMalformedResponseError, LcscProductNotFoundError

LCSC_PRODUCT_PAGE_URL_TEMPLATE = 'https://www.lcsc.com/product-detail/{lcsc_part_number}.html'
LCSC_PARAMETER_CODE_PATTERN = re.compile(r'param_(?P<parameter_id>\d+)(?:_[a-z]+)?')
LCSC_SUCCESS_CODE = 200


def _malformed(reason: str) -> LcscMalformedResponseError:
    return LcscMalformedResponseError(f'LCSC product data is malformed: {reason}.')


def _required_text(container: dict, key: str) -> str:
    value = container.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _malformed(f'{key} is missing or not text')
    return value


def _optional_text(container: dict, key: str) -> str | None:
    value = container.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _malformed(f'{key} is {type(value).__name__}, not text')
    return value.strip() or None


def _required_whole_number(container: dict, key: str) -> int:
    value = container.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        raise _malformed(f'{key} is missing or not a whole number')
    return value


def _optional_list_of_objects(container: dict, key: str) -> list[dict]:
    value = container.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(each, dict) for each in value):
        raise _malformed(f'{key} is not a list of objects')
    return value


def lcsc_product_result_from_answer(answer: object) -> dict:
    """The result object of a well-formed answer; LcscProductNotFoundError for a null result."""
    if not isinstance(answer, dict) or answer.get('code') != LCSC_SUCCESS_CODE or answer.get('ok') is not True:
        raise _malformed('the answer is not {"code": 200, "ok": true, "result": ...}')
    if 'result' not in answer:
        raise _malformed('the answer has no result')
    result = answer['result']
    if result is None:
        raise LcscProductNotFoundError('LCSC has no part with this number.')
    if not isinstance(result, dict):
        raise _malformed(f'result is {type(result).__name__}, not an object')
    return result


def _category_path(result: dict) -> tuple[DigiKeyCategory, ...]:
    parents = tuple(
        DigiKeyCategory(_required_whole_number(each, 'catalogId'), _required_text(each, 'catalogNameEn'))
        for each in _optional_list_of_objects(result, 'parentCatalogList')
    )
    if result.get('catalogId') is None:
        return parents
    deepest = DigiKeyCategory(_required_whole_number(result, 'catalogId'), _required_text(result, 'catalogName'))
    return parents if parents and parents[-1].category_id == deepest.category_id else (*parents, deepest)


def lcsc_parameter_id_of(parameter_code: str | None) -> int | None:
    match = LCSC_PARAMETER_CODE_PATTERN.fullmatch(parameter_code or '')
    return int(match.group('parameter_id')) if match else None


def _parameters(result: dict) -> tuple[DigiKeyProductParameter, ...]:
    entries = _optional_list_of_objects(result, 'paramVOList')
    named = [
        (_optional_text(each, 'paramNameEn'), _optional_text(each, 'paramValueEn'), _optional_text(each, 'paramCode'))
        for each in entries
    ]
    ids = [lcsc_parameter_id_of(code) for _, _, code in named]
    shared_ids = {each for each in ids if each is not None and ids.count(each) > 1}
    return tuple(
        DigiKeyProductParameter(name, value, None if parameter_id in shared_ids else parameter_id)
        for (name, value, _), parameter_id in zip(named, ids)
        if name and value
    )


def _first_photo_url(result: dict) -> str | None:
    images = result.get('productImages')
    if images is None:
        return None
    if not isinstance(images, list) or not all(isinstance(each, str) for each in images):
        raise _malformed('productImages is not a list of links')
    return next((each.strip() for each in images if each.strip()), None)


def lcsc_product_from_result(result: dict) -> DigiKeyProduct:
    lcsc_part_number = _required_text(result, 'productCode').strip()
    description = _optional_text(result, 'productDescEn')
    introduction = _optional_text(result, 'productIntroEn')
    product_cycle = _optional_text(result, 'productCycle')
    return DigiKeyProduct(
        manufacturer=DigiKeyManufacturer(
            _required_whole_number(result, 'brandId'), _required_text(result, 'brandNameEn').strip()
        ),
        manufacturer_product_number=_required_text(result, 'productModel'),
        product_description=description or introduction,
        detailed_description=introduction,
        datasheet_url=_optional_text(result, 'pdfUrl'),
        product_url=LCSC_PRODUCT_PAGE_URL_TEMPLATE.format(lcsc_part_number=lcsc_part_number),
        product_status_id=None,
        product_status_text=product_cycle,
        is_discontinued=False,
        is_end_of_life=False,
        date_last_buy_chance=None,
        variations=(DigiKeyProductVariation(lcsc_part_number, None, _optional_text(result, 'productArrange')),),
        other_names=(),
        parameters=_parameters(result),
        category_path=_category_path(result),
        photo_url=_first_photo_url(result),
        supplier=Supplier.LCSC,
    )


def lcsc_product_from_answer(answer: object) -> DigiKeyProduct:
    return lcsc_product_from_result(lcsc_product_result_from_answer(answer))
