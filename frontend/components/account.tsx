'use client';

import GoogleButton from '@/components/google-button';
import { signOut } from '@/lib/sign-in';
import { useSignIn } from '@/lib/use-sign-in';

/** Top right of the page: the sign-in button, or who is signed in and how to sign out */
export default function Account() {
    const signIn = useSignIn();
    return (
        // Keeps its height while empty, so the page doesn't jump
        <div className="ml-auto flex min-h-11 flex-wrap items-center justify-end gap-x-3">
            {(signIn === null || signIn?.expired) && <GoogleButton />}
            {signIn && !signIn.expired && (
                <span title={signIn.name} className="max-w-28 truncate text-sm text-ink-soft sm:max-w-40">
                    {signIn.name}
                </span>
            )}
            {signIn && (
                <button
                    onClick={signOut}
                    className="h-10 rounded-full bg-panel px-4 text-sm font-medium transition-colors hover:bg-raised"
                >
                    Sign out
                </button>
            )}
            {signIn?.expired && (
                <p role="alert" className="w-full pb-1 text-right text-sm text-ink-soft">
                    Your sign-in has expired
                </p>
            )}
        </div>
    );
}
