// Run with `npm test`
import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';

import { agreeFor, isAgreed, lastTick, rememberTick } from './reading-consent.ts';

beforeEach(() => {
    const stored = new Map();
    globalThis.sessionStorage = {
        getItem: (key) => stored.get(key) ?? null,
        setItem: (key, value) => stored.set(key, value),
        removeItem: (key) => stored.delete(key),
    };
});

test('nobody has agreed to anything at the start', () => {
    assert.equal(lastTick(null), false);
    assert.equal(isAgreed('chat-1'), false);
});

test('the tick survives a refresh, and so does taking it out', () => {
    rememberTick(true, null);
    assert.equal(lastTick(null), true);
    rememberTick(false, null);
    assert.equal(lastTick(null), false);
});

test("the next person in the same tab doesn't get the last one's tick", () => {
    rememberTick(true, 'anna');
    assert.equal(lastTick('anna'), true);
    assert.equal(lastTick('ben'), false);
    assert.equal(lastTick(null), false); // signed out
});

test('agreeing counts for one chat only', () => {
    agreeFor('chat-1');
    assert.equal(isAgreed('chat-1'), true);
    assert.equal(isAgreed('chat-2'), false); // e.g. an older one, opened from the sidebar
});

test('a new chat without the tick is not agreed to', () => {
    agreeFor('chat-1');
    agreeFor(null);
    assert.equal(isAgreed('chat-1'), false);
});

test('without storage nobody has agreed', () => {
    Object.defineProperty(globalThis, 'sessionStorage', {
        configurable: true,
        get() {
            throw new Error('blocked');
        },
        set(value) {
            Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, writable: true, value });
        },
    });
    rememberTick(true, null);
    agreeFor('chat-1');
    assert.equal(lastTick(null), false);
    assert.equal(isAgreed('chat-1'), false);
});
