// Whether the sidebar is folded, remembered in this browser so it survives a refresh. Unfolded the first time.
//
// It's an attribute on <html> and not React state: the page is built in advance without knowing the setting, and
// React starts only after the page is first drawn, so with state the sidebar would briefly show unfolded.
// The CSS does the rest: see the `folded:` variant in globals.css.

const KEY = 'twin-sidebar';

/** Runs at the very top of the page, before anything is drawn. If the storage is blocked, it stays unfolded. */
export const APPLY_SAVED_FOLD = `try{document.documentElement.dataset.sidebar=localStorage.getItem('${KEY}')||''}catch{}`;

/** The same from React: in development, React clears the attribute once while it starts */
export function applySavedFold(): void {
    try {
        document.documentElement.dataset.sidebar = localStorage.getItem(KEY) || '';
    } catch {
        // Storage is blocked: stay unfolded
    }
}

export function setSidebarFolded(folded: boolean): void {
    const value = folded ? 'folded' : '';
    document.documentElement.dataset.sidebar = value;
    try {
        localStorage.setItem(KEY, value);
    } catch {
        // Storage is blocked: the button still works, it just isn't remembered
    }
}
