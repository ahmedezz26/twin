import assert from 'node:assert/strict';
import { test } from 'node:test';
import { splitLinks } from './links.ts';

const links = (text) => splitLinks(text).filter((part) => part.href).map((part) => part.href);

test('text without a link stays one piece', () => {
    assert.deepEqual(splitLinks('I work at Valeo.'), [{ text: 'I work at Valeo.' }]);
});

test('a link is separated from the text around it', () => {
    assert.deepEqual(splitLinks('Code: https://github.com/a/b and more'), [
        { text: 'Code: ' },
        { text: 'github.com/a/b', href: 'https://github.com/a/b' },
        { text: ' and more' },
    ]);
});

test('punctuation after a link is not part of it', () => {
    for (const end of ['.', ',', '!', '?', ':', ')', ').', '؟', '،', '"'])
        assert.deepEqual(links(`(see https://example.com/x${end}`), ['https://example.com/x'], end);
});

test('a bracket that belongs to the address stays', () => {
    assert.deepEqual(links('https://example.com/a_(b)'), ['https://example.com/a_(b)']);
});

test('several links, also over several lines', () => {
    assert.deepEqual(links('- https://a.com/1\n- https://b.com/2'), ['https://a.com/1', 'https://b.com/2']);
});

test('a long address is shown short but leads to the full one', () => {
    const url = 'https://worldwide.espacenet.com/patent/search/family/099139635/publication/DE1?q=pn%3DDE1';
    const [link] = splitLinks(url);
    assert.equal(link.href, url);
    assert.ok(link.text.length <= 48 && link.text.startsWith('worldwide.espacenet.com/') && link.text.endsWith('…'));
});

test('only http and https become links, and half an address does not', () => {
    for (const text of ['javascript:alert(1)', 'data:text/html,x', 'https://', 'http', 'ftp://a.com'])
        assert.deepEqual(links(text), [], text);
});

test('the shown text starts with the real host, not with a fake one before an @', () => {
    assert.equal(splitLinks('https://github.com@evil.example/x')[0].text, 'evil.example/x');
});
