// The signed-in user's saved conversations: the list in the sidebar, opening one, deleting one.

import { API_URL, apiFetch } from './sign-in.ts';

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

/** Its messages, oldest first. Null: it doesn't exist (anymore), or it isn't theirs. */
export async function openConversation(id: string): Promise<SavedMessage[] | null> {
    const path = `/conversations/${id}`;
    const response = await apiFetch(`${API_URL}${path}`);
    if (response.status === 404) return null;
    if (!response.ok) throw new Error(`GET ${path} failed: ${response.status}`);
    return (await response.json()).messages;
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
