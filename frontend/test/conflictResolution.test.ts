import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  chosenValueOfRow,
  conflictResolutionsToSend,
  pickWithChoice,
  typedManufacturerPartNumberProblem,
  valueToConfirmOnTheBag,
} from '../src/conflictResolutionForm.ts';
import {
  answersWithNewAnswer,
  answersWithoutRejectedChoices,
  identifyRequestBody,
} from '../src/identifyAnswers.ts';
import type { IdentityConflict } from '../src/identifyEndpoint.ts';
import { attemptWithQuantityCarriedOver, receiveOfAttempt } from '../src/receiveQueue.ts';
import { newScanAttempt } from '../src/scanQueue.ts';

const SKU_CONFLICT: IdentityConflict = {
  kind: 'sku_not_among_product_variations',
  label_value: '296-15799-1-ND',
  digikey_values: ['296-15799-2-ND'],
  message: "The label's DigiKey part number is not among the product's variations.",
  field: 'digikey_part_number',
  is_serious: false,
  needs_bag_check_confirmation: false,
  allows_typed_value: false,
  packaging_variant: {
    explanation: 'Same part in a different packaging (Cut Tape vs Tape & Reel). DigiKey no longer lists the label\'s packaging.',
    label_packaging: 'CT',
    digikey_part_number: '296-15799-2-ND',
    digikey_packaging: 'TR',
    usual_choice: 'label',
  },
  resolution: null,
};

const MPN_CONFLICT: IdentityConflict = {
  kind: 'manufacturer_part_number_differs',
  label_value: 'TPS72325DBVR',
  digikey_values: ['TPS72325DBVT'],
  message: 'The MPN differs. These may be different components: check the bag.',
  field: 'manufacturer_part_number',
  is_serious: true,
  needs_bag_check_confirmation: true,
  allows_typed_value: true,
  packaging_variant: null,
  resolution: null,
};

describe('a conflict row', () => {
  it('has no value until something is picked', () => {
    assert.equal(chosenValueOfRow(SKU_CONFLICT, undefined), null);
    assert.equal(conflictResolutionsToSend([SKU_CONFLICT], {}), null);
  });

  it("resolves to the label's or one of DigiKey's values", () => {
    assert.equal(chosenValueOfRow(SKU_CONFLICT, pickWithChoice(undefined, 'label', '296-15799-1-ND')), '296-15799-1-ND');
    assert.equal(chosenValueOfRow(SKU_CONFLICT, pickWithChoice(undefined, 'digikey', '296-15799-2-ND')), '296-15799-2-ND');
  });

  it('refuses a value that is not on its side', () => {
    assert.equal(chosenValueOfRow(SKU_CONFLICT, pickWithChoice(undefined, 'label', '296-15799-2-ND')), null);
    assert.equal(chosenValueOfRow(SKU_CONFLICT, pickWithChoice(undefined, 'digikey', '296-15799-6-ND')), null);
  });

  it('takes a typed value only where the server allows one', () => {
    assert.equal(chosenValueOfRow(SKU_CONFLICT, pickWithChoice(undefined, 'typed', '296-15799-1-ND')), null);
    assert.equal(
      chosenValueOfRow(MPN_CONFLICT, { choice: 'typed', value: ' TPS72325DBVR ', bagChecked: true }),
      'TPS72325DBVR',
    );
  });

  it('needs the bag check for a serious row', () => {
    const unconfirmed = pickWithChoice(undefined, 'label', 'TPS72325DBVR');
    assert.equal(chosenValueOfRow(MPN_CONFLICT, unconfirmed), null);
    assert.equal(valueToConfirmOnTheBag(MPN_CONFLICT, unconfirmed), 'TPS72325DBVR');
    assert.equal(chosenValueOfRow(MPN_CONFLICT, { ...unconfirmed, bagChecked: true }), 'TPS72325DBVR');
  });

  it('clears the bag check when the chosen value changes', () => {
    const confirmed = { choice: 'label' as const, value: 'TPS72325DBVR', bagChecked: true };
    assert.equal(pickWithChoice(confirmed, 'label', 'TPS72325DBVR').bagChecked, true);
    assert.equal(pickWithChoice(confirmed, 'digikey', 'TPS72325DBVT').bagChecked, false);
    assert.equal(pickWithChoice({ ...confirmed, choice: 'typed' }, 'typed', 'TPS72325DBV').bagChecked, false);
  });
});

