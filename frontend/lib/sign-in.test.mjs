// Run with `npm test`
import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';

// Just enough of a browser: its storage, and a window that other tabs can send events to
const saved = new Map();
globalThis.localStorage = {
    getItem: (key) => saved.get(key) ?? null,
    setItem: (key, value) => void saved.set(key, value),
    removeItem: (key) => void saved.delete(key),
};
globalThis.window = new EventTarget();

const { apiFetch, currentSignIn, signIn, signOut, SignInExpiredError, subscribe } = await import('./sign-in.ts');

const IN_AN_HOUR = Math.floor(Date.now() / 1000) + 3600;

function token(claims) {
    const encode = (value) => Buffer.from(JSON.stringify(value)).toString('base64url');
    return `${encode({ alg: 'RS256' })}.${encode({ exp: IN_AN_HOUR, ...claims })}.signature`;
}
const ANNA = token({ sub: 'anna', name: 'Anna Müller 😀' });
const BEN = token({ sub: 'ben', name: 'Ben' });

/** Every request gets this answer; returns the requests that were made */
function answerWith(status) {
    const requests = [];
    globalThis.fetch = async (url, init) => {
        requests.push({ url, ...init });
        return new Response('{}', { status });
    };
    return requests;
}

beforeEach(() => signOut());

test('reads who signed in from the token, including letters outside English', () => {
    signIn(ANNA);
    assert.deepEqual(currentSignIn(), { token: ANNA, userId: 'anna', name: 'Anna Müller 😀', expired: false });
});

test('something that is not a token signs nobody in', () => {
    for (const bad of ['', 'hello', 'a.b.c', token({ sub: undefined })]) {
        signIn(bad);
        assert.equal(currentSignIn(), null);
    }
});

test('a visitor sends no token', async () => {
    const requests = answerWith(200);
    await apiFetch('/chat');
    assert.equal(requests[0].headers.get('Authorization'), null);
});

test('a signed-in user sends the token with every request, next to the other headers', async () => {
    const requests = answerWith(200);
    signIn(ANNA);
    await apiFetch('/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
    assert.equal(requests[0].method, 'POST');
    assert.equal(requests[0].headers.get('Authorization'), `Bearer ${ANNA}`);
    assert.equal(requests[0].headers.get('Content-Type'), 'application/json');
});

test('after signing out no token is sent or kept', async () => {
    const requests = answerWith(200);
    signIn(ANNA);
    signOut();
    await apiFetch('/chat');
    assert.equal(requests[0].headers.get('Authorization'), null);
    assert.equal(saved.size, 0);
});

test('a refused token means the sign-in has expired: still the same user, who must sign in again', async () => {
    answerWith(401);
    signIn(ANNA);
    await assert.rejects(apiFetch('/chat'), SignInExpiredError);
    assert.equal(currentSignIn().userId, 'anna');
    assert.equal(currentSignIn().expired, true);
});

test('a late refusal of an old token does not touch the new sign-in', async () => {
    signIn(ANNA);
    globalThis.fetch = async () => {
        signIn(BEN); // while the request with Anna's token is still on its way
        return new Response('{}', { status: 401 });
    };
    await assert.rejects(apiFetch('/chat'), SignInExpiredError);
    assert.deepEqual([currentSignIn().userId, currentSignIn().expired], ['ben', false]);
});

test('other errors are not a sign-in problem', async () => {
    answerWith(503);
    signIn(ANNA);
    assert.equal((await apiFetch('/chat')).status, 503);
    assert.equal(currentSignIn().expired, false);
});

test('a token whose time is over counts as expired without asking the server', () => {
    signIn(token({ sub: 'anna', name: 'Anna', exp: 1 }));
    assert.equal(currentSignIn().expired, true);
});

test('signing out in another tab signs out here too', () => {
    let changes = 0;
    const unsubscribe = subscribe(() => changes++);
    signIn(ANNA);
    saved.clear();
    window.dispatchEvent(new Event('storage'));
    assert.equal(currentSignIn(), null);
    assert.equal(changes, 2);

    unsubscribe();
    signIn(ANNA);
    assert.equal(changes, 2);
});
