// Run with `npm test`
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { claimConversation, openConversation } from './conversations.ts';

function answerWith(status) {
    const requests = [];
    globalThis.fetch = async (url, init) => {
        requests.push(`${init.method ?? 'GET'} ${new URL(url).pathname}`);
        return new Response(null, { status });
    };
    return requests;
}

test('claiming a saved chat puts it into the account', async () => {
    const requests = answerWith(204);
    assert.equal(await claimConversation('chat-1'), true);
    assert.deepEqual(requests, ['POST /conversations/chat-1/claim']);
});

test('a chat whose first answer is still being written is not saved yet: no error, try again later', async () => {
    answerWith(404);
    assert.equal(await claimConversation('chat-1'), false);
});

test('any other failure is an error', async () => {
    answerWith(500);
    await assert.rejects(claimConversation('chat-1'));
});

test('opening a chat that is gone is not a failure', async () => {
    answerWith(404);
    assert.equal(await openConversation('chat-1'), null);
});

test('opening a chat while the backend has a problem is one', async () => {
    answerWith(503);
    await assert.rejects(openConversation('chat-1'));
});
