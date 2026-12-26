'use client';

import { useRef, useState } from 'react';
import Script from 'next/script';
import { signIn } from '@/lib/sign-in';

// Our app's name at Google. Not a secret: every visitor's browser gets it. The backend accepts only tokens made for
// this ID (AUTH_AUDIENCE), and Google shows the button only on the addresses registered for it.
const GOOGLE_CLIENT_ID = '91984747500-cs3cebmt04rr0553ksabc3u3mciutqi2.apps.googleusercontent.com';

// The two functions we use from Google's script (https://developers.google.com/identity/gsi/web/reference/js-reference)
declare global {
    interface Window {
        google?: {
            accounts: {
                id: {
                    initialize(options: { client_id: string; callback: (response: { credential: string }) => void }): void;
                    renderButton(parent: HTMLElement, options: { locale?: string }): void;
                };
            };
        };
    }
}

let initialized = false; // Google wants this done once per page, also when the button comes back later

/** Google's own "Sign in with Google" button. The password is typed at Google; we only get the signed token. */
export default function GoogleButton() {
    const container = useRef<HTMLDivElement>(null);
    const [failed, setFailed] = useState(false);

    const showButton = () => {
        if (!window.google || !container.current) return;
        const { id } = window.google.accounts;
        if (!initialized) id.initialize({ client_id: GOOGLE_CLIENT_ID, callback: ({ credential }) => signIn(credential) });
        initialized = true;
        // In English like the rest of the page; Google would choose by the visitor's location
        id.renderButton(container.current, { locale: 'en' });
    };

    return (
        <>
            <div ref={container} className="min-h-11" />
            {failed && (
                <p role="alert" className="text-sm text-red-700">
                    I couldn&apos;t load the Google sign-in.
                </p>
            )}
            <Script
                src="https://accounts.google.com/gsi/client?hl=en"
                onReady={showButton}
                onError={() => setFailed(true)}
            />
        </>
    );
}
