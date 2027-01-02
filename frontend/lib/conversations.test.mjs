// Run with `npm test`
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { claimConversation, groupByAge, openConversation } from './conversations.ts';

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

test('chats are grouped by the day of their last message, in the order they came', () => {
    const now = new Date(2026, 2, 10, 9, 0);
    const at = (...date) => ({ id: date.join('-'), title: null, updated_at: new Date(...date).toISOString() });
    const chats = [
        at(2026, 2, 10, 0, 0), // midnight: just today
        at(2026, 2, 9, 23, 59),
        at(2026, 2, 9, 0, 0),
        at(2026, 2, 3, 0, 0),
        at(2026, 2, 2, 23, 59),
    ];
    assert.deepEqual(groupByAge(chats, now), [
        { label: 'Today', chats: [chats[0]] },
        { label: 'Yesterday', chats: [chats[1], chats[2]] },
        { label: 'Last 7 days', chats: [chats[3]] },
        { label: 'Earlier', chats: [chats[4]] },
    ]);
});

test('groups without a chat are left out', () => {
    assert.deepEqual(groupByAge([], new Date()), []);
    const now = new Date();
    assert.deepEqual(
        groupByAge([{ id: 'a', title: 'A', updated_at: now.toISOString() }], now).map(({ label }) => label),
        ['Today']
    );
});
