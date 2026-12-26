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
const IN_A_WEEK = Date.now() + 7 * 24 * 3600 * 1000;

function googleToken(claims) {
    const encode = (value) => Buffer.from(JSON.stringify(value)).toString('base64url');
    return `${encode({ alg: 'RS256' })}.${encode({ exp: IN_AN_HOUR, ...claims })}.signature`;
}
const ANNA = googleToken({ sub: 'anna', name: 'Anna Müller 😀' });
const BEN = googleToken({ sub: 'ben', name: 'Ben' });

/** Signing in gives session-1, session-2, ...; every other request gets `status`. Returns the requests that were made */
function backend({ status = 200, signInStatus = 201, expiresAt = IN_A_WEEK } = {}) {
    const requests = [];
    let sessions = 0;
    globalThis.fetch = async (url, init) => {
        const { pathname } = new URL(url, 'http://localhost:8000');
        const headers = new Headers(init.headers);
        const request = { path: pathname, method: init.method ?? 'GET', authorization: headers.get('Authorization') };
        requests.push({ ...request, body: init.body, headers });
        if (request.method === 'POST' && pathname === '/session') {
            const session = { token: `session-${++sessions}`, expires_at: new Date(expiresAt).toISOString() };
            return Response.json(session, { status: signInStatus });
        }
        return new Response(status === 204 ? null : '{}', { status });
    };
    return requests;
}

beforeEach(() => {
    backend();
    signOut();
});

test("signing in exchanges Google's token for our own, and only ours is kept", async () => {
    const requests = backend();
    await signIn(ANNA);

    assert.equal(requests.length, 1);
    assert.deepEqual(JSON.parse(requests[0].body), { id_token: ANNA });
    assert.deepEqual(currentSignIn(), {
        token: 'session-1',
        userId: 'anna',
        name: 'Anna Müller 😀',
        expiresAt: IN_A_WEEK,
        expired: false,
    });
    assert.ok(![...saved.values()].join().includes(ANNA));
});

test('when signing in fails nobody is signed in, and the page hears about it', async () => {
    for (const signInStatus of [401, 503]) {
        backend({ signInStatus });
        await assert.rejects(signIn(ANNA));
        assert.equal(currentSignIn(), null);
        assert.equal(saved.size, 0);
    }
});

test('a visitor sends no token', async () => {
    const requests = backend();
    await apiFetch('/chat');
    assert.equal(requests[0].authorization, null);
});

test('a signed-in user sends the token with every request, next to the other headers', async () => {
    const requests = backend();
    await signIn(ANNA);
    await apiFetch('/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
    assert.equal(requests[1].method, 'POST');
    assert.equal(requests[1].authorization, 'Bearer session-1');
    assert.equal(requests[1].headers.get('Content-Type'), 'application/json');
});

test('signing out ends the session at the backend, and no token is sent or kept', async () => {
    const requests = backend({ status: 204 });
    await signIn(ANNA);
    signOut();
    assert.equal(currentSignIn(), null); // at once, without waiting for the backend
    assert.equal(saved.size, 0);
    assert.deepEqual([requests[1].method, requests[1].path], ['DELETE', '/session']);
    assert.equal(requests[1].authorization, 'Bearer session-1');

    await apiFetch('/chat');
    assert.equal(requests[2].authorization, null);
});

test('signing out works in this browser when the backend is down', async (t) => {
    t.mock.method(console, 'error', () => {});
    await signIn(ANNA);
    globalThis.fetch = async () => {
        throw new TypeError('Failed to fetch');
    };
    signOut();
    await new Promise((resolve) => setImmediate(resolve)); // an unhandled rejection would fail the test
    assert.equal(currentSignIn(), null);
    assert.equal(saved.size, 0);
});

test('a refused token means the sign-in has expired: still the same user, who must sign in again', async () => {
    backend({ status: 401 });
    await signIn(ANNA);
    await assert.rejects(apiFetch('/chat'), SignInExpiredError);
    assert.equal(currentSignIn().userId, 'anna');
    assert.equal(currentSignIn().expired, true);
});

test('a late refusal of an old token does not touch the new sign-in', async () => {
    await signIn(ANNA);
    globalThis.fetch = async () => {
        backend();
        await signIn(BEN); // while the request with Anna's token is still on its way
        return new Response('{}', { status: 401 });
    };
    // Both backends start counting at 1, so give Anna's session a name of its own
    currentSignIn().token = 'annas-session';
    await assert.rejects(apiFetch('/chat'), SignInExpiredError);
    assert.deepEqual([currentSignIn().userId, currentSignIn().expired], ['ben', false]);
});

test('other errors are not a sign-in problem', async () => {
    backend({ status: 503 });
    await signIn(ANNA);
    assert.equal((await apiFetch('/chat')).status, 503);
    assert.equal(currentSignIn().expired, false);
});

test('a session whose time is over counts as expired without asking the server', async () => {
    backend({ expiresAt: Date.now() - 1000 });
    await signIn(ANNA);
    assert.equal(currentSignIn().expired, true);
});

test('another tab signing in or out counts here too', async () => {
    let changes = 0;
    const unsubscribe = subscribe(() => changes++);
    await signIn(ANNA);
    const annas = new Map(saved);

    saved.clear();
    window.dispatchEvent(new Event('storage'));
    assert.equal(currentSignIn(), null);

    annas.forEach((value, key) => saved.set(key, value));
    window.dispatchEvent(new Event('storage'));
    assert.equal(currentSignIn().userId, 'anna');
    assert.equal(changes, 3);

    unsubscribe();
    signOut();
    assert.equal(changes, 3);
});

test('whatever else is in the storage signs nobody in', () => {
    // Also Google's own token, which the page kept there before it had sessions
    const incomplete = JSON.stringify({ token: 'x' });
    const unsubscribe = subscribe(() => {});
    for (const wrong of ['', 'hello', 'null', '{}', incomplete, ANNA]) {
        saved.set('twin-sign-in', wrong);
        window.dispatchEvent(new Event('storage'));
        assert.equal(currentSignIn(), null);
    }
    unsubscribe();
});
