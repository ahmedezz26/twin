// Reads the answer of POST /chat/stream while it is still arriving (Server-Sent Events).
// The browser's own EventSource can only send GET requests, so this uses fetch and reads the body itself.

import { API_URL, apiFetch } from './sign-in.ts';

export type ChatEvent =
    | { type: 'status'; texts: string[] } // playful lines to show while waiting
    | { type: 'token'; text: string } // the next piece of the answer
    // The answer is complete and saved. With the ticket it can be rated; null in a chat that isn't recorded
    | { type: 'done'; session_id: string; rating_ticket?: string | null }
    | { type: 'error'; message: string }; // something failed after the stream had started

/** Turns the raw bytes into events. The network can cut them anywhere, even inside a letter. */
export async function* parseEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    try {
        while (true) {
            const { done, value } = await reader.read();
            if (done) return;
            buffer += decoder.decode(value, { stream: true });

            // An empty line ends an event; whatever follows the last one is still incomplete
            const blocks = buffer.split('\n\n');
            buffer = blocks.pop() ?? '';
            for (const block of blocks) {
                const lines = block.split('\n');
                const type = lines.find((line) => line.startsWith('event: '))?.slice('event: '.length);
                const data = lines.find((line) => line.startsWith('data: '))?.slice('data: '.length);
                if (type && data) yield { type, ...JSON.parse(data) } as ChatEvent;
                // Nothing for the visitor follows, but the server may keep the connection open for its trace
                if (type === 'done' || type === 'error') return;
            }
        }
    } finally {
        reader.releaseLock();
    }
}

/**
 * Shows the answer word by word at a readable speed: the model writes faster than anyone can follow.
 * The server doesn't wait for this, it may finish long before the last word is shown.
 */
export async function* pace(
    events: AsyncIterable<ChatEvent>,
    charactersPerSecond: number,
    signal: AbortSignal
): AsyncGenerator<ChatEvent> {
    let due = performance.now(); // when the next word may be shown
    let askedAt = due;
    for await (const event of events) {
        due += performance.now() - askedAt; // time spent waiting for the model doesn't count as being late
        if (event.type !== 'token') {
            yield event;
            askedAt = performance.now();
            continue;
        }
        for (const word of event.text.split(/(?<=\s)(?=\S)/)) {
            signal.throwIfAborted();
            yield { type: 'token', text: word };
            due += (word.length / charactersPerSecond) * 1000;
            // No wait when late, so the text catches up: browsers slow down timers in background tabs
            const wait = due - performance.now();
            if (wait > 0) await new Promise((resolve) => setTimeout(resolve, wait));
        }
        askedAt = performance.now();
    }
}

export interface Question {
    message: string;
    sessionId: string;
    stoppedQuestion?: string; // the visitor stopped its answer: the server forgets it
    allowReading: boolean; // the visitor agreed that this chat is read to improve the twin
}

/** Asks the twin one question. Aborting `signal` closes the connection, which also stops the model. */
export async function* streamChat(question: Question, signal: AbortSignal): AsyncGenerator<ChatEvent> {
    const response = await apiFetch(`${API_URL}/chat/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            message: question.message,
            session_id: question.sessionId || undefined,
            stopped_question: question.stoppedQuestion,
            allow_reading: question.allowReading,
        }),
        signal,
    });
    if (!response.ok || !response.body) throw new Error(`Chat request failed: ${response.status}`);
    yield* parseEvents(response.body);
}

/** Starts the server when it is asleep, so it is ready by the time the first question is typed. */
export async function wakeBackend(): Promise<void> {
    // Only a head start: if this fails, the question itself still starts the server
    await fetch(`${API_URL}/health`).catch(() => undefined);
}
