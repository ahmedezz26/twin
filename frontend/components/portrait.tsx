/** Ezz's photo in a circle, cropped to the face so it stays readable when small. The size comes from `className`. */
export default function Portrait({ className }: { className: string }) {
    return (
        <span className={`morph-portrait relative block shrink-0 overflow-hidden rounded-full bg-raised ${className}`}>
            {/* eslint-disable-next-line @next/next/no-img-element -- a static export can't resize images, so next/image adds nothing */}
            <img
                src="/avatar.png"
                alt="Ahmed Ezz"
                width={800}
                height={800}
                className="absolute -left-[2%] -top-[27%] h-auto w-[167%] max-w-none"
            />
        </span>
    );
}
