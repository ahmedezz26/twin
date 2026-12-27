'use client';

import { useState, useRef, useEffect, useEffectEvent, useLayoutEffect } from 'react';
import { Menu, RotateCcw, Send, Square, Bot, User } from 'lucide-react';
import Sidebar from '@/components/sidebar';
import StatusLine from '@/components/status-line';
import { pace, streamChat, wakeBackend } from '@/lib/chat-stream';
import {
    claimConversation,
    deleteConversation,
    listConversations,
    openConversation,
    type ConversationSummary,
} from '@/lib/conversations';
import { finishReopening, lastOpenChat, rememberOpenChat } from '@/lib/open-chat';
import { applySavedFold, setSidebarFolded } from '@/lib/sidebar-folded';
import { applySignIn, currentSignIn, SignInExpiredError, type SignIn } from '@/lib/sign-in';
import { useSignIn } from '@/lib/use-sign-in';

// How fast an answer is shown. Lower is slower; the model itself writes about 1000 characters per second
const CHARACTERS_PER_SECOND = 250;

const LIST_PROBLEM = "I couldn't load your chats.";

interface Message {
    id: string;
    role: 'user' | 'assistant';
    content: string;
    timestamp: Date;
    stoppedQuestion?: string; // the visitor pressed Stop: the question this incomplete answer belongs to
}

