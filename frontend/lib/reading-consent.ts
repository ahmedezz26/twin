// Did the visitor agree that this chat may be read to improve the twin? (The box on the first screen.)
//
// Remembered for this tab only. Whenever something is unknown, the answer is no: nothing is stored yet,
// storage is blocked, or the chat was opened from the sidebar and not agreed to in this tab.

const TICK_KEY = 'twin-reading-tick'; // whose box was ticked last, so a refresh doesn't empty it
const CHAT_KEY = 'twin-reading-chat'; // the one chat that was agreed to

function read(key: string): string | null {
    try {
        return sessionStorage.getItem(key);
    } catch {
        return null;
    }
}

function write(key: string, value: string | null): void {
    try {
        if (value === null) sessionStorage.removeItem(key);
        else sessionStorage.setItem(key, value);
    } catch {
        // Storage is blocked: see above
    }
}

/** Belongs to one person: whoever uses the tab after them starts with an empty box. null = not signed in */
const owner = (userId: string | null) => (userId === null ? 'visitor' : `user:${userId}`);

export const lastTick = (userId: string | null): boolean => read(TICK_KEY) === owner(userId);

export const rememberTick = (ticked: boolean, userId: string | null): void =>
    write(TICK_KEY, ticked ? owner(userId) : null);

/** Called with the first question of a chat; null when its box isn't ticked */
export const agreeFor = (chatId: string | null): void => write(CHAT_KEY, chatId);

export const isAgreed = (chatId: string): boolean => read(CHAT_KEY) === chatId;
