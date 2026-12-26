import { PanelLeftClose, PanelLeftOpen, Plus, Trash2 } from 'lucide-react';
import type { ConversationSummary } from '@/lib/conversations';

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
            {visibleOnPhone && (
                <button
                    onClick={onFold}
                    aria-label="Close the chat list"
                    className="absolute inset-0 z-10 bg-black/40 md:hidden"
                />
            )}
            {/* Folded, on larger screens: only a narrow strip with the unfold button is left */}
            <div className="hidden md:folded:block flex-shrink-0 p-3 bg-gray-100 border-r border-gray-200">
                <button
                    onClick={onUnfold}
                    aria-label="Unfold the chat list"
                    title="Show your chats"
                    className="p-2 rounded-lg text-gray-600 hover:text-gray-900 hover:bg-gray-200 focus:outline-none focus:ring-2 focus:ring-slate-600 transition-colors"
                >
                    <PanelLeftOpen className="w-5 h-5" />
                </button>
            </div>
            <nav
                aria-label="Your chats"
                className={`${visibleOnPhone ? 'flex' : 'hidden'} md:flex md:folded:hidden absolute inset-y-0 left-0 z-20 md:static w-64 flex-shrink-0 flex-col bg-gray-100 border-r border-gray-200`}
            >
                <div className="flex items-center gap-2 p-3">
                    <button
                        onClick={onNew}
                        disabled={disabled}
                        className="flex-1 flex items-center gap-2 px-3 py-2 rounded-lg bg-slate-700 text-white hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-slate-600 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                    >
                        <Plus className="w-4 h-4" />
                        New chat
                    </button>
                    <button
                        onClick={onFold}
                        aria-label="Fold the chat list"
                        title="Hide your chats"
                        className="p-2 rounded-lg text-gray-600 hover:text-gray-900 hover:bg-gray-200 focus:outline-none focus:ring-2 focus:ring-slate-600 transition-colors"
                    >
                        <PanelLeftClose className="w-5 h-5" />
                    </button>
                </div>

                <h3 className="px-4 pb-1 text-xs font-semibold text-gray-600">Your chats</h3>
                {problem && (
                    <p role="alert" className="px-4 py-1 text-sm text-red-700">
                        {problem}
                    </p>
                )}
                {conversations.length === 0 && !problem && (
                    <p className="px-4 py-1 text-sm text-gray-500">Your chats will appear here.</p>
                )}

                <ul className="flex-1 overflow-y-auto px-2 pb-3 space-y-0.5">
                    {conversations.map((conversation) => {
                        const title = conversation.title || 'Untitled chat';
                        const isCurrent = conversation.id === currentId;
                        return (
                            <li
                                key={conversation.id}
                                className={`group flex items-center rounded-lg ${
                                    isCurrent ? 'bg-slate-300' : 'hover:bg-gray-200'
                                }`}
                            >
                                <button
                                    onClick={() => onOpen(conversation.id)}
                                    disabled={disabled}
                                    aria-current={isCurrent ? 'true' : undefined}
                                    title={title}
                                    className="flex-1 min-w-0 truncate px-3 py-2 text-left text-sm text-gray-800 rounded-lg focus:outline-none focus:ring-2 focus:ring-slate-600 disabled:cursor-not-allowed"
                                >
                                    {title}
                                </button>
                                {/* Appears on hover or keyboard focus; always visible on touch screens, which can't hover */}
                                <button
                                    onClick={() => onDelete(conversation)}
                                    disabled={disabled}
                                    aria-label={`Delete "${title}"`}
                                    className="p-2 text-gray-600 hover:text-red-700 rounded-lg md:opacity-0 md:group-hover:opacity-100 focus:opacity-100 focus:outline-none focus:ring-2 focus:ring-slate-600 disabled:cursor-not-allowed transition-opacity"
                                >
                                    <Trash2 className="w-4 h-4" />
                                </button>
                            </li>
                        );
                    })}
                </ul>
            </nav>
        </div>
    );
}
