// Which chat is open, remembered for this tab only, so a refresh brings it back. A closed tab forgets it.
//
// Only its id: the messages come from the backend, which checks that the chat belongs to whoever is signed in.

const KEY = 'twin-open-chat';

export function lastOpenChat(): string | null {
    try {
        return sessionStorage.getItem(KEY);
    } catch {
        return null; // Storage is blocked: a refresh starts a new chat
    }
}

export function rememberOpenChat(id: string | null): void {
    try {
        if (id) sessionStorage.setItem(KEY, id);
        else sessionStorage.removeItem(KEY);
    } catch {
        // Storage is blocked: see lastOpenChat
    }
}

// The page is drawn before React starts, and would greet for a moment although a chat is about to appear. This runs at
// the very top of the page and hides the greeting, like the attribute in sidebar-folded.ts. See `reopening:` in globals.css.
export const MARK_REOPENING = `try{if(sessionStorage.getItem('${KEY}'))document.documentElement.dataset.reopening=''}catch{}`;

export function finishReopening(): void {
    delete document.documentElement.dataset.reopening;
}
