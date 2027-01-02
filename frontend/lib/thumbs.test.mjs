// Run with `npm test`
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { rateAnswer } from './thumbs.ts';

test('a thumb is sent with the ticket of its answer, and without who it is from', async () => {
    const requests = [];
    globalThis.fetch = async (url, options) => {
        requests.push({ url, ...options });
        return new Response(null, { status: 204 });
    };

    await rateAnswer('ticket-1', false);

    const [request] = requests;
    assert.equal(request.url, 'http://localhost:8000/feedback');
    assert.equal(request.method, 'POST');
    assert.deepEqual(JSON.parse(request.body), { ticket: 'ticket-1', up: false });
    assert.deepEqual(Object.keys(request.headers), ['Content-Type']);
});

test('a thumb that was not saved is an error', async () => {
    globalThis.fetch = async () => new Response('{}', { status: 502 });
    await assert.rejects(rateAnswer('ticket-1', true), /502/);
});
