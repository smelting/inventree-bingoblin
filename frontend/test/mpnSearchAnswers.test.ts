import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import {
  answersWithNewAnswer,
  answersWithoutRejectedChoices,
  identifyRequestBody,
  supplierPartKeysWithTick,
} from '../src/identifyAnswers.ts';
import type { IdentifyAnswers } from '../src/identifyEndpoint.ts';
import { presentationOfOutcome } from '../src/identifyOutcomePresentation.ts';

const MPN_SEARCH_ANSWERS: IdentifyAnswers = {
  mpn_manufacturer_key: 'company:7',
  mpn_data_source_key: 'DigiKey|opaque',
  manufacturer_choice: { company_id: 7 },
  parameter_template_choices: [{ digikey_parameter_id: 3, parameter_template_id: 11 }],
  mpn_supplier_part_keys: ['DigiKey|BG7001-ND'],
  part_category_id: 4,
};

describe('manufacturer part number search answers', () => {
  it('picking another manufacturer drops the data source, every later answer and the ticked supplier parts', () => {
    assert.deepEqual(answersWithNewAnswer(MPN_SEARCH_ANSWERS, { mpn_manufacturer_key: 'name:Globex Devices' }), {
      mpn_manufacturer_key: 'name:Globex Devices',
      part_category_id: 4,
    });
  });

  it('picking another data source keeps the manufacturer but drops the ticked supplier parts', () => {
    assert.deepEqual(answersWithNewAnswer(MPN_SEARCH_ANSWERS, { mpn_data_source_key: 'Mouser|other' }), {
      mpn_manufacturer_key: 'company:7',
      mpn_data_source_key: 'Mouser|other',
      part_category_id: 4,
    });
  });

  it('keeps the ticked supplier parts through a later answer such as a parameter template pick', () => {
    const answers = answersWithNewAnswer(MPN_SEARCH_ANSWERS, {
      parameter_template_choices: [{ digikey_parameter_id: 3, parameter_template_id: null }],
    });
    assert.deepEqual(answers.mpn_supplier_part_keys, ['DigiKey|BG7001-ND']);
    assert.equal(answers.mpn_data_source_key, 'DigiKey|opaque');
  });

  it('a tick replaces the earlier ticks and keeps every other answer', () => {
    const answers = answersWithNewAnswer(MPN_SEARCH_ANSWERS, {
      mpn_supplier_part_keys: supplierPartKeysWithTick(MPN_SEARCH_ANSWERS.mpn_supplier_part_keys, 'Mouser|999-BG', true),
    });
    assert.deepEqual(answers, { ...MPN_SEARCH_ANSWERS, mpn_supplier_part_keys: ['DigiKey|BG7001-ND', 'Mouser|999-BG'] });
  });

  it('ticks and unticks one option at a time, nothing ticked to begin with', () => {
    assert.deepEqual(supplierPartKeysWithTick(undefined, 'DigiKey|A', true), ['DigiKey|A']);
    assert.deepEqual(supplierPartKeysWithTick(['DigiKey|A', 'Mouser|B'], 'DigiKey|A', false), ['Mouser|B']);
    assert.deepEqual(supplierPartKeysWithTick(['DigiKey|A'], 'DigiKey|A', true), ['DigiKey|A']);
  });

  it('drops only the rejected supplier part keys and a rejected manufacturer key', () => {
    const answers = { ...MPN_SEARCH_ANSWERS, mpn_supplier_part_keys: ['DigiKey|BG7001-ND', 'Mouser|GONE'] };
    const kept = answersWithoutRejectedChoices(answers, [
      { choice: 'mpn_supplier_part_keys', sent_value: 'Mouser|GONE', message: 'not offered' },
      { choice: 'mpn_data_source_key', sent_value: 'DigiKey|opaque', message: 'not this manufacturer' },
    ]);
    assert.deepEqual(kept.mpn_supplier_part_keys, ['DigiKey|BG7001-ND']);
    assert.equal(kept.mpn_data_source_key, undefined);
    assert.equal(kept.mpn_manufacturer_key, 'company:7');
  });

  it('sends the typed MPN with a trimmed typed manufacturer, and leaves a blank one out', () => {
    assert.deepEqual(
      identifyRequestBody({ manufacturer_part_number: 'BG7001IDE#PBF' }, { mpn_typed_manufacturer_name: '  Initech ' }),
      { manufacturer_part_number: 'BG7001IDE#PBF', mpn_typed_manufacturer_name: 'Initech' },
    );
    assert.deepEqual(
      identifyRequestBody({ manufacturer_part_number: 'BG7001IDE#PBF' }, { mpn_typed_manufacturer_name: '   ' }),
      { manufacturer_part_number: 'BG7001IDE#PBF' },
    );
  });

  it('presents both search questions as yellow questions, never as final', () => {
    for (const outcome of ['mpn_search_choose_manufacturer', 'mpn_search_no_match']) {
      const presentation = presentationOfOutcome(outcome);
      assert.equal(presentation.kind, 'question', outcome);
      assert.equal(presentation.color, 'yellow', outcome);
    }
  });
});
