'use client';

import { useState, useRef, useEffect } from 'react';
import { RotateCcw, Send, Square, Bot, User } from 'lucide-react';
import StatusLine from '@/components/status-line';
import { pace, streamChat, wakeBackend } from '@/lib/chat-stream';

// How fast an answer is shown. Lower is slower; the model itself writes about 1000 characters per second
const CHARACTERS_PER_SECOND = 250;

interface Message {
    id: string;
    role: 'user' | 'assistant';
    content: string;
    timestamp: Date;
    stoppedQuestion?: string; // the visitor pressed Stop: the question this incomplete answer belongs to
}

export default function Twin() {
    const [messages, setMessages] = useState<Message[]>([]);
    const [input, setInput] = useState('');
    const [isLoading, setIsLoading] = useState(false);
    const [sessionId, setSessionId] = useState<string>('');
    // The "working on it" lines; null once the answer itself is being written
    const [statusTexts, setStatusTexts] = useState<string[] | null>(null);
    const abortRef = useRef<AbortController | null>(null);
    const messagesEndRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<HTMLInputElement>(null);

    useEffect(() => {
        messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }, [messages, statusTexts]);

    // Opening the page wakes the server, while the visitor is still reading and typing
    useEffect(() => void wakeBackend(), []);

    // Leaving the page stops the answer too
    useEffect(() => () => abortRef.current?.abort(), []);

    const sendMessage = () => {
        if (!input.trim() || isLoading) return;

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
                    setSessionId(event.session_id);
                } else if (event.type === 'error') {
                    throw new Error(event.message);
                }
            }
            if (!finished) throw new Error('The connection closed before the answer was complete');
        } catch (error) {
            if (abort.signal.aborted) {
                showAnswer(question);
            } else {
                console.error('Error:', error);
                const errorMessage: Message = {
                    id: crypto.randomUUID(),
                    role: 'assistant',
                    content: answer
                        ? 'Sorry, I lost my train of thought halfway through. Please ask me again.'
                        : 'Sorry, I encountered an error. Please try again.',
                    timestamp: new Date(),
                };
                setMessages(prev => [...prev, errorMessage]);
            }
        } finally {
            setIsLoading(false);
            setStatusTexts(null);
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
        <div className="flex flex-col h-full bg-gray-50 rounded-lg shadow-lg">
            {/* Header */}
            <div className="bg-gradient-to-r from-slate-700 to-slate-800 text-white p-4 rounded-t-lg">
                <h2 className="text-xl font-semibold flex items-center gap-2">
                    <Bot className="w-6 h-6" />
                    Ahmed Ezz&apos;s AI Digital Twin
                </h2>
            </div>

            {/* Messages */}
            <div className="flex-1 overflow-y-auto p-4 space-y-4">
                {messages.length === 0 && (
                    <div className="text-center text-gray-500 mt-8">
                        {hasAvatar ? (
                            <img 
                                src="/avatar.png" 
                                alt="Digital Twin Avatar" 
                                className="w-20 h-20 rounded-full mx-auto mb-3 border-2 border-gray-300"
                            />
                        ) : (
                            <Bot className="w-12 h-12 mx-auto mb-3 text-gray-400" />
                        )}
                        <p>Hello! I&apos;m your Digital Twin.</p>
                        <p className="text-sm mt-2">Ask me anything about AI deployment!</p>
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
                                {message.timestamp.toLocaleTimeString()}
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
            <div className="border-t border-gray-200 p-4 bg-white rounded-b-lg">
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
    );
}
