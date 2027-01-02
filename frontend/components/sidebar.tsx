import { PanelLeft, SquarePen, Trash2 } from 'lucide-react';
import { groupByAge, type ConversationSummary } from '@/lib/conversations';

interface SidebarProps {
    conversations: ConversationSummary[];
    currentId: string;
    disabled: boolean; // while an answer is being written or a chat is loading
    problem: string; // shown when the list, opening or deleting failed
    visibleOnPhone: boolean;
    onNew: () => void;
    onOpen: (id: string) => void;
    onDelete: (conversation: ConversationSummary) => void;
    onFold: () => void;
    onUnfold: () => void;
}

export const ICON_BUTTON =
    'grid size-10 shrink-0 place-items-center rounded-full text-ink-soft transition-colors hover:bg-raised hover:text-ink disabled:opacity-40 disabled:hover:bg-transparent';

/**
 * The signed-in user's past chats on the left, newest first. Nobody else sees it.
 * On a phone it slides over the chat instead of taking its space.
 */
export default function Sidebar({
    conversations,
    currentId,
    disabled,
    problem,
    visibleOnPhone,
    onNew,
    onOpen,
    onDelete,
    onFold,
    onUnfold,
}: SidebarProps) {
    return (
        <div className="hidden signed-in:contents">
            <button
                onClick={onFold}
                tabIndex={-1}
                aria-label="Close the chat list"
                className={`absolute inset-0 z-20 bg-black/40 transition-[opacity,visibility] duration-300 md:hidden ${
                    visibleOnPhone ? '' : 'invisible opacity-0'
                }`}
            />
            {/* Folded, on larger screens. The first button is exactly where the fold button was */}
            <div className="absolute left-3 top-3 z-20 hidden md:folded:flex">
                <button onClick={onUnfold} aria-label="Unfold the chat list" title="Show your chats" className={ICON_BUTTON}>
                    <PanelLeft className="size-5" />
                </button>
                <button onClick={onNew} disabled={disabled} aria-label="New chat" title="New chat" className={ICON_BUTTON}>
                    <SquarePen className="size-5" />
                </button>
            </div>
            <nav
                aria-label="Your chats"
                onKeyDown={(e) => {
                    if (e.key === 'Escape' && visibleOnPhone) onFold();
                }}
                className={`absolute inset-y-0 left-0 z-30 flex w-72 shrink-0 flex-col bg-panel transition-[translate,margin,visibility] duration-300 ease-settle md:visible md:static md:w-64 md:translate-x-0 md:folded:invisible md:folded:-ml-64 ${
                    visibleOnPhone ? '' : 'invisible -translate-x-full'
                }`}
            >
                <div className="p-3">
                    <button onClick={onFold} aria-label="Fold the chat list" title="Hide your chats" className={ICON_BUTTON}>
                        <PanelLeft className="size-5" />
                    </button>
                </div>
                <div className="px-3">
                    <button
                        onClick={onNew}
                        disabled={disabled}
                        className="flex h-10 w-full items-center gap-2.5 rounded-xl px-3 text-sm font-medium transition-colors hover:bg-raised disabled:opacity-40"
                    >
                        <SquarePen className="size-4 text-accent" />
                        New chat
                    </button>
                </div>

                {problem && (
                    <p role="alert" className="px-6 pt-3 text-sm text-danger">
                        {problem}
                    </p>
                )}
                {conversations.length === 0 && !problem && (
                    <p className="px-6 pt-3 text-sm text-ink-soft">Your chats will appear here.</p>
                )}

                <div className="flex-1 overflow-y-auto px-3 pb-4">
                    {groupByAge(conversations).map(({ label, chats }) => (
                        <section key={label} className="pt-5">
                            <h2 className="px-3 pb-1.5 text-xs font-medium text-ink-soft">{label}</h2>
                            <ul className="space-y-0.5">
                                {chats.map((conversation) => {
                                    const title = conversation.title || 'Untitled chat';
                                    const isCurrent = conversation.id === currentId;
                                    return (
                                        <li
                                            key={conversation.id}
                                            className={`group relative rounded-xl transition-colors ${
                                                isCurrent ? 'bg-raised' : 'hover:bg-raised/60'
                                            }`}
                                        >
                                            <button
                                                onClick={() => onOpen(conversation.id)}
                                                disabled={disabled}
                                                aria-current={isCurrent ? 'true' : undefined}
                                                title={title}
                                                dir="auto"
                                                className="block w-full truncate rounded-xl px-3 py-2.5 text-left text-sm group-focus-within:pr-10 group-hover:pr-10 pointer-coarse:pr-10"
                                            >
                                                {title}
                                            </button>
                                            {/* Appears on hover or keyboard focus; always visible on touch screens, which can't hover */}
                                            <button
                                                onClick={() => onDelete(conversation)}
                                                disabled={disabled}
                                                aria-label={`Delete "${title}"`}
                                                className="absolute right-1 top-1 grid size-8 shrink-0 place-items-center rounded-lg text-ink-soft transition-[opacity,color] hover:text-danger focus-visible:opacity-100 pointer-fine:opacity-0 pointer-fine:group-hover:opacity-100 pointer-fine:focus-visible:opacity-100"
                                            >
                                                <Trash2 className="size-4" />
                                            </button>
                                        </li>
                                    );
                                })}
                            </ul>
                        </section>
                    ))}
                </div>
            </nav>
        </div>
    );
}
