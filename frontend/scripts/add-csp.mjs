// Writes a Content Security Policy (CSP) into every built page: a list that tells the browser which code may run and
// where the page may send data. Code that someone manages to inject isn't on the list, so the browser refuses it.
//
// Runs as part of `npm run build`. The pages are files, without a server that could send a fresh nonce with each of
// them. So our inline scripts (Next.js writes some into every page) are listed by their hash, which changes with every
// build. For the same reason the policy is in the page and not in a header: page and hashes can never get out of step.
// The one rule a page can't contain, frame-ancestors, is sent by CloudFront (terraform/main.tf).

import { createHash } from 'node:crypto';
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import nextEnv from '@next/env';

const GOOGLE = 'https://accounts.google.com/gsi'; // https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid

const CHARSET = '<meta charSet="utf-8"/>';

export function addCsp(html, apiUrl) {
    if (html.includes('http-equiv="Content-Security-Policy"')) throw new Error('The page already has a policy');
    const start = html.indexOf(CHARSET) + CHARSET.length;
    if (start < CHARSET.length) throw new Error('The page has no charset, after which the policy belongs');
    if (html.slice(0, start).includes('<script')) throw new Error('There is a script before the policy');

    const hashes = [];
    for (const [, attributes, code] of html.matchAll(/<script\b([^>]*)>(.*?)<\/script>/gs)) {
        if (/\ssrc=/.test(attributes)) continue;
        hashes.push(`'sha256-${createHash('sha256').update(code).digest('base64')}'`);
    }
    const withoutScripts = html.replace(/<script\b[^>]*>.*?<\/script>/gs, '');
    const handler = withoutScripts.match(/<[^>]*\s(on[a-z]+)=/i);
    if (handler) throw new Error(`The policy would block this inline event handler: ${handler[1]}`);

    const policy = [
        "default-src 'self'",
        ["script-src 'self'", ...new Set(hashes), `${GOOGLE}/client`].join(' '),
        // Inline styles are allowed: Next.js's "not found" page uses them, and they can't run code
        `style-src 'self' 'unsafe-inline' ${GOOGLE}/style`,
        "img-src 'self' data:", // Google's button draws its logo from a data: address, which can't send anything out
        `connect-src 'self' ${new URL(apiUrl).origin} ${GOOGLE}/`,
        `frame-src ${GOOGLE}/`,
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
    ].join('; ');
    return `${html.slice(0, start)}<meta http-equiv="Content-Security-Policy" content="${policy}"/>${html.slice(start)}`;
}

if (import.meta.main) {
    const root = join(import.meta.dirname, '..');
    nextEnv.loadEnvConfig(root, false, { info() {}, error: console.error }); // the same .env files as `next build`
    const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'; // as in lib/sign-in.ts

    const out = join(root, 'out');
    const pages = readdirSync(out, { recursive: true }).filter((name) => name.endsWith('.html'));
    if (!pages.length) throw new Error(`No pages in ${out}`);
    for (const name of pages) writeFileSync(join(out, name), addCsp(readFileSync(join(out, name), 'utf8'), apiUrl));
    console.log(`Content Security Policy added to ${pages.length} pages; they may talk to ${new URL(apiUrl).origin}`);
}
