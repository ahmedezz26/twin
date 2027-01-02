import { splitLinks } from '@/lib/links';

/** A message of the twin: plain text, with its web addresses as links that open in a new tab */
export default function MessageText({ text }: { text: string }) {
    return splitLinks(text).map((part, i) =>
        part.href ? (
            <a
                key={i}
                href={part.href}
                title={part.href}
                target="_blank"
                rel="noopener noreferrer"
                className="text-accent underline underline-offset-3 hover:decoration-2"
            >
                {part.text}
                <span className="sr-only"> (opens in a new tab)</span>
            </a>
        ) : (
            part.text
        ),
    );
}
