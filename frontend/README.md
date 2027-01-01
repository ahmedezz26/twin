# The twin's page

The chat page of the [AI Digital Twin](../README.md): Next.js, React, Tailwind CSS and TypeScript. It's built into plain files (`output: "export"`), which CloudFront serves from S3. There is no server behind the page itself: everything else comes from the backend in `../backend`.

## Start it

With the backend, from the root of the repository:

```bash
./scripts/dev.sh
```

Only the page, on http://localhost:3000. It expects the backend on http://localhost:8000:

```bash
npm ci
npm run dev
```

`NEXT_PUBLIC_API_URL` is the backend's address. The deploy script writes it into `.env.production`.

## Where things are

| Path | What it does |
|---|---|
| `app/` | The page, its frame and the styles |
| `components/twin.tsx` | The chat. The other components are its parts: consent, thumbs, sidebar, account, portrait |
| `lib/chat-stream.ts` | Reads the streamed answer and paces the words |
| `lib/sign-in.ts` | Who is signed in; sends the token with every request |
| `lib/conversations.ts`, `lib/open-chat.ts` | The past chats, and the chat that comes back after a refresh |
| `lib/reading-consent.ts`, `lib/thumbs.ts` | Whether this chat may be read, and the thumbs on its answers |
| `scripts/add-csp.mjs` | Runs after every build and writes the Content Security Policy into the pages |

## Before a pull request

```bash
npm run lint
npm test
npm run build
```

A new script, API or image from another address is blocked by the Content Security Policy until it's listed in `scripts/add-csp.mjs`. This only shows in the built page, not in `npm run dev`.
