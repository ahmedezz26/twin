// Who is signed in, and the token that proves it to the backend.
//
// Google gives the page an ID token: a JWT it signed, valid for one hour. The page hands it to the backend once and gets
// a session token back, valid for days. That one is kept in this browser, so a refresh doesn't sign the visitor out, and
// sent with every request. Any script on this page could read it there, so text from the model or the visitor must never
// be inserted as HTML.

export const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

const KEY = 'twin-sign-in';

interface Session {
    token: string;
    userId: string;
    name: string;
    expiresAt: number; // in milliseconds, like Date.now()
}

export interface SignIn extends Session {
    expired: boolean; // still the same user, but the backend refuses the token: they must sign in again
}

/** The backend refused the token */
export class SignInExpiredError extends Error {}

let current: SignIn | null | undefined; // undefined: this browser's storage wasn't read yet
const listeners = new Set<() => void>();

/** Who Google says this is, only to show it. Whether the token is genuine is checked by the backend. */
function readGoogleToken(token: string): { userId: string; name: string } {
    const base64 = token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/');
    const bytes = Uint8Array.from(atob(base64), (character) => character.charCodeAt(0));
    const claims = JSON.parse(new TextDecoder().decode(bytes));
    return { userId: claims.sub, name: claims.name ?? '' };
}

function readStorage(): SignIn | null {
    try {
        const { token, userId, name, expiresAt } = JSON.parse(localStorage.getItem(KEY) ?? '');
        if (!token || !userId || !expiresAt) return null;
        return { token, userId, name, expiresAt, expired: expiresAt <= Date.now() };
    } catch {
        return null; // Nothing there, or storage is blocked: signing in still works, until the page is refreshed
    }
}

function writeStorage(session: Session | null): void {
    try {
        if (session) localStorage.setItem(KEY, JSON.stringify(session));
        else localStorage.removeItem(KEY);
    } catch {
        // Storage is blocked: see readStorage
    }
}

function change(next: SignIn | null): void {
    current = next;
    listeners.forEach((listener) => listener());
}

export function currentSignIn(): SignIn | null {
    if (current === undefined) current = readStorage();
    return current;
}

/** Exchanges Google's token for a session of our own */
export async function signIn(googleToken: string): Promise<void> {
    const response = await fetch(`${API_URL}/session`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id_token: googleToken }),
    });
    if (!response.ok) throw new Error(`POST /session failed: ${response.status}`);
    const { token, expires_at } = await response.json();

    const session = { token, ...readGoogleToken(googleToken), expiresAt: Date.parse(expires_at) };
    writeStorage(session);
    change({ ...session, expired: session.expiresAt <= Date.now() });
}

/** Signs out here at once. The backend ends the session too, so a copy of the token is worthless from then on. */
export function signOut(): void {
    const user = currentSignIn();
    writeStorage(null);
    change(null);
    if (!user) return;
    fetch(`${API_URL}/session`, { method: 'DELETE', headers: { Authorization: `Bearer ${user.token}` } })
        .then((response) => {
            if (!response.ok) throw new Error(`DELETE /session failed: ${response.status}`);
        })
        .catch((error) => console.error('The session stays valid until it expires:', error));
}

/** Calls the listener after every change, also when it was made in another tab. Returns how to stop that. */
export function subscribe(listener: () => void): () => void {
    const onStorage = () => {
        const stored = readStorage();
        if (stored?.token !== currentSignIn()?.token) change(stored);
    };
    listeners.add(listener);
    window.addEventListener('storage', onStorage);
    return () => {
        listeners.delete(listener);
        window.removeEventListener('storage', onStorage);
    };
}

// Signed-in users get a wider page with the sidebar. Like the fold (sidebar-folded.ts) that is an attribute on <html>,
// set before the page is first drawn, so it doesn't jump after a refresh. See the `signed-in:` variant in globals.css.
export const APPLY_SIGN_IN = `try{if(JSON.parse(localStorage.getItem('${KEY}')).expiresAt>Date.now())document.documentElement.dataset.signedIn=''}catch{}`;

/** The same from React, after every change */
export function applySignIn(): void {
    const user = currentSignIn();
    document.documentElement.toggleAttribute('data-signed-in', user !== null && !user.expired);
}

/** fetch, in the name of whoever is signed in */
export async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
    const user = currentSignIn();
    const headers = new Headers(init.headers);
    if (user) headers.set('Authorization', `Bearer ${user.token}`);

    const response = await fetch(url, { ...init, headers });
    if (user && response.status === 401) {
        // Unless they signed in again while this request was on its way
        if (currentSignIn()?.token === user.token) change({ ...user, expired: true });
        throw new SignInExpiredError('Please sign in again');
    }
    return response;
}
