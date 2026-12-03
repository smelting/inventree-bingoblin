import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { PRESENTATION_BY_OUTCOME } from '../src/identifyOutcomePresentation.ts';
import { TI_LABEL_EXPLANATION, isTiLabel, tiShipTraceCodeOf, variantPickerQuestion } from '../src/tiLabel.ts';
import { scannedLabel } from './identifyTestSupport.ts';

const TI_FIELDS = [
  { identifier: '1P', value: 'TL082IDR' },
  { identifier: '1T', value: '0000000AAA' },
  { identifier: '31T', value: '0000000XXX' },
];

describe('TI 2D labels', () => {
  it('reads the ship trace code from 1T of a TI label only', () => {
    const ti = scannedLabel({ barcode_format: 'ti_2d_label', supplier_sku: null, data_identifier_fields: TI_FIELDS });
    assert.equal(isTiLabel(ti), true);
    assert.equal(tiShipTraceCodeOf(ti), '0000000AAA');
    const digikey = scannedLabel({ barcode_format: 'iso15434', data_identifier_fields: TI_FIELDS });
    assert.equal(isTiLabel(digikey), false);
    assert.equal(tiShipTraceCodeOf(digikey), null);
  });

  it('says why a TI label is looked up at DigiKey by its TI part number', () => {
    assert.match(TI_LABEL_EXPLANATION, /names no supplier part/);
    assert.match(TI_LABEL_EXPLANATION, /DigiKey by the TI part number \(1P\) with manufacturer Texas Instruments/);
  });

  it('blocks a TI label DigiKey has no exact match for, without a retry', () => {
    const presentation = PRESENTATION_BY_OUTCOME.ti_no_digikey_match;
    assert.equal(presentation.kind, 'blocking');
    assert.equal(presentation.retryOffered, false);
    assert.match(presentation.title, /no exact match for this TI part number/);
  });
});

describe('variantPickerQuestion', () => {
  it('says a TI label names no DigiKey part number', () => {
    const ti = scannedLabel({ barcode_format: 'ti_2d_label', supplier_sku: null });
    assert.match(variantPickerQuestion('DigiKey', ti), /A TI label names no DigiKey part number/);
  });

  it('keeps the wording for a label whose number the supplier did not know', () => {
    assert.equal(
      variantPickerQuestion('DigiKey', scannedLabel()),
      "Which DigiKey part number is this bag? DigiKey did not know the label's number, so pick the variant.",
    );
  });
});
