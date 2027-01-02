// Asks whether this chat may be read. Shown before the first question and not under every chat, where a phone needs
// the space. Everything here must stay true: 30 days are CHAT_LIFETIME in backend/database.py, 25 days are MAX_AGE_DAYS
// in backend/trace_deletion.py, and the removed addresses and numbers are in backend/tracing.py.

export default function ReadingConsent({ ticked, onChange }: { ticked: boolean; onChange: (ticked: boolean) => void }) {
    return (
        <div className="mx-auto max-w-xl px-5 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 text-xs text-ink-soft reopening:hidden">
            <p className="text-center text-balance">
                Chats are saved for about 30 days. Questions the twin can&apos;t answer are sent to Ezz.
            </p>
            <label className="mx-auto mt-1 flex w-fit cursor-pointer items-start gap-2 py-2 transition-colors hover:text-ink">
                <input
                    type="checkbox"
                    checked={ticked}
                    onChange={(e) => onChange(e.target.checked)}
                    className="size-4 shrink-0 cursor-pointer accent-accent"
                />
                I agree that Ezz and an AI service may read this chat to improve the twin.
            </label>
            <details className="text-center">
                <summary className="mx-auto w-fit cursor-pointer py-1 font-medium text-accent">Details</summary>
                <ul className="mt-1 list-disc space-y-1 pl-4 text-left">
                    <li>
                        If you agree, this chat is also stored in Langfuse, a service for checking AI answers, on servers
                        in the EU. It is deleted there after 25 days.
                    </li>
                    <li>
                        Ezz reads it to find the twin&apos;s mistakes and fix them. An AI service (Claude by Anthropic)
                        helps with that.
                    </li>
                    <li>Email addresses and phone numbers are removed first, as far as they are recognised.</li>
                    <li>You can rate the answers with a thumb up or down. It is stored and deleted with the chat.</li>
                    <li>If you are signed in, you can delete it earlier: delete the chat in the sidebar.</li>
                    <li>If you don&apos;t agree, this chat isn&apos;t read, and the twin works the same.</li>
                </ul>
            </details>
        </div>
    );
}
