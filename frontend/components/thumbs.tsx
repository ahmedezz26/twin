import { useState } from 'react';
import { ThumbsDown, ThumbsUp } from 'lucide-react';
import { rateAnswer } from '@/lib/thumbs';

const CHOICES = [
    { up: true, label: 'Good answer', Icon: ThumbsUp },
    { up: false, label: 'Bad answer', Icon: ThumbsDown },
];

/** Under an answer that can be rated: only in a chat whose visitor agreed that it may be read */
export default function Thumbs({ ticket }: { ticket: string }) {
    const [chosen, setChosen] = useState<boolean | null>(null);
    const [isSending, setIsSending] = useState(false);
    const [message, setMessage] = useState('');

    const choose = async (up: boolean) => {
        if (isSending || up === chosen) return; // one after the other, or an old choice could arrive last
        setIsSending(true);
        setChosen(up); // at once, it almost always works
        setMessage('');
        try {
            await rateAnswer(ticket, up);
            setMessage('Thanks for the feedback.');
        } catch (error) {
            console.error('Error:', error);
            setChosen(chosen);
            setMessage("I couldn't save that. Please try again.");
        } finally {
            setIsSending(false);
        }
    };

    return (
        <div className="mt-1 -ml-2.5 flex items-center text-ink-soft">
            {CHOICES.map(({ up, label, Icon }) => (
                <button
                    key={label}
                    onClick={() => void choose(up)}
                    aria-label={label}
                    aria-pressed={chosen === up}
                    title={label}
                    className="grid size-10 place-items-center rounded-full transition-colors hover:bg-panel hover:text-ink aria-pressed:text-accent"
                >
                    <Icon className={`size-4 ${chosen === up ? 'fill-current' : ''}`} />
                </button>
            ))}
            <span role="status" className="ml-1.5 text-xs">
                {message}
            </span>
        </div>
    );
}
