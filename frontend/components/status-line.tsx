'use client';

import { useEffect, useState } from 'react';

const SECONDS_PER_LINE = 2.5;

/** The playful "working on it" line. Moves on to the next one while the wait lasts. */
export default function StatusLine({ texts }: { texts: string[] }) {
    const [index, setIndex] = useState(0);

    useEffect(() => {
        const timer = setInterval(() => setIndex((i) => i + 1), SECONDS_PER_LINE * 1000);
        return () => clearInterval(timer);
    }, []);

    return (
        <div role="status" className="flex items-center gap-3 text-sm italic text-gray-500">
            <span className="flex space-x-1" aria-hidden="true">
                <span className="w-1.5 h-1.5 bg-gray-400 rounded-full animate-bounce" />
                <span className="w-1.5 h-1.5 bg-gray-400 rounded-full animate-bounce delay-100" />
                <span className="w-1.5 h-1.5 bg-gray-400 rounded-full animate-bounce delay-200" />
            </span>
            {texts.length > 0 && <span>{texts[index % texts.length]}</span>}
        </div>
    );
}
