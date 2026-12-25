// The visitor's saved conversations: the list in the sidebar, opening one, deleting one.

// Only on a laptop (`npm run dev`), where the backend has a pretend user. The live page has no sign-in yet, so no history.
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
    const response = await fetch(`${API_URL}${path}`, { method });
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

export async function deleteConversation(id: string): Promise<void> {
    await request(`/conversations/${id}`, 'DELETE');
}
