// Who is signed in, and the token that proves it to the backend.
//
// Google gives the page an ID token: a JWT it signed, valid for one hour. The page keeps it in this browser, so a
// refresh doesn't sign the visitor out, and sends it with every request. Any script on this page could read it there,
// so text from the model or the visitor must never be inserted as HTML.

const KEY = 'twin-sign-in';

export interface SignIn {
    token: string;
    userId: string;
    name: string;
    expired: boolean; // still the same user, but the backend refuses the token: they must sign in again
}

/** The backend refused the token */
export class SignInExpiredError extends Error {}

let current: SignIn | null | undefined; // undefined: this browser's storage wasn't read yet
const listeners = new Set<() => void>();

/** Only reads what the token says, to show it. Whether the token is genuine is checked by the backend. */
function read(token: string | null): SignIn | null {
    if (!token) return null;
    try {
        const base64 = token.split('.')[1].replaceAll('-', '+').replaceAll('_', '/');
        const bytes = Uint8Array.from(atob(base64), (character) => character.charCodeAt(0));
        const claims = JSON.parse(new TextDecoder().decode(bytes));
        if (!claims.sub) return null;
        return { token, userId: claims.sub, name: claims.name ?? '', expired: claims.exp * 1000 <= Date.now() };
    } catch {
        return null;
    }
}

function readStorage(): SignIn | null {
    try {
        return read(localStorage.getItem(KEY));
    } catch {
        return null; // Storage is blocked: signing in still works, until the page is refreshed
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

export function signIn(token: string): void {
    const next = read(token);
    try {
        if (next) localStorage.setItem(KEY, token);
        else localStorage.removeItem(KEY);
    } catch {
        // Storage is blocked: see readStorage
    }
    change(next);
}

export function signOut(): void {
    signIn('');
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
export const APPLY_SIGN_IN = `try{const t=localStorage.getItem('${KEY}').split('.')[1].replace(/-/g,'+').replace(/_/g,'/');if(JSON.parse(atob(t)).exp*1000>Date.now())document.documentElement.dataset.signedIn=''}catch{}`;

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
