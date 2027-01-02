import { splitLinks } from '@/lib/links';

/** A message of the twin: plain text, with its web addresses (in a new tab) and email addresses as links */
export default function MessageText({ text }: { text: string }) {
    return splitLinks(text).map((part, i) =>
        part.href ? (
            <a
                key={i}
                href={part.href}
                title={part.href}
                {...(part.href.startsWith('mailto:') ? {} : { target: '_blank', rel: 'noopener noreferrer' })}
                className="text-accent underline underline-offset-3 hover:decoration-2"
            >
                {part.text}
                <span className="sr-only">
                    {part.href.startsWith('mailto:') ? ' (opens your email program)' : ' (opens in a new tab)'}
                </span>
            </a>
        ) : (
            part.text
        ),
    );
}
