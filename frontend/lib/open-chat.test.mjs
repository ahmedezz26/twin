// Run with `npm test`
import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';
import vm from 'node:vm';

import { finishReopening, lastOpenChat, MARK_REOPENING, rememberOpenChat } from './open-chat.ts';

beforeEach(() => {
    const stored = new Map();
    globalThis.sessionStorage = {
        getItem: (key) => stored.get(key) ?? null,
        setItem: (key, value) => stored.set(key, value),
        removeItem: (key) => stored.delete(key),
    };
    globalThis.document = { documentElement: { dataset: {} } };
});

const blockStorage = () =>
    Object.defineProperty(globalThis, 'sessionStorage', {
        configurable: true,
        get() {
            throw new Error('blocked');
        },
        set(value) {
            Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, writable: true, value });
        },
    });

/** What the script at the top of the page does, with the storage and the page of this test */
const markReopening = () => vm.runInNewContext(MARK_REOPENING, { sessionStorage: globalThis.sessionStorage, document });
const isMarked = () => 'reopening' in document.documentElement.dataset;

test('the open chat survives a refresh', () => {
    assert.equal(lastOpenChat(), null);
    rememberOpenChat('chat-1');
    assert.equal(lastOpenChat(), 'chat-1');
});

test('a new chat or signing out forgets it', () => {
    rememberOpenChat('chat-1');
    rememberOpenChat(null);
    assert.equal(lastOpenChat(), null);
});

test('the greeting is hidden only while a chat is being opened again', () => {
    markReopening();
    assert.equal(isMarked(), false);

    rememberOpenChat('chat-1');
    markReopening();
    assert.equal(isMarked(), true);

    finishReopening();
    assert.equal(isMarked(), false);
});

test('with a blocked storage the page works, it just forgets the chat', () => {
    blockStorage();
    rememberOpenChat('chat-1');
    assert.equal(lastOpenChat(), null);
});
