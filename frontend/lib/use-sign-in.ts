'use client';

import { useSyncExternalStore } from 'react';
import { currentSignIn, subscribe, type SignIn } from '@/lib/sign-in';

/** Who is signed in; undefined while the page is built, which happens in advance and without knowing who opens it */
export function useSignIn(): SignIn | null | undefined {
    return useSyncExternalStore(subscribe, currentSignIn, () => undefined);
}
