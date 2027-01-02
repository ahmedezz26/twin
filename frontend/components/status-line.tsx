'use client';

import { useEffect, useState } from 'react';
import { RadarScan } from '@/components/radar';

const SECONDS_PER_LINE = 2.5;

/** The playful "working on it" line. Moves on to the next one while the wait lasts. */
export default function StatusLine({ texts }: { texts: string[] }) {
    const [index, setIndex] = useState(0);

    useEffect(() => {
        const timer = setInterval(() => setIndex((i) => i + 1), SECONDS_PER_LINE * 1000);
        return () => clearInterval(timer);
    }, []);

    return (
        <div role="status" className="flex min-h-7 items-center gap-3 text-ink-soft">
            <RadarScan />
            {texts.length > 0 && <span>{texts[index % texts.length]}</span>}
        </div>
    );
}
