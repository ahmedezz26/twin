// The signed-in user's saved conversations: the list in the sidebar, opening one, deleting one.

import { apiFetch } from './sign-in.ts';

// Signing in and the sidebar: only on a laptop (`npm run dev`) so far. The live backend has no database for the history yet.
export const CHAT_HISTORY = process.env.NODE_ENV === 'development';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export interface ConversationSummary {
    id: string;
    title: string | null;
    updated_at: string;
}

export interface SavedMessage {
    role: 'user' | 'assistant';
    content: string;
    timestamp: string;
}

async function request(path: string, method = 'GET'): Promise<Response> {
    const response = await apiFetch(`${API_URL}${path}`, { method });
    if (!response.ok) throw new Error(`${method} ${path} failed: ${response.status}`);
    return response;
}

/** Newest first */
export async function listConversations(): Promise<ConversationSummary[]> {
    return (await request('/conversations')).json();
}

/** Its messages, oldest first */
export async function openConversation(id: string): Promise<SavedMessage[]> {
    return (await (await request(`/conversations/${id}`)).json()).messages;
}

/** Puts a chat that was started before signing in into the user's account. False: nothing of it is saved yet. */
export async function claimConversation(id: string): Promise<boolean> {
    const path = `/conversations/${id}/claim`;
    const response = await apiFetch(`${API_URL}${path}`, { method: 'POST' });
    if (response.status === 404) return false;
    if (!response.ok) throw new Error(`POST ${path} failed: ${response.status}`);
    return true;
}

export async function deleteConversation(id: string): Promise<void> {
    await request(`/conversations/${id}`, 'DELETE');
}
