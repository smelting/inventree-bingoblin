import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  answersGivenBefore,
  answersWithNewAnswer,
  answersWithPartCategory,
  answersWithoutRejectedChoices,
  identifyRequestBody,
} from '../src/identifyAnswers.ts';
import type { IdentifyAnswers } from '../src/identifyEndpoint.ts';

const EVERY_ANSWER: IdentifyAnswers = {
  typed_manufacturer_part_number: 'BAT54',
  narrow_by_manufacturer_name: 'diotec',
  digikey_candidate_key: 'opaque-key',
  manufacturer_choice: { company_id: 14 },
  manufacturer_part_choice: 55,
};

describe('answersGivenBefore', () => {
  it('keeps only the answers to earlier questions', () => {
    assert.deepEqual(answersGivenBefore(EVERY_ANSWER, 'digikey_candidate_key'), {
      typed_manufacturer_part_number: 'BAT54',
      narrow_by_manufacturer_name: 'diotec',
    });
    assert.deepEqual(answersGivenBefore(EVERY_ANSWER, 'typed_manufacturer_part_number'), {});
  });
});

describe('answersWithNewAnswer', () => {
  it('adds an answer to the next question and keeps the earlier ones', () => {
    assert.deepEqual(answersWithNewAnswer({ typed_manufacturer_part_number: 'BAT54' }, { digikey_candidate_key: 'k' }), {
      typed_manufacturer_part_number: 'BAT54',
      digikey_candidate_key: 'k',
    });
  });

  it('replaces an earlier answer and drops every answer it led to', () => {
    assert.deepEqual(answersWithNewAnswer(EVERY_ANSWER, { typed_manufacturer_part_number: 'BAT54C' }), {
      typed_manufacturer_part_number: 'BAT54C',
    });
    assert.deepEqual(answersWithNewAnswer(EVERY_ANSWER, { manufacturer_choice: { new_manufacturer: true } }), {
      typed_manufacturer_part_number: 'BAT54',
      narrow_by_manufacturer_name: 'diotec',
      digikey_candidate_key: 'opaque-key',
      manufacturer_choice: { new_manufacturer: true },
    });
  });

  it('refuses zero or several answers at once', () => {
    assert.throws(() => answersWithNewAnswer({}, {}));
    assert.throws(() => answersWithNewAnswer({}, { digikey_candidate_key: 'k', manufacturer_part_choice: 1 }));
  });
});

describe('answersWithoutRejectedChoices', () => {
  it('drops exactly the rejected answers', () => {
    const kept = answersWithoutRejectedChoices(EVERY_ANSWER, [
      { choice: 'digikey_candidate_key', sent_value: 'opaque-key', message: 'stale' },
      { choice: 'manufacturer_part_choice', sent_value: '55', message: 'not offered' },
    ]);
    assert.deepEqual(kept, {
      typed_manufacturer_part_number: 'BAT54',
      narrow_by_manufacturer_name: 'diotec',
      manufacturer_choice: { company_id: 14 },
    });
  });
});

describe('identifyRequestBody', () => {
  it('sends the scan input with every answer', () => {
    assert.deepEqual(identifyRequestBody({ barcode: 'X' }, EVERY_ANSWER), { barcode: 'X', ...EVERY_ANSWER });
  });

  it('trims typed answers and leaves out blank ones, but sends the candidate key unchanged', () => {
    assert.deepEqual(
      identifyRequestBody(
        { supplier: 'DigiKey', supplier_sku: 'NOSUCHPART-ND' },
        { typed_manufacturer_part_number: '  BAT54 ', narrow_by_manufacturer_name: '   ', digikey_candidate_key: ' k ' },
      ),
      {
        supplier: 'DigiKey',
        supplier_sku: 'NOSUCHPART-ND',
        typed_manufacturer_part_number: 'BAT54',
        digikey_candidate_key: ' k ',
      },
    );
  });
});

describe('the part category picked on the card', () => {
  it('is kept by every new answer and sent with the request, and can be set or dropped', () => {
    const answers = answersWithPartCategory(EVERY_ANSWER, 7);
    assert.equal(answersGivenBefore(answers, 'typed_manufacturer_part_number').part_category_id, 7);
    assert.equal(answersWithNewAnswer(answers, { manufacturer_part_choice: 56 }).part_category_id, 7);
    assert.equal(answersWithoutRejectedChoices(answers, ['manufacturer_choice']).part_category_id, 7);
    assert.equal(identifyRequestBody({ barcode: 'X' }, answers).part_category_id, 7);
    assert.equal('part_category_id' in answersWithPartCategory(answers, null), false);
  });
});
