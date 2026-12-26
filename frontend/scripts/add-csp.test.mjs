// Run with `npm test`
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { test } from 'node:test';
import { addCsp } from './add-csp.mjs';

const API = 'https://api.example/dev';
const page = (scripts) => `<!DOCTYPE html><html><head><meta charSet="utf-8"/>${scripts}</head><body></body></html>`;
const hash = (code) => `'sha256-${createHash('sha256').update(code).digest('base64')}'`;

/** The rules in the page, as { 'script-src': ["'self'", ...], ... } */
function rules(html) {
    const [, content] = html.match(/<meta http-equiv="Content-Security-Policy" content="([^"]*)"\/>/);
    return Object.fromEntries(content.split('; ').map((rule) => [rule.split(' ')[0], rule.split(' ').slice(1)]));
}

test('our own inline scripts are listed by their hash, exactly as they are written', () => {
    const html = addCsp(page('<script>one()</script><script id="x">two("é");\n</script>'), API);
    const allowed = rules(html)['script-src'];
    assert.ok(allowed.includes(hash('one()')));
    assert.ok(allowed.includes(hash('two("é");\n')));
    assert.equal(allowed.filter((source) => source.startsWith("'sha256-")).length, 2);
});

test('a script file needs no hash: it is allowed by its address', () => {
    const html = addCsp(page('<script src="/_next/a.js" async=""></script>'), API);
    assert.deepEqual(rules(html)['script-src'], ["'self'", 'https://accounts.google.com/gsi/client']);
});

test('no other inline code can run', () => {
    const allowed = rules(addCsp(page('<script>one()</script>'), API));
    for (const keyword of ["'unsafe-inline'", "'unsafe-eval'", "'unsafe-hashes'", '*', 'https:', 'data:']) {
        assert.ok(!allowed['script-src'].includes(keyword), keyword);
    }
});

test('data can only go to our site, our API and Google', () => {
    const allowed = rules(addCsp(page(''), API));
    assert.deepEqual(allowed['connect-src'], ["'self'", 'https://api.example', 'https://accounts.google.com/gsi/']);
    assert.deepEqual(allowed['img-src'], ["'self'", 'data:']); // an address of an image can carry data out, too
    assert.deepEqual(allowed['default-src'], ["'self'"]); // everything not named
    assert.deepEqual(allowed['form-action'], ["'none'"]);
    assert.deepEqual(allowed['base-uri'], ["'none'"]);
});

test('the rules come before the first script, and after the charset', () => {
    const html = addCsp(page('<script>one()</script>'), API);
    assert.ok(html.indexOf('charSet') < html.indexOf('Content-Security-Policy'));
    assert.ok(html.indexOf('Content-Security-Policy') < html.indexOf('<script'));
});

test('the build stops instead of publishing a page that is not protected or would break', () => {
    const early = '<html><head><script>early()</script><meta charSet="utf-8"/></head></html>';
    assert.throws(() => addCsp(early, API), /before/); // a script that the rules would come too late for
    assert.throws(() => addCsp('<html><head></head></html>', API), /charset/);
    assert.throws(() => addCsp(page('<img src="x" onerror="run()">'), API), /onerror/); // would be blocked
    assert.throws(() => addCsp(addCsp(page(''), API), API), /already/);
    assert.throws(() => addCsp(page(''), 'not an address'));
});
