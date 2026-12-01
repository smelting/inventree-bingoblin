import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { rememberedManufacturerEndpoint } from '../src/identifyEndpoint.ts';
import { presentationOfOutcome, presentationOfOutcomeInMode, scanAttemptSummary } from '../src/identifyOutcomePresentation.ts';
import {
  leftOutEmptyParametersLine,
  notFilledSummary,
  receivedParametersLine,
} from '../src/partParameterPresentation.ts';
import { rememberedCategoryEndpoint, rememberedParameterMappingEndpoint } from '../src/receiveEndpoint.ts';
import { attemptsWithDecodeSucceeded, attemptsWithLookupAnswered, attemptsWithLookupStarted, newScanAttempt } from '../src/scanQueue.ts';
import { inSupplierWording, supplierNameOfLabel, supplierQueryOf } from '../src/supplierWording.ts';
import { identifyResponse, receiveResponse, scannedLabel } from './identifyTestSupport.ts';

const LCSC_LABEL = scannedLabel({
  supplier: 'LCSC',
  barcode_format: 'lcsc_qr',
  supplier_sku: 'C17168',
  manufacturer_part_number: '0402WGF0000TCE',
});

describe('supplierNameOfLabel', () => {
  it('names the looked-up suppliers by their label', () => {
    assert.equal(supplierNameOfLabel(LCSC_LABEL), 'LCSC');
    assert.equal(supplierNameOfLabel(scannedLabel()), 'DigiKey');
  });

  it('falls back to DigiKey wording for a supplier never looked up, or no label', () => {
    assert.equal(supplierNameOfLabel(scannedLabel({ supplier: 'Mouser' })), 'DigiKey');
    assert.equal(supplierNameOfLabel(undefined), 'DigiKey');
  });
});

describe('inSupplierWording', () => {
  it('leaves DigiKey text unchanged for DigiKey', () => {
    assert.equal(inSupplierWording('Blocked: the label and DigiKey disagree', 'DigiKey'), 'Blocked: the label and DigiKey disagree');
  });

  it('names LCSC wherever the DigiKey text named DigiKey', () => {
    assert.equal(inSupplierWording('Blocked: label vs DigiKey', 'LCSC'), 'Blocked: label vs LCSC');
  });
});

describe('an LCSC card', () => {
  it('says the label and LCSC disagree on an identity conflict', () => {
    const presentation = presentationOfOutcomeInMode('identity_conflict', 'receive', 'LCSC');
    assert.equal(presentation.title, 'Blocked: the label and LCSC disagree');
    assert.equal(presentation.badge, 'Blocked: label vs LCSC');
    assert.equal(presentation.kind, 'blocking');
  });

  it('keeps the DigiKey wording when no supplier is named', () => {
    assert.equal(presentationOfOutcomeInMode('identity_conflict', 'receive').title, 'Blocked: the label and DigiKey disagree');
  });

  it('blocks every LCSC lookup failure and never makes one final', () => {
    for (const outcome of [
      'lcsc_lookups_off',
      'lcsc_rate_limited',
      'lcsc_unreachable',
      'lcsc_server_error',
      'lcsc_malformed_response',
      'lcsc_not_found',
    ]) {
      assert.equal(presentationOfOutcome(outcome).kind, 'blocking', outcome);
    }
  });

  it('shows the LCSC badge on the summary line of a conflicting LCSC scan', () => {
    let attempts = [newScanAttempt(1, LCSC_LABEL.raw_barcode, { barcode: LCSC_LABEL.raw_barcode })];
    attempts = attemptsWithDecodeSucceeded(attempts, 1, LCSC_LABEL);
    attempts = attemptsWithLookupStarted(attempts, 1, 1);
    attempts = attemptsWithLookupAnswered(attempts, 1, 1, identifyResponse('identity_conflict', { label: LCSC_LABEL }));
    assert.equal(scanAttemptSummary(attempts[0]).badge, 'Blocked: label vs LCSC');
  });

  it('words the parameter lines for LCSC', () => {
    assert.equal(notFilledSummary(2, 'LCSC'), '2 LCSC parameters not filled');
    const received = receiveResponse('received', {
      parameters_filled: [
        { digikey_parameter_id: 1, digikey_name: 'Resistance', template: { parameter_template_id: 3, name: 'Resistance' }, value: '0' },
      ],
      parameters_skipped: [],
      parameters_left_out_empty: [{ parameter_template_id: 4, name: 'Tolerance' }],
    });
    assert.equal(receivedParametersLine(received, 'LCSC'), '1 part parameter filled from LCSC.');
    assert.equal(leftOutEmptyParametersLine(received, 'LCSC'), 'Left out empty category parameter LCSC has no value for: Tolerance.');
  });
});

describe('remembered-choice endpoints', () => {
  it('send no supplier for DigiKey, as before LCSC', () => {
    assert.equal(supplierQueryOf('DigiKey'), '');
    assert.equal(rememberedManufacturerEndpoint(42), '/plugin/bingoblin/remembered-manufacturers/42/');
    assert.equal(rememberedCategoryEndpoint(7, 'DigiKey'), '/plugin/bingoblin/remembered-categories/7/');
  });

  it('name LCSC, whose ids are its own', () => {
    assert.equal(rememberedManufacturerEndpoint(99, 'LCSC'), '/plugin/bingoblin/remembered-manufacturers/99/?supplier=LCSC');
    assert.equal(rememberedCategoryEndpoint(439, 'LCSC'), '/plugin/bingoblin/remembered-categories/439/?supplier=LCSC');
    assert.equal(
      rememberedParameterMappingEndpoint(2, 'LCSC'),
      '/plugin/bingoblin/remembered-parameter-mappings/2/?supplier=LCSC',
    );
  });
});
