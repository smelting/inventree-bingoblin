import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { newReceiveId } from '../src/receiveId.ts';

const VERSION_4_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

describe('a receive id', () => {
  it('is a version 4 UUID built from the random bytes', () => {
    assert.equal(newReceiveId((bytes) => bytes.fill(0xff)), 'ffffffff-ffff-4fff-bfff-ffffffffffff');
    assert.equal(newReceiveId((bytes) => bytes.fill(0)), '00000000-0000-4000-8000-000000000000');
  });

  it('comes from crypto.getRandomValues by default and differs every time', () => {
    const ids = new Set(Array.from({ length: 50 }, () => newReceiveId()));
    assert.equal(ids.size, 50);
    for (const id of ids) assert.match(id, VERSION_4_UUID);
  });
});