/** Only the time for today's messages, with the date for older ones */
function formatTime(timestamp: Date): string {
    const isToday = timestamp.toDateString() === new Date().toDateString();
    return isToday
        ? timestamp.toLocaleTimeString()
        : timestamp.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

/** Starts the chat afresh when someone signs out or another user signs in, so nobody sees the last user's messages */
export default function Twin() {
    const signIn = useSignIn();
    useLayoutEffect(applySignIn, [signIn]);
    const userId = signIn?.userId ?? null;
    const [lastUserId, setLastUserId] = useState(userId);
    const [chatKey, setChatKey] = useState(0);
    if (userId !== lastUserId) {
        setLastUserId(userId);
        // A visitor who signs in keeps the chat on the screen
        if (lastUserId) setChatKey(chatKey + 1);
    }
    return <Chat key={chatKey} signIn={signIn} />;
}

function Chat({ signIn }: { signIn: SignIn | null | undefined }) {
    const [messages, setMessages] = useState<Message[]>([]);
    const [input, setInput] = useState('');
    const [isLoading, setIsLoading] = useState(false);
    // Chosen here and not by the server: a first answer that is stopped halfway already belongs to a known chat
    const [sessionId, setSessionId] = useState<string>(() => crypto.randomUUID());
    const [conversations, setConversations] = useState<ConversationSummary[]>([]);
    const [isOpening, setIsOpening] = useState(false);
    const [historyProblem, setHistoryProblem] = useState('');
    const [showSidebar, setShowSidebar] = useState(false); // on a phone, where it covers the chat
    // The "working on it" lines; null once the answer itself is being written
    const [statusTexts, setStatusTexts] = useState<string[] | null>(null);
    const abortRef = useRef<AbortController | null>(null);
    const visitorChatRef = useRef<string | null>(null); // a chat without an owner, kept when its visitor signs in
    const isReopenedRef = useRef(false); // the chat from before a refresh is looked up only once
    const messagesEndRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);

    useEffect(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }, [messages, statusTexts]);

    useLayoutEffect(applySavedFold, []);

    // Opening the page wakes the server, while the visitor is still reading and typing
    useEffect(() => void wakeBackend(), []);

    // Leaving the page stops the answer too
    useEffect(() => () => abortRef.current?.abort(), []);

    const showHistoryProblem = (error: unknown, problem: string) => {
        if (error instanceof SignInExpiredError) return; // the page already asks to sign in again
        console.error('Error:', error);
        setHistoryProblem(problem);
    };

    const keepVisitorChat = async () => {
        // Signing in while the first answer is being written: not saved yet, so this runs again after the answer
        if (visitorChatRef.current && (await claimConversation(visitorChatRef.current))) visitorChatRef.current = null;
    };

    const refreshConversations = () => {
        const user = currentSignIn(); // not `signIn`: that one is old when an answer took a while
        if (!user || user.expired) return;
        keepVisitorChat()
            .then(listConversations)
            .then((list) => {
                setConversations(list);
                // Only its own problem: the one about a chat that can't be opened must stay readable
                setHistoryProblem((problem) => (problem === LIST_PROBLEM ? '' : problem));
            })
            .catch((error) => showHistoryProblem(error, LIST_PROBLEM));
    };
    useEffect(refreshConversations, [signIn?.token]);

    const startNewChat = () => {
        setMessages([]);
        setSessionId(crypto.randomUUID());
        setHistoryProblem('');
        setShowSidebar(false);
        inputRef.current?.focus();
    };

    const openChat = async (id: string, afterRefresh = false) => {
        setIsOpening(true);
        try {
            const saved = await openConversation(id);
            if (!saved) {
                // After a refresh this is normal: deleted in another tab, or the first answer was never finished
                if (afterRefresh) return rememberOpenChat(null);
                throw new Error('This chat no longer exists');
            }
            setMessages(
                saved.map((message) => ({
                    id: crypto.randomUUID(),
                    role: message.role,
                    content: message.content,
                    timestamp: new Date(message.timestamp),
                }))
            );
            setSessionId(id);
            setHistoryProblem('');
            setShowSidebar(false);
        } catch (error) {
            showHistoryProblem(error, "I couldn't open that chat.");
        } finally {
            setIsOpening(false);
            finishReopening();
        }
    };

    const hasMessages = messages.length > 0;
    const reopenChat = useEffectEvent((id: string) => void openChat(id, true));
    useEffect(() => {
        if (signIn === undefined) return; // not known yet
        if (!isReopenedRef.current) {
            isReopenedRef.current = true;
            const id = signIn && !signIn.expired ? lastOpenChat() : null;
            // eslint-disable-next-line react-hooks/set-state-in-effect -- the extra render shows "Opening your chat..."
            if (id) return reopenChat(id);
            finishReopening();
        }
        // An empty chat has nothing to come back to, and a visitor's chat can't be opened again
        rememberOpenChat(signIn && hasMessages ? sessionId : null);
    }, [signIn, sessionId, hasMessages]);

    const deleteChat = async (conversation: ConversationSummary) => {
        if (!window.confirm(`Delete "${conversation.title || 'Untitled chat'}"? This can't be undone.`)) return;
        try {
            await deleteConversation(conversation.id);
            setHistoryProblem('');
            if (conversation.id === sessionId) startNewChat();
            refreshConversations();
        } catch (error) {
            showHistoryProblem(error, "I couldn't delete that chat.");
        }
    };

    const sendMessage = () => {
        if (!input.trim() || isLoading || isOpening) return;

        const userMessage: Message = {
            id: crypto.randomUUID(),
            role: 'user',
            content: input,
            timestamp: new Date(),
        };

        setMessages(prev => [...prev, userMessage]);
        setInput('');
        void answerQuestion(input);
    };

    // Asks the stopped question again: its half answer goes away, the question stays where it is
    const regenerate = (stopped: Message) => {
        if (!stopped.stoppedQuestion || isLoading) return;
        setMessages(prev => prev.filter(m => m.id !== stopped.id));
        void answerQuestion(stopped.stoppedQuestion);
    };

    const answerQuestion = async (question: string) => {
        setIsLoading(true);
        setStatusTexts([]);
        setHistoryProblem('');

        if (!currentSignIn()) visitorChatRef.current = sessionId;
        const abort = new AbortController();
        abortRef.current = abort;
        const answerId = crypto.randomUUID();
        let answer = '';
        let finished = false;

        // The answer's bubble appears with its first words and is replaced by a longer one with every piece
        const showAnswer = (stoppedQuestion?: string) =>
            setMessages(prev => [
                ...prev.filter(m => m.id !== answerId),
                { id: answerId, role: 'assistant', content: answer, timestamp: new Date(), stoppedQuestion },
            ]);

        try {
            const events = streamChat(question, sessionId, messages.at(-1)?.stoppedQuestion, abort.signal);
            for await (const event of pace(events, CHARACTERS_PER_SECOND, abort.signal)) {
                if (event.type === 'status') {
                    setStatusTexts(event.texts);
                } else if (event.type === 'token') {
                    answer += event.text;
                    setStatusTexts(null);
                    showAnswer();
                } else if (event.type === 'done') {
                    finished = true;
                } else if (event.type === 'error') {
                    throw new Error(event.message);
                }
            }
            if (!finished) throw new Error('The connection closed before the answer was complete');
        } catch (error) {
            if (abort.signal.aborted) {
                showAnswer(question);
            } else {
                const mustSignIn = error instanceof SignInExpiredError;
                if (!mustSignIn) console.error('Error:', error);
                const errorMessage: Message = {
                    id: crypto.randomUUID(),
                    role: 'assistant',
                    content: mustSignIn
                        ? 'Your sign-in has expired. Please sign in again at the top of the page, then ask me once more.'
                        : answer
                          ? 'Sorry, I lost my train of thought halfway through. Please ask me again.'
                          : 'Sorry, I encountered an error. Please try again.',
                    timestamp: new Date(),
                };
                setMessages(prev => [...prev, errorMessage]);
            }
        } finally {
            setIsLoading(false);
            setStatusTexts(null);
            refreshConversations(); // a new chat appears, a continued one moves to the top
            // Refocus the input after message is sent
            setTimeout(() => {
                inputRef.current?.focus();
            }, 100);
        }
    };

    const handleKeyPress = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            sendMessage();
        }
    };

    // Check if avatar exists
    const [hasAvatar, setHasAvatar] = useState(false);
    useEffect(() => {
        // Check if avatar.png exists
        fetch('/avatar.png', { method: 'HEAD' })
            .then(res => setHasAvatar(res.ok))
            .catch(() => setHasAvatar(false));
    }, []);

    return (
        <div className="relative flex h-full overflow-hidden rounded-lg shadow-lg">
            <Sidebar
                conversations={conversations}
                currentId={sessionId}
                disabled={isLoading || isOpening}
                problem={historyProblem}
                visibleOnPhone={showSidebar}
                onNew={startNewChat}
                onOpen={openChat}
                onDelete={deleteChat}
                onFold={() => {
                    setShowSidebar(false);
                    // On a phone the button only closes the list; 768px is Tailwind's "md", like in the sidebar
                    if (window.matchMedia('(min-width: 768px)').matches) setSidebarFolded(true);
                }}
                onUnfold={() => setSidebarFolded(false)}
            />
            <div className="flex flex-col flex-1 min-w-0 h-full bg-gray-50">
                {/* Header */}
                <div className="flex items-center gap-3 bg-gradient-to-r from-slate-700 to-slate-800 text-white p-4">
                    {signIn && !signIn.expired && (
                        <button
                            onClick={() => setShowSidebar(true)}
                            aria-label="Show your chats"
                            className="md:hidden rounded-md focus:outline-none focus:ring-2 focus:ring-white"
                        >
                            <Menu className="w-6 h-6" />
                        </button>
                    )}
                    <h2 className="text-xl font-semibold flex items-center gap-2">
                        <Bot className="w-6 h-6" />
                        Ahmed Ezz&apos;s AI Digital Twin
                    </h2>
                </div>

                {/* Messages */}
                <div className="flex-1 overflow-y-auto p-4 space-y-4">
                    {!hasMessages && isOpening && (
                        <p role="status" className="text-center text-gray-500 mt-8">
                            Opening your chat...
                        </p>
                    )}
                    {!hasMessages && !isOpening && (
                        <div className="text-center text-gray-500 mt-8 reopening:invisible">
                            {hasAvatar ? (
                                <img 
                                    src="/avatar.png" 
                                    alt="Digital Twin Avatar" 
                                    className="w-20 h-20 rounded-full mx-auto mb-3 border-2 border-gray-300"
                                />
                            ) : (
                                <Bot className="w-12 h-12 mx-auto mb-3 text-gray-400" />
                            )}
                            <p>Hello! I&apos;m Ahmed Ezz&apos;s digital twin.</p>
                            <p className="text-sm mt-2">Ask me anything about my work and experience.</p>
                        </div>
                    )}

                    {messages.map((message) => (
                        <div
                            key={message.id}
                            className={`flex gap-3 ${
                                message.role === 'user' ? 'justify-end' : 'justify-start'
                            }`}
                        >
                            {message.role === 'assistant' && (
                                <div className="flex-shrink-0">
                                    {hasAvatar ? (
                                        <img 
                                            src="/avatar.png" 
                                            alt="Digital Twin Avatar" 
                                            className="w-8 h-8 rounded-full border border-slate-300"
                                        />
                                    ) : (
                                        <div className="w-8 h-8 bg-slate-700 rounded-full flex items-center justify-center">
                                            <Bot className="w-5 h-5 text-white" />
                                        </div>
                                    )}
                                </div>
                            )}

                            <div
                                className={`max-w-[70%] rounded-lg p-3 ${
                                    message.role === 'user'
                                        ? 'bg-slate-700 text-white'
                                        : 'bg-white border border-gray-200 text-gray-800'
                                }`}
                            >
                                {message.content ? (
                                    <p className="whitespace-pre-wrap">{message.content}</p>
                                ) : (
                                    <p className="text-sm italic text-gray-500">Stopped before I could answer.</p>
                                )}
                                <p
                                    className={`text-xs mt-1 ${
                                        message.role === 'user' ? 'text-slate-300' : 'text-gray-500'
                                    }`}
                                >
                                    {formatTime(message.timestamp)}
                                    {message.stoppedQuestion && message.content && ' · stopped'}
                                </p>
                                {message.stoppedQuestion && !isLoading && message.id === messages.at(-1)?.id && (
                                    <button
                                        onClick={() => regenerate(message)}
                                        className="mt-2 flex items-center gap-1.5 text-sm text-slate-700 border border-gray-300 rounded-md px-2.5 py-1 hover:bg-gray-100 focus:outline-none focus:ring-2 focus:ring-slate-600 transition-colors"
                                    >
                                        <RotateCcw className="w-3.5 h-3.5" />
                                        Regenerate
                                    </button>
                                )}
                            </div>

                            {message.role === 'user' && (
                                <div className="flex-shrink-0">
                                    <div className="w-8 h-8 bg-gray-600 rounded-full flex items-center justify-center">
                                        <User className="w-5 h-5 text-white" />
                                    </div>
                                </div>
                            )}
                        </div>
                    ))}

                    {statusTexts && (
                        <div className="flex gap-3 justify-start">
                            <div className="flex-shrink-0">
                                {hasAvatar ? (
                                    <img 
                                        src="/avatar.png" 
                                        alt="Digital Twin Avatar" 
                                        className="w-8 h-8 rounded-full border border-slate-300"
                                    />
                                ) : (
                                    <div className="w-8 h-8 bg-slate-700 rounded-full flex items-center justify-center">
                                        <Bot className="w-5 h-5 text-white" />
                                    </div>
                                )}
                            </div>
                            <div className="bg-white border border-gray-200 rounded-lg p-3">
                                {/* A new key restarts the rotation when new lines arrive (e.g. a tool runs) */}
                                <StatusLine key={statusTexts.join()} texts={statusTexts} />
                            </div>
                        </div>
                    )}

                    <div ref={messagesEndRef} />
                </div>

                {/* Input */}
                <div className="border-t border-gray-200 p-4 bg-white">
                    <div className="flex gap-2">
                        <input
                            ref={inputRef}
                            type="text"
                            value={input}
                            onChange={(e) => setInput(e.target.value)}
                            onKeyDown={handleKeyPress}
                            placeholder="Type your message..."
                            className="flex-1 px-4 py-2 border border-gray-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-slate-600 focus:border-transparent text-gray-800"
                            disabled={isLoading}
                            autoFocus
                        />
                        {isLoading ? (
                            <button
                                onClick={() => abortRef.current?.abort()}
                                aria-label="Stop the answer"
                                className="px-4 py-2 bg-slate-700 text-white rounded-lg hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-slate-600 transition-colors"
                            >
                                <Square className="w-5 h-5" fill="currentColor" />
                            </button>
                        ) : (
                            <button
                                onClick={sendMessage}
                                disabled={!input.trim()}
                                aria-label="Send"
                                className="px-4 py-2 bg-slate-700 text-white rounded-lg hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-slate-600 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
                            >
                                <Send className="w-5 h-5" />
                            </button>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
}
