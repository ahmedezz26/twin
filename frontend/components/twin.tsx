'use client';

import { Fragment, useState, useRef, useEffect, useEffectEvent, useLayoutEffect } from 'react';
import { ArrowDown, ArrowUp, PanelLeft, RotateCcw, Square, SquarePen } from 'lucide-react';
import Account from '@/components/account';
import DeleteDialog from '@/components/delete-dialog';
import MessageText from '@/components/message-text';
import Portrait from '@/components/portrait';
import { RadarField } from '@/components/radar';
import ReadingConsent from '@/components/reading-consent';
import Sidebar, { ICON_BUTTON } from '@/components/sidebar';
import StatusLine from '@/components/status-line';
import Thumbs from '@/components/thumbs';
import { pace, streamChat, wakeBackend } from '@/lib/chat-stream';
import {
    claimConversation,
    deleteConversation,
    listConversations,
    openConversation,
    type ConversationSummary,
} from '@/lib/conversations';
import { morph } from '@/lib/morph';
import { finishReopening, lastOpenChat, rememberOpenChat } from '@/lib/open-chat';
import { agreeFor, isAgreed, lastTick, rememberTick } from '@/lib/reading-consent';
import { applySavedFold, setSidebarFolded } from '@/lib/sidebar-folded';
import { applySignIn, currentSignIn, SignInExpiredError, type SignIn } from '@/lib/sign-in';
import { useSignIn } from '@/lib/use-sign-in';

// How fast an answer is shown. Lower is slower; the model itself writes about 1000 characters per second
const CHARACTERS_PER_SECOND = 250;

const LIST_PROBLEM = "I couldn't load your chats.";

// For visitors who don't know where to start. The twin must know the answers: they come from backend/data
const SUGGESTIONS = ['What do you do at work?', 'Which AI projects have you built?', 'How can I get in touch?'];

const PAUSE = 30 * 60 * 1000; // after this long without a message, the chat shows the time again

interface Message {
    id: string;
    role: 'user' | 'assistant';
    content: string;
    timestamp: Date;
    stoppedQuestion?: string; // the visitor pressed Stop: the question this incomplete answer belongs to
    ratingTicket?: string; // this answer can get a thumb up or down
}

