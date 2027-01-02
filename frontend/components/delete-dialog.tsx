'use client';

import { useEffect, useRef } from 'react';

interface DeleteDialogProps {
    title: string;
    onCancel: () => void;
    onDelete: () => void;
}

/** Asks before a chat is deleted. The browser keeps the keyboard inside it, and Escape closes it. */
export default function DeleteDialog({ title, onCancel, onDelete }: DeleteDialogProps) {
    const dialog = useRef<HTMLDialogElement>(null);
    useEffect(() => dialog.current?.showModal(), []);

    return (
        <dialog
            ref={dialog}
            onClose={onCancel}
            aria-labelledby="delete-title"
            className="m-auto w-80 max-w-[calc(100vw-2rem)] rounded-3xl bg-ground p-6 text-ink shadow-2xl ring-1 ring-line backdrop:bg-black/40 backdrop:backdrop-blur-xs"
        >
            <h2 id="delete-title" className="text-lg font-semibold tracking-tight">
                Delete this chat?
            </h2>
            <p className="mt-1.5 text-sm text-ink-soft wrap-anywhere">
                “<bdi>{title}</bdi>” can&apos;t be restored afterwards.
            </p>
            <div className="mt-6 flex gap-2.5">
                <button
                    autoFocus
                    onClick={() => dialog.current?.close()}
                    className="h-11 flex-1 rounded-full bg-panel font-medium transition-colors hover:bg-raised"
                >
                    Cancel
                </button>
                <button
                    onClick={onDelete}
                    className="h-11 flex-1 rounded-full bg-[#b3261e] font-medium text-white transition-colors hover:bg-[#8f1e18]"
                >
                    Delete
                </button>
            </div>
        </dialog>
    );
}
