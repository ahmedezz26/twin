/** An arc around the origin, open to the right, 34 degrees up and down */
function arc(radius: number): string {
    const x = (radius * Math.cos((34 * Math.PI) / 180)).toFixed(2);
    const y = (radius * Math.sin((34 * Math.PI) / 180)).toFixed(2);
    return `M${x} -${y}A${radius} ${radius} 0 0 1 ${x} ${y}`;
}

const HERO_ARCS = [
    { radius: 92, opacity: 0.6 },
    { radius: 114, opacity: 0.36 },
    { radius: 136, opacity: 0.18 },
];

/** Around the portrait, to both sides: the sensor view of a car, which is what the real Ezz works on */
export function RadarField() {
    return (
        <svg
            aria-hidden="true"
            viewBox="-140 -90 280 180"
            className="absolute left-1/2 top-1/2 w-[194.5%] max-w-none -translate-1/2 text-accent"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
        >
            {HERO_ARCS.map(({ radius, opacity }, i) => (
                <g key={radius} opacity={opacity}>
                    <g className="radar-arc" style={{ animationDelay: `${150 + i * 140}ms`, transformOrigin: '0 0' }}>
                        <path d={arc(radius)} />
                        <path d={arc(radius)} transform="scale(-1 1)" />
                    </g>
                </g>
            ))}
        </svg>
    );
}

/** The same radar, small: the twin is working on an answer */
export function RadarScan() {
    return (
        <svg
            aria-hidden="true"
            viewBox="-3 -10 22 20"
            className="h-5 w-5.5 shrink-0 text-accent"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
        >
            <circle r="2.5" fill="currentColor" stroke="none" />
            {[7, 12, 17].map((radius, i) => (
                <path key={radius} d={arc(radius)} className="radar-scan" style={{ animationDelay: `${i * 180}ms` }} />
            ))}
        </svg>
    );
}
