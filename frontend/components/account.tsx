'use client';

import { LogOut } from 'lucide-react';
import GoogleButton from '@/components/google-button';
import { signOut } from '@/lib/sign-in';
import { useSignIn } from '@/lib/use-sign-in';

/** Top right of the page: the sign-in button, or who is signed in and how to sign out */
export default function Account() {
    const signIn = useSignIn();
    return (
        // In the corner next to the title; a row above it where the screen is too narrow for both.
        // The row keeps its height while empty, so the page doesn't jump
        <div className="flex flex-wrap items-center justify-end gap-3 min-h-11 mb-4 xl:mb-0 xl:max-w-80 xl:absolute xl:top-4 xl:right-6">
            {(signIn === null || signIn?.expired) && <GoogleButton />}
            {signIn && !signIn.expired && (
                <span title={signIn.name} className="max-w-40 truncate text-sm text-gray-800">
                    {signIn.name}
                </span>
            )}
            {signIn && (
                <button
                    onClick={signOut}
                    className="flex items-center gap-2 px-3 py-2 rounded-lg text-sm text-gray-800 bg-white border border-gray-300 hover:bg-gray-100 focus:outline-none focus:ring-2 focus:ring-slate-600 transition-colors"
                >
                    <LogOut className="w-4 h-4" />
                    Sign out
                </button>
            )}
            {signIn?.expired && (
                <p role="alert" className="w-full text-right text-sm text-gray-700">
                    Your sign-in has expired
                </p>
            )}
        </div>
    );
}
