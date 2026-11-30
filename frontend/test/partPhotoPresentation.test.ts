import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import type { IdentifyResponse } from '../src/identifyEndpoint.ts';
import { planPhotoLine, receivedDetailLines } from '../src/partPhotoPresentation.ts';
import { identifyResponse, receivePlan, receiveResponse } from './identifyTestSupport.ts';

const PHOTO_URL = 'https://mm.digikey.com/Volume0/opasdata/d220001/medias/images/639/0805-RMCF-Series.jpg';

function identifyWithPhoto(photoUrl: string | null): IdentifyResponse {
  return identifyResponse('new_part', {
    digikey: { product: { photo_url: photoUrl } } as unknown as IdentifyResponse['digikey'],
  });
}

describe('part photo line of the receive plan', () => {
  it('says the photo will be added to the new part, with its thumbnail', () => {
    assert.deepEqual(planPhotoLine(receivePlan({ photo_will_be_added: true }), identifyWithPhoto(PHOTO_URL)), {
      text: "DigiKey's product photo will be added to the new part as its image.",
      thumbnailUrl: PHOTO_URL,
    });
  });

  it('shows the line without a thumbnail when the product has no photo link to show', () => {
    assert.equal(planPhotoLine(receivePlan({ photo_will_be_added: true }), identifyWithPhoto(null))?.thumbnailUrl, null);
  });

  it('shows nothing when no photo will be added or no part is created', () => {
    assert.equal(planPhotoLine(receivePlan({ photo_will_be_added: false }), identifyWithPhoto(PHOTO_URL)), null);
    assert.equal(
      planPhotoLine(receivePlan({ kind: 'add_stock', photo_will_be_added: true }), identifyWithPhoto(PHOTO_URL)),
      null,
    );
  });
});

describe('received details: part photo and notices', () => {
  it('an attached photo leads, followed by any notice', () => {
    const response = receiveResponse('received', { part_photo_attached: true, notices: ['datasheet link skipped'] });
    assert.deepEqual(receivedDetailLines(response), [
      { kind: 'part_photo_attached', text: "DigiKey's product photo was added to the part." },
      { kind: 'notice', text: 'datasheet link skipped' },
    ]);
  });

  it('a photo that was not added shows only the server notice saying why', () => {
    const notice = "DigiKey's product photo was not added to the new part: The photo download timed out.";
    assert.deepEqual(receivedDetailLines(receiveResponse('received', { part_photo_attached: false, notices: [notice] })), [
      { kind: 'notice', text: notice },
    ]);
  });

  it('an answer from a server without the photo keys shows nothing extra', () => {
    assert.deepEqual(receivedDetailLines(receiveResponse('received', {})), []);
  });
});
