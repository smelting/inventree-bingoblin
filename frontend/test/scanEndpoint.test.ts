import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { errorMessageFromFailedRequest, manualEntryHintFromFailedRequest } from '../src/scanEndpoint.ts';
import { attemptsWithDecodeFailed, newScanAttempt } from '../src/scanQueue.ts';

function failedRequestAnswering(responseData: unknown) {
  return { message: 'Request failed with status code 400', response: { status: 400, data: responseData } };
}

const REEL_CODE_REFUSAL = {
  error: 'This barcode is not a supplier label; type the part number (e.g. LCSC C-number) instead.',
  raw: 'X10000001',
  not_a_supplier_label: true,
  suggested_manual_supplier: 'LCSC',
};

describe('a scan refused as not a supplier label', () => {
  it('suggests manual entry with the supplier the server named', () => {
    assert.deepEqual(manualEntryHintFromFailedRequest(failedRequestAnswering(REEL_CODE_REFUSAL)), {
      suggestedSupplier: 'LCSC',
    });
  });

  it('suggests manual entry with no supplier when the server named none', () => {
    const refusal = { ...REEL_CODE_REFUSAL, raw: '595-TCAN332DR', suggested_manual_supplier: null };
    assert.deepEqual(manualEntryHintFromFailedRequest(failedRequestAnswering(refusal)), { suggestedSupplier: null });
  });

  it('suggests nothing for any other refusal or a failure with no answer', () => {
    assert.equal(manualEntryHintFromFailedRequest(failedRequestAnswering({ error: 'garbled', raw: 'pc:C1' })), null);
    assert.equal(manualEntryHintFromFailedRequest(new Error('Network Error')), null);
  });

  it('keeps the server message and the hint on the failed scan', () => {
    const failedRequest = failedRequestAnswering(REEL_CODE_REFUSAL);
    const attempts = attemptsWithDecodeFailed(
      [newScanAttempt(1, 'X10000001', { barcode: 'X10000001' })],
      1,
      errorMessageFromFailedRequest(failedRequest),
      manualEntryHintFromFailedRequest(failedRequest),
    );
    assert.equal(attempts[0].state, 'failed');
    assert.equal(attempts[0].errorMessage, REEL_CODE_REFUSAL.error);
    assert.deepEqual(attempts[0].manualEntryHint, { suggestedSupplier: 'LCSC' });
  });

  it('leaves the hint empty on a failed scan given none', () => {
    const attempts = attemptsWithDecodeFailed([newScanAttempt(1, 'junk', { barcode: 'junk' })], 1, 'not a barcode');
    assert.equal(attempts[0].manualEntryHint, null);
  });
});
