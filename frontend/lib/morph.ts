import { flushSync } from 'react-dom';

/**
 * Makes a change to the page as one movement: elements with a `view-transition-name` (globals.css) travel to their new
 * place. Where the browser can't, or the visitor asked for less motion, the change simply happens.
 */
export async function morph(change: () => void): Promise<void> {
    if (!document.startViewTransition || window.matchMedia('(prefers-reduced-motion: reduce)').matches) return change();
    const transition = document.startViewTransition(() => flushSync(change));
    transition.ready.catch(() => {}); // The movement was skipped, e.g. in a hidden tab. The change itself still happens
    await transition.updateCallbackDone;
}