/** Only the time for today's messages, with the date for older ones */
function formatTime(timestamp: Date): string {
    const isToday = timestamp.toDateString() === new Date().toDateString();
    return isToday
        ? timestamp.toLocaleTimeString(undefined, { timeStyle: 'short' })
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
    const [toDelete, setToDelete] = useState<ConversationSummary | null>(null);
    const [mayRead, setMayRead] = useState(false); // the box for the next new chat; lib/reading-consent.ts has the rest
    const [isFollowing, setIsFollowing] = useState(true); // stays at the newest words until the visitor scrolls up
    const lastScrollTop = useRef(0);
    const pageRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLTextAreaElement>(null);

    useEffect(() => {
        const page = pageRef.current;
        if (page && isFollowing && messages.length > 0) page.scrollTop = page.scrollHeight;
    }, [messages, statusTexts, isFollowing]);

    const handleScroll = ({ currentTarget: page }: React.UIEvent<HTMLDivElement>) => {
        const distance = page.scrollHeight - page.scrollTop - page.clientHeight;
        if (page.scrollTop < lastScrollTop.current) {
            if (distance > 1) setIsFollowing(false);
        } else if (distance < 64) {
            setIsFollowing(true);
        }
        lastScrollTop.current = page.scrollTop;
    };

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

    const startNewChat = async () => {
        await morph(() => {
            setMessages([]);
            setSessionId(crypto.randomUUID());
            setHistoryProblem('');
            setShowSidebar(false);
        });
        inputRef.current?.focus();
    };

    const hasMessages = messages.length > 0;

    const openChat = async (id: string, afterRefresh = false) => {
        if (hasMessages || afterRefresh) setIsOpening(true);
        else await morph(() => setIsOpening(true)); // from the greeting into the chat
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
            setIsFollowing(true);
            setHistoryProblem('');
            setShowSidebar(false);
        } catch (error) {
            showHistoryProblem(error, "I couldn't open that chat.");
        } finally {
            setIsOpening(false);
            finishReopening();
        }
    };

    const reopenChat = useEffectEvent((id: string) => void openChat(id, true));
    useEffect(() => {
        if (signIn === undefined) return; // not known yet
        if (!isReopenedRef.current) {
            isReopenedRef.current = true;
            // Only known in the browser, like the chat below
            setMayRead(lastTick(signIn?.userId ?? null));
            const id = signIn && !signIn.expired ? lastOpenChat() : null;
            // eslint-disable-next-line react-hooks/set-state-in-effect -- the extra render shows "Opening your chat..."
            if (id) return reopenChat(id);
            finishReopening();
        }
        // An empty chat has nothing to come back to, and a visitor's chat can't be opened again
        rememberOpenChat(signIn && hasMessages ? sessionId : null);
    }, [signIn, sessionId, hasMessages]);

    const deleteChat = async (conversation: ConversationSummary) => {
        setToDelete(null);
        try {
            await deleteConversation(conversation.id);
            setHistoryProblem('');
            if (conversation.id === sessionId) void startNewChat();
            refreshConversations();
        } catch (error) {
            showHistoryProblem(error, "I couldn't delete that chat.");
        }
    };

    const sendMessage = async (question = input) => {
        if (!question.trim() || isLoading || isOpening) return;

        const userMessage: Message = {
            id: crypto.randomUUID(),
            role: 'user',
            content: question,
            timestamp: new Date(),
        };

        setIsLoading(true); // now, and not after the movement below: a second Enter must not send it twice
        setIsFollowing(true);
        if (question === input) setInput('');
        // A phone's keyboard would cover the answer
        if (window.matchMedia('(pointer: coarse)').matches) inputRef.current?.blur();

        // One choice per chat, made before its first question: later ones are sent together with everything before them
        if (!hasMessages) agreeFor(mayRead ? sessionId : null);

        const showQuestion = () => setMessages(prev => [...prev, userMessage]);
        if (hasMessages) showQuestion();
        else await morph(showQuestion);
        void answerQuestion(question);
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
            const events = streamChat(
                {
                    message: question,
                    sessionId,
                    stoppedQuestion: messages.at(-1)?.stoppedQuestion,
                    allowReading: isAgreed(sessionId),
                },
                abort.signal
            );
            for await (const event of pace(events, CHARACTERS_PER_SECOND, abort.signal)) {
                if (event.type === 'status') {
                    setStatusTexts(event.texts);
                } else if (event.type === 'token') {
                    answer += event.text;
                    setStatusTexts(null);
                    showAnswer();
                } else if (event.type === 'done') {
                    finished = true;
                    const ratingTicket = event.rating_ticket ?? undefined;
                    setMessages(prev => prev.map(m => (m.id === answerId ? { ...m, ratingTicket } : m)));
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
            // Ready for the next question, except on a phone, where the keyboard would cover the answer
            setTimeout(() => {
                if (window.matchMedia('(pointer: fine)').matches) inputRef.current?.focus();
            }, 100);
        }
    };

    const handleKeyPress = (e: React.KeyboardEvent) => {
        // Enter also confirms a word in e.g. a Japanese keyboard: that must not send
        if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void sendMessage();
        }
    };

    const isGreeting = !hasMessages && !isOpening;

    return (
        <div className="relative flex h-dvh overflow-hidden">
            <Sidebar
                conversations={conversations}
                currentId={sessionId}
                disabled={isLoading || isOpening}
                problem={historyProblem}
                visibleOnPhone={showSidebar}
                onNew={startNewChat}
                onOpen={openChat}
                onDelete={setToDelete}
                onFold={() => {
                    setShowSidebar(false);
                    // On a phone the button only closes the list; 768px is Tailwind's "md", like in the sidebar
                    if (window.matchMedia('(min-width: 768px)').matches) setSidebarFolded(true);
                }}
                onUnfold={() => setSidebarFolded(false)}
            />
            <div ref={pageRef} onScroll={handleScroll} className="flex min-w-0 flex-1 flex-col overflow-y-auto">
                {/* The chat scrolls underneath it. Folded, the sidebar's buttons are at its left end */}
                <header className="sticky top-0 z-10 flex flex-wrap items-center gap-x-3 bg-ground/80 px-3 py-2.5 backdrop-blur-xl backdrop-saturate-150 md:px-5 md:signed-in:folded:pl-26">
                    {signIn && !signIn.expired && (
                        <button
                            onClick={() => setShowSidebar(true)}
                            aria-label="Show your chats"
                            className={`${ICON_BUTTON} -mr-2 md:hidden`}
                        >
                            <PanelLeft className="size-5" />
                        </button>
                    )}
                    {!isGreeting && (
                        <>
                            <Portrait className="size-9" />
                            <h1 className="sr-only font-semibold tracking-tight sm:not-sr-only">
                                Ahmed Ezz&apos;s digital twin
                            </h1>
                        </>
                    )}
                    {hasMessages && (
                        // On larger screens, signed-in users have this button in the sidebar
                        <button
                            onClick={startNewChat}
                            disabled={isLoading || isOpening}
                            aria-label="New chat"
                            title="New chat"
                            className={`${ICON_BUTTON} -ml-1 md:signed-in:hidden`}
                        >
                            <SquarePen className="size-5" />
                        </button>
                    )}
                    <Account />
                </header>

                {isGreeting ? (
                    <>
                        <div className="hidden flex-1 md:block reopening:hidden" />
                        <section className="flex flex-1 flex-col items-center justify-center px-5 pb-8 text-center md:flex-none md:pb-10 reopening:invisible md:reopening:flex-1">
                            {/* No room for it above a phone's open keyboard */}
                            <div className="relative [@media(max-height:30rem)]:hidden">
                                <RadarField />
                                <Portrait className="size-36 [@media(max-height:44rem)]:size-24" />
                            </div>
                            <h1 className="mt-9 text-[min(2.25rem,7.6vw)] [@media(max-height:30rem)]:mt-0 leading-[1.12] font-semibold tracking-[-0.025em] text-balance md:text-5xl md:leading-[1.08]">
                                Hello! I&apos;m <span className="whitespace-nowrap">Ahmed Ezz&apos;s digital twin.</span>
                            </h1>
                            <p className="mt-4 text-lg text-ink-soft text-balance md:text-xl">
                                Ask me anything about my work and experience.
                            </p>
                        </section>
                    </>
                ) : (
                    <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-7 px-5 pb-10 pt-6">
                        {!hasMessages && (
                            <p role="status" className="mt-8 text-center text-ink-soft">
                                Opening your chat...
                            </p>
                        )}
                        {messages.map((message, i) => (
                            <Fragment key={message.id}>
                                {(i === 0 || +message.timestamp - +messages[i - 1].timestamp > PAUSE) && (
                                    <time
                                        dateTime={message.timestamp.toISOString()}
                                        className="text-center text-xs text-ink-soft"
                                    >
                                        {formatTime(message.timestamp)}
                                    </time>
                                )}
                                {/* dir="auto": the first letter decides, so Arabic runs from right to left */}
                                {message.role === 'user' ? (
                                    <div className="max-w-[85%] self-end rounded-3xl rounded-br-lg bg-bubble px-4.5 py-2.5 text-white md:max-w-[75%]">
                                        <p
                                            dir="auto"
                                            className="text-[1.0625rem] leading-normal whitespace-pre-wrap wrap-anywhere"
                                        >
                                            {message.content}
                                        </p>
                                    </div>
                                ) : (
                                    <div className="max-w-[65ch] self-start">
                                        {message.content && (
                                            <p
                                                dir="auto"
                                                className="text-[1.0625rem] leading-relaxed whitespace-pre-wrap wrap-anywhere"
                                            >
                                                <MessageText text={message.content} />
                                            </p>
                                        )}
                                        {message.stoppedQuestion && (
                                            <p className={`text-sm text-ink-soft ${message.content ? 'mt-2' : ''}`}>
                                                {message.content ? 'Stopped' : 'Stopped before I could answer.'}
                                            </p>
                                        )}
                                        {message.ratingTicket && <Thumbs ticket={message.ratingTicket} />}
                                        {message.stoppedQuestion && !isLoading && message.id === messages.at(-1)?.id && (
                                            <button
                                                onClick={() => regenerate(message)}
                                                className="mt-3 flex h-10 items-center gap-2 rounded-full bg-panel px-4 text-sm font-medium transition-colors hover:bg-raised"
                                            >
                                                <RotateCcw className="size-4" />
                                                Regenerate
                                            </button>
                                        )}
                                    </div>
                                )}
                            </Fragment>
                        ))}
                        {/* A new key restarts the rotation when new lines arrive (e.g. a tool runs) */}
                        {statusTexts && <StatusLine key={statusTexts.join()} texts={statusTexts} />}
                    </div>
                )}

                <div
                    className={`morph-composer z-10 px-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-px md:px-5 ${
                        isGreeting ? '' : 'sticky bottom-0 bg-ground'
                    }`}
                >
                    {/* The text fades out before it reaches the question field */}
                    {hasMessages && (
                        <div className="pointer-events-none absolute inset-x-0 bottom-full h-8 bg-linear-to-t from-ground" />
                    )}
                    {hasMessages && !isFollowing && (
                        <button
                            onClick={() => setIsFollowing(true)}
                            aria-label="Go to the newest message"
                            className="absolute -top-13 left-1/2 grid size-10 -translate-x-1/2 place-items-center rounded-full bg-ground text-ink-soft shadow-lg ring-1 ring-line transition-colors hover:text-ink"
                        >
                            <ArrowDown className="size-5" />
                        </button>
                    )}
                    <div className="mx-auto flex max-w-3xl items-end rounded-[1.75rem] bg-panel p-1.5 ring-1 ring-line transition-shadow focus-within:ring-accent">
                        <textarea
                            ref={inputRef}
                            rows={1}
                            dir="auto"
                            value={input}
                            onChange={(e) => setInput(e.target.value)}
                            onKeyDown={handleKeyPress}
                            aria-label="Your question"
                            placeholder="Type your question"
                            className="field-sizing-content max-h-48 min-w-0 flex-1 resize-none px-4 py-2 text-[1.0625rem] leading-7 outline-none placeholder:text-ink-soft"
                            autoFocus
                        />
                        {isLoading ? (
                            <button
                                onClick={() => abortRef.current?.abort()}
                                aria-label="Stop the answer"
                                className="grid size-11 shrink-0 place-items-center rounded-full bg-ink text-ground transition-opacity hover:opacity-80"
                            >
                                <Square className="size-4" fill="currentColor" />
                            </button>
                        ) : (
                            <button
                                onClick={() => void sendMessage()}
                                disabled={!input.trim() || isOpening}
                                aria-label="Send"
                                className="grid size-11 shrink-0 place-items-center rounded-full bg-bubble text-white transition-colors hover:bg-bubble-strong disabled:bg-raised disabled:text-ink-soft"
                            >
                                <ArrowUp className="size-5" strokeWidth={2.5} />
                            </button>
                        )}
                    </div>
                </div>

                {isGreeting && (
                    <div className="mx-auto w-full max-w-3xl px-3 pb-2 pt-1 md:flex-[1.3] md:pt-3 reopening:hidden">
                        <ul className="flex flex-wrap justify-center gap-2">
                            {SUGGESTIONS.map((question) => (
                                <li key={question}>
                                    <button
                                        onClick={() => void sendMessage(question)}
                                        className="min-h-10 rounded-full px-4 py-2 text-sm font-medium text-accent ring-1 ring-line transition-colors hover:bg-panel"
                                    >
                                        {question}
                                    </button>
                                </li>
                            ))}
                        </ul>
                    </div>
                )}
                {isGreeting && (
                    <ReadingConsent
                        ticked={mayRead}
                        onChange={(ticked) => {
                            setMayRead(ticked);
                            rememberTick(ticked, signIn?.userId ?? null);
                        }}
                    />
                )}
            </div>
            {toDelete && (
                <DeleteDialog
                    title={toDelete.title || 'Untitled chat'}
                    onCancel={() => setToDelete(null)}
                    onDelete={() => void deleteChat(toDelete)}
                />
            )}
        </div>
    );
}