describe('the typed MPN rule', () => {
  it('accepts what the server accepts', () => {
    assert.equal(typedManufacturerPartNumberProblem('TPS72325DBVT'), null);
    assert.equal(typedManufacturerPartNumberProblem('RC0603FR-07 10K(L)'), null);
  });

  it('refuses blank, foreign characters and unbalanced parentheses', () => {
    assert.notEqual(typedManufacturerPartNumberProblem('   '), null);
    assert.notEqual(typedManufacturerPartNumberProblem('TPS7232$'), null);
    assert.notEqual(typedManufacturerPartNumberProblem('TPS(72325'), null);
    assert.notEqual(typedManufacturerPartNumberProblem('TPS)72325('), null);
  });
});

describe('the answer to send', () => {
  it('waits until every row is complete', () => {
    const picks = { [SKU_CONFLICT.kind]: pickWithChoice(undefined, 'label', '296-15799-1-ND') };
    assert.equal(conflictResolutionsToSend([SKU_CONFLICT, MPN_CONFLICT], picks), null);
  });

  it('has one resolution per conflict, in the conflicts\' order', () => {
    const picks = {
      [MPN_CONFLICT.kind]: { choice: 'digikey' as const, value: 'TPS72325DBVT', bagChecked: true },
      [SKU_CONFLICT.kind]: pickWithChoice(undefined, 'label', '296-15799-1-ND'),
    };
    assert.deepEqual(conflictResolutionsToSend([SKU_CONFLICT, MPN_CONFLICT], picks), [
      { conflict_kind: 'sku_not_among_product_variations', choice: 'label', value: '296-15799-1-ND', bag_checked: false },
      { conflict_kind: 'manufacturer_part_number_differs', choice: 'digikey', value: 'TPS72325DBVT', bag_checked: true },
    ]);
  });

  it('is re-sent with every later answer and dropped when the server rejects it', () => {
    const resolutions = [
      { conflict_kind: 'sku_not_among_product_variations', choice: 'label' as const, value: '296-15799-1-ND', bag_checked: false },
    ];
    const answers = answersWithNewAnswer(
      answersWithNewAnswer({ digikey_candidate_key: 'opaque' }, { identity_conflict_resolutions: resolutions }),
      { manufacturer_choice: { company_id: 3 } },
    );
    assert.deepEqual(identifyRequestBody({ barcode: 'x' }, answers), {
      barcode: 'x',
      digikey_candidate_key: 'opaque',
      identity_conflict_resolutions: resolutions,
      manufacturer_choice: { company_id: 3 },
    });
    assert.deepEqual(
      answersWithNewAnswer(answers, { identity_conflict_resolutions: resolutions }),
      { digikey_candidate_key: 'opaque', identity_conflict_resolutions: resolutions },
    );
    assert.deepEqual(
      answersWithoutRejectedChoices(answers, [
        { choice: 'identity_conflict_resolutions', sent_value: 'x', message: 'no' },
      ]),
      { digikey_candidate_key: 'opaque', manufacturer_choice: { company_id: 3 } },
    );
  });
});

describe('entering a blocked scan manually', () => {
  const manualAttempt = () => newScanAttempt(7, '296-15799-1-ND', { supplier: 'DigiKey', supplier_sku: '296-15799-1-ND' });

  it("starts the receive form with the blocked label's quantity", () => {
    assert.equal(receiveOfAttempt(attemptWithQuantityCarriedOver(manualAttempt(), 1)).form.quantityText, '1');
  });

  it('leaves the form untouched without a usable quantity', () => {
    for (const quantity of [null, 0, -3, 2.5]) {
      assert.equal(receiveOfAttempt(attemptWithQuantityCarriedOver(manualAttempt(), quantity)).form.quantityText, null);
    }
  });
});
