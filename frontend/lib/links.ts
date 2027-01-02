/** Finds the web and email addresses in a message, so the page can show them as links. */

export type TextPart = { text: string; href?: string };

// A web address, or an email address. The email part allows only plain characters, so it can't carry a subject or a bcc
const ADDRESS = /https?:\/\/[^\s<>"]+|[A-Za-z0-9._+-]{1,64}@(?:[A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,}/g;
const END_OF_SENTENCE = /[.,;:!?'*،؛؟]$/;
const MAX_SHOWN = 48;

function withoutPunctuation(address: string): string {
    for (;;) {
        const closesNothing = address.endsWith(')') && address.split(')').length > address.split('(').length;
        if (!closesNothing && !END_OF_SENTENCE.test(address)) return address;
        address = address.slice(0, -1);
    }
}

function shown(url: URL): string {
    const text = (url.host.replace(/^www\./, '') + url.pathname + url.search + url.hash).replace(/\/$/, '');
    return text.length > MAX_SHOWN ? text.slice(0, MAX_SHOWN - 1) + '…' : text;
}

export function splitLinks(message: string): TextPart[] {
    const parts: TextPart[] = [];
    let end = 0; // of the last link
    for (const match of message.matchAll(ADDRESS)) {
        const isWeb = /^https?:/.test(match[0]);
        const address = isWeb ? withoutPunctuation(match[0]) : match[0];
        if (isWeb && !URL.canParse(address)) continue;
        if (match.index > end) parts.push({ text: message.slice(end, match.index) });
        parts.push(isWeb ? { text: shown(new URL(address)), href: address } : { text: address, href: `mailto:${address}` });
        end = match.index + address.length;
    }
    if (end < message.length) parts.push({ text: message.slice(end) });
    return parts;
}
