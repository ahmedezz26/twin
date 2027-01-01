// A thumb up or down on an answer. The backend saves it, see backend/thumbs.py.

import { API_URL } from './sign-in.ts';

/** `ticket` came with the answer. Sending another thumb with the same ticket replaces the first one. */
export async function rateAnswer(ticket: string, up: boolean): Promise<void> {
    // Not apiFetch: that would also send who is signed in, which nobody needs to know here
    const response = await fetch(`${API_URL}/feedback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ticket, up }),
    });
    if (!response.ok) throw new Error(`Rating failed: ${response.status}`);
}
