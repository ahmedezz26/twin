// Run with `npm test` (Node's built-in test runner, no extra packages)
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { pace, parseEvents, streamChat, wakeBackend } from './chat-stream.ts';

// A response body that arrives in exactly these network pieces
function body(...pieces) {
    return new ReadableStream({
        start(controller) {
            for (const piece of pieces) {
                controller.enqueue(typeof piece === 'string' ? new TextEncoder().encode(piece) : piece);
            }
            controller.close();
        },
    });
}

async function collect(stream) {
    const events = [];
    for await (const event of parseEvents(stream)) events.push(event);
    return events;
}

test('reads several events from one network piece', async () => {
    const events = await collect(
        body('event: token\ndata: {"text": "I"}\n\nevent: token\ndata: {"text": " lead"}\n\n')
    );
    assert.deepEqual(events, [
        { type: 'token', text: 'I' },
        { type: 'token', text: ' lead' },
    ]);
});

test('joins an event that the network cut in two', async () => {
    const events = await collect(body('event: tok', 'en\ndata: {"te', 'xt": "Hello"}\n', '\n'));
    assert.deepEqual(events, [{ type: 'token', text: 'Hello' }]);
});

test('joins a letter that the network cut in two', async () => {
    // "é" is two bytes: cut between them
    const bytes = new TextEncoder().encode('event: token\ndata: {"text": "é"}\n\n');
    const cut = bytes.indexOf(0xc3) + 1;
    const events = await collect(body(bytes.slice(0, cut), bytes.slice(cut)));
    assert.deepEqual(events, [{ type: 'token', text: 'é' }]);
});

test('ignores keep-alive comments', async () => {
    const events = await collect(body(': ping\n\n', 'event: done\ndata: {"session_id": "abc"}\n\n'));
    assert.deepEqual(events, [{ type: 'done', session_id: 'abc' }]);
});

test('does not report an event that was never finished', async () => {
    assert.deepEqual(await collect(body('event: token\ndata: {"text": "I le')), []);
});

// Events that are all available at once, like an answer the server sent very quickly
async function* instantly(...events) {
    yield* events;
}

test('pace slows the words down without changing the text', async () => {
    const start = performance.now();
    let text = '';
    let pieces = 0;
    const events = instantly({ type: 'token', text: 'I lead the toy rockets' }, { type: 'done', session_id: 'abc' });
    for await (const event of pace(events, 100, new AbortController().signal)) {
        if (event.type === 'token') {
            text += event.text;
            pieces += 1;
        }
    }
    assert.equal(text, 'I lead the toy rockets');
    assert.equal(pieces, 5); // word by word, even if the server sent one big piece
    const elapsed = performance.now() - start;
    assert.ok(elapsed > 180 && elapsed < 600, `22 characters at 100 per second took ${elapsed} ms`);
});

test('pace does not delay other events', async () => {
    const start = performance.now();
    const events = instantly({ type: 'status', texts: ['Checking my blind spots...'] });
    for await (const event of pace(events, 1, new AbortController().signal)) assert.equal(event.type, 'status');
    assert.ok(performance.now() - start < 100);
});

test('pace stops showing words as soon as the visitor presses Stop', async () => {
    const abort = new AbortController();
    let text = '';
    await assert.rejects(async () => {
        const events = instantly({ type: 'token', text: 'one two three four' });
        for await (const event of pace(events, 100, abort.signal)) {
            text += event.text;
            if (text === 'one two ') abort.abort(); // everything already arrived: only pace can stop it
        }
    });
    assert.equal(text, 'one two ');
});

test('pace does not rush the first words after a long wait', async () => {
    async function* afterThinking() {
        yield { type: 'status', texts: ['Negotiating with my neurons...'] };
        await new Promise((resolve) => setTimeout(resolve, 1200));
        yield { type: 'token', text: 'I lead the toy rockets' };
    }
    let start = 0;
    for await (const event of pace(afterThinking(), 100, new AbortController().signal)) {
        if (event.type === 'token') start ||= performance.now();
    }
    const elapsed = performance.now() - start;
    assert.ok(elapsed > 180, `22 characters at 100 per second took only ${elapsed} ms`);
});

test('wakeBackend calls /health, and a failure there never reaches the page', async (t) => {
    const calls = [];
    t.mock.method(globalThis, 'fetch', async (url) => {
        calls.push(url);
        throw new TypeError('Failed to fetch');
    });
    await wakeBackend();
    assert.deepEqual(calls, ['http://localhost:8000/health']);
});

test('the answer ends at `done`, even while the connection stays open', { timeout: 2000 }, async () => {
    // The server still sends its trace then, and nobody should wait for that
    const open = new ReadableStream({
        start: (controller) => controller.enqueue(new TextEncoder().encode('event: done\ndata: {"session_id": "1"}\n\n')),
    });
    assert.deepEqual(await collect(open), [{ type: 'done', session_id: '1' }]);
});

test('a question says whether the visitor agreed that the chat is read', async (t) => {
    const sent = [];
    t.mock.method(globalThis, 'fetch', async (url, options) => {
        sent.push(JSON.parse(options.body));
        return new Response('event: done\ndata: {"session_id": "1"}\n\n');
    });
    for (const allowReading of [true, false]) {
        const question = { message: 'Hi', sessionId: '1', allowReading };
        for await (const event of streamChat(question, new AbortController().signal)) assert.equal(event.type, 'done');
    }
    assert.deepEqual(sent.map((body) => body.allow_reading), [true, false]);
});
