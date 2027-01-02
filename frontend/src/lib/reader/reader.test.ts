import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { readerRank, readHref } from '$api/reader';
import { clock } from './audio';
import { placeNumber } from './keeper.svelte';
import { labelComicPages } from './foliate';
import { excerpt, lastBeside, pageTint, sanitizePdf } from './pdf';
import { chooseStart, otherPlace, pageLabelText, placeName, readLocal, savedAgo, setReader, startNote, writeLocal, type LocalPosition } from './position';
import { bookCSS, defaultSettings, FONTS, rendererAttributes, sanitize, scaleBookResource, scaleStylesheet } from './settings';

const local = (synced: boolean): LocalPosition => ({ cfi: 'epubcfi(/6/4!/2)', fraction: 0.1, t: 1, synced });

describe('chooseStart', () => {
	it('prefers a local place the server never took', () => {
		expect(chooseStart({ source: 'web', cfi: 'epubcfi(/6/8!/2)' }, local(false), true)).toEqual({ lastLocation: 'epubcfi(/6/4!/2)' });
	});
	it('takes a place another device saved after an unsynced local one', () => {
		const kobo = { source: 'kobo' as const, fraction: 0.6, at: '2026-12-24T10:00:00+00:00' };
		const before = { ...local(false), t: Date.parse('2026-12-20T10:00:00Z') };
		expect(chooseStart(kobo, before, true)).toEqual({ fraction: 0.6 });
		const after = { ...local(false), t: Date.parse('2026-12-24T11:00:00Z') };
		expect(chooseStart(kobo, after, true)).toEqual({ lastLocation: 'epubcfi(/6/4!/2)' });
	});
	it('takes the server place over a synced local one', () => {
		expect(chooseStart({ source: 'koreader', cfi: 'epubcfi(/6/8!/2)' }, local(true), true)).toEqual({ lastLocation: 'epubcfi(/6/8!/2)' });
	});
	it('opens at a percentage when only that is known', () => {
		expect(chooseStart({ source: 'kobo', fraction: 0.42 }, null, true)).toEqual({ fraction: 0.42 });
		expect(chooseStart({ source: 'kobo', fraction: 1 }, null, true)).toEqual({ fraction: 0.999 });
	});
	it('keeps to this browser when it cannot save', () => {
		expect(chooseStart({ source: 'none' }, local(true), false)).toEqual({ lastLocation: 'epubcfi(/6/4!/2)' });
	});
	it('starts at the text when nothing is known', () => {
		expect(chooseStart({ source: 'none' }, null, true)).toEqual({ showTextStart: true });
	});
});

describe('places kept in this browser', () => {
	const kept = new Map<string, string>();
	beforeEach(() => {
		kept.clear();
		vi.stubGlobal('localStorage', { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) });
	});
	afterEach(() => {
		setReader(null);
		vi.unstubAllGlobals();
	});
	it('belong to one account', () => {
		setReader(1);
		writeLocal(3, 'EPUB', local(true));
		expect(readLocal(3, 'EPUB')).toEqual(local(true));
		setReader(2);
		expect(readLocal(3, 'EPUB')).toBeNull();
	});
});

describe('two pages side by side', () => {
	it('end on the last page', () => {
		const plain = { spread: true, cover: false };
		const cover = { spread: true, cover: true };
		expect([1, 2, 3, 4].map((n) => lastBeside(n, 4, plain))).toEqual([2, 2, 4, 4]);
		expect([1, 2, 3, 4].map((n) => lastBeside(n, 4, cover))).toEqual([1, 3, 3, 4]);
		expect(lastBeside(3, 4, { spread: false, cover: true })).toBe(3);
	});
});

describe('startNote', () => {
	it('names the device the place came from', () => {
		const start = { source: 'kobo' as const, fraction: 0.3 };
		expect(startNote(start, chooseStart(start, null, true))).toMatch(/Kobo/);
		const ko = { source: 'koreader' as const, cfi: 'epubcfi(/6/2!/4)' };
		expect(startNote(ko, chooseStart(ko, null, true))).toMatch(/KOReader/);
	});
	it('says nothing for the browser’s own place', () => {
		const start = { source: 'koreader' as const, cfi: 'epubcfi(/6/2!/4)' };
		expect(startNote(start, chooseStart(start, local(false), true))).toBeNull();
		expect(startNote({ source: 'web', cfi: 'x' }, { lastLocation: 'x' })).toBeNull();
	});
});

describe('device names', () => {
	it('uses the name the app sent, with KOReader as the fallback', () => {
		expect(placeName({ source: 'koreader', device: 'Readest (Android)' })).toBe('Readest (Android)');
		expect(placeName({ source: 'koreader', device: '  ' })).toBe('KOReader');
		expect(placeName({ source: 'koreader' })).toBe('KOReader');
		expect(placeName({ source: 'kobo' })).toBe('your Kobo');
		expect(placeName({ source: 'web' })).toBe('this browser');
		expect(placeName({ source: 'web', device: 'Readest' })).toBe('Readest');
	});
	it('names the app in the opening note', () => {
		const start = { source: 'koreader' as const, cfi: 'epubcfi(/6/2!/4)', device: 'Readest (Android)' };
		expect(startNote(start, chooseStart(start, null, true))).toBe('Opened where you left off in Readest (Android)');
	});
});

describe('otherPlace', () => {
	const cfi = 'epubcfi(/6/20!/4)';
	const web = { source: 'web' as const, cfi: 'epubcfi(/6/2!/4)', percentage: 0.14 };
	it('offers a place more than 1% away', () => {
		const start = { source: 'koreader' as const, cfi, percentage: 17.6, device: 'Readest (Android)', others: [web] };
		expect(otherPlace(start, chooseStart(start, null, true))).toEqual(web);
	});
	it('stays quiet when the places are close', () => {
		const start = { source: 'koreader' as const, cfi, percentage: 0.5, others: [web] };
		expect(otherPlace(start, chooseStart(start, null, true))).toBeNull();
	});
	it('offers a place whose distance is unknown', () => {
		const other = { source: 'web' as const, cfi: 'epubcfi(/6/2!/4)' };
		const start = { source: 'kobo' as const, fraction: 0.4, others: [other] };
		expect(otherPlace(start, chooseStart(start, null, true))).toEqual(other);
	});
	it('uses this browser’s own copy to measure its place', () => {
		const other = { source: 'web' as const, cfi: 'epubcfi(/6/2!/4)' };
		const start = { source: 'koreader' as const, cfi, percentage: 40, others: [other] };
		const near: LocalPosition = { cfi: other.cfi, fraction: 0.399, t: 1, synced: true };
		expect(otherPlace(start, chooseStart(start, near, true), near)).toBeNull();
	});
	it('offers nothing when the book opened at an unsynced local place', () => {
		const start = { source: 'koreader' as const, cfi, percentage: 40, others: [web] };
		const unsynced: LocalPosition = { cfi: 'epubcfi(/6/8!/4)', fraction: 0.1, t: 1, synced: false };
		expect(otherPlace(start, chooseStart(start, unsynced, true), unsynced)).toBeNull();
	});
});

describe('savedAgo', () => {
	it('says how long ago in words', () => {
		const now = Date.parse('2026-12-13T20:00:00Z');
		expect(savedAgo('2026-12-13T18:00:00Z', now)).toMatch(/2 hours ago/);
		expect(savedAgo('2026-12-13T19:59:50Z', now)).toBe('just now');
		expect(savedAgo(null, now)).toBe('');
	});
});

describe('settings', () => {
	it('follows the app theme by default', () => {
		expect(defaultSettings('dark').theme).toBe('night');
		expect(defaultSettings('light').theme).toBe('paper');
	});
	it('drops unknown values and clamps numbers', () => {
		const s = sanitize({ theme: 'neon', font: 'comic', fontSize: 900, lineHeight: 'x', margin: -3, columns: '1', flow: 'scrolled', justify: 'yes' });
		expect(s).toMatchObject({ theme: 'night', font: 'publisher', fontSize: 200, lineHeight: 1.5, margin: 0, columns: 1, flow: 'scrolled', justify: true });
		expect(sanitize(null)).toEqual(defaultSettings());
	});
	it('accepts Chinese system font stacks', () => {
		for (const font of ['songti', 'heiti', 'kaiti'] as const) {
			expect(sanitize({ font }).font).toBe(font);
			expect(FONTS[font].label).toBeTruthy();
			expect(FONTS[font].family).toBeTruthy();
			const css = bookCSS({ ...defaultSettings(), font });
			expect(css).toContain(`font-family: ${FONTS[font].family} !important;`);
			expect(css).not.toContain('@font-face');
		}
	});
	it('maps to renderer attributes', () => {
		expect(rendererAttributes({ ...defaultSettings(), margin: 2, columns: 1 })).toMatchObject({
			'max-column-count': '1',
			margin: '24px',
			gap: '2%'
		});
	});
	it('writes the page colours and loads Literata only when chosen', () => {
		const css = bookCSS({ ...defaultSettings(), theme: 'sepia' }, { normal: '/n.woff2', italic: '/i.woff2' });
		expect(css).toContain('background: #f1e5c9');
		expect(css).not.toContain('@font-face');
		const lit = bookCSS({ ...defaultSettings(), font: 'literata' }, { normal: '/n.woff2', italic: '/i.woff2' });
		expect(lit).toMatch(/@font-face \{ font-family: 'CWA Literata'.*n\.woff2/);
		expect(lit).toContain("font-family: 'CWA Literata'");
	});
});

describe('readHref', () => {
	it('sends every format to the web app', () => {
		for (const f of ['EPUB', 'KEPUB', 'CBR', 'PDF', 'TXT', 'M4B'])
			expect(readHref(7, { format: f }, '/cwa')).toBe(`/cwa/read/7?format=${f.toLowerCase()}`);
	});
	it('ranks the formats, best first', () => {
		const sorted = ['M4B', 'PDF', 'CBZ', 'mobi', 'TXT', 'DOCX', 'AZW3', 'EPUB'].sort((a, b) => readerRank(a) - readerRank(b));
		expect(sorted).toEqual(['EPUB', 'AZW3', 'mobi', 'CBZ', 'PDF', 'TXT', 'M4B', 'DOCX']);
	});
});

describe('audio places', () => {
	it('reads page and time places apart', () => {
		expect(placeNumber('page:12', 'page')).toBe(12);
		expect(placeNumber('time:73.5', 'time')).toBe(73.5);
		expect(placeNumber('page:12', 'time')).toBe(null);
		expect(placeNumber('epubcfi(/6/4)', 'page')).toBe(null);
	});
	it('writes the clock', () => {
		expect([0, 65, 3725].map(clock)).toEqual(['0:00', '1:05', '1:02:05']);
	});
});

describe('locate (KOReader highlights in the text)', async () => {
	const { locate } = await import('./marks');
	it('finds text across nodes with loose whitespace', () => {
		const texts = ['I must not ', 'fear.\n  Fear is', ' the mind-killer.'];
		expect(locate(texts, 'fear.  Fear is the')).toEqual({ start: { node: 1, offset: 0 }, end: { node: 2, offset: 4 } });
	});
	it('misses what is not there', () => {
		expect(locate(['nothing here'], 'something')).toBeNull();
		expect(locate(['x'], '   ')).toBeNull();
	});
	it('matches a long passage by its ends when the middle differs', () => {
		const a = 'a'.repeat(70);
		const z = 'z'.repeat(70);
		const texts = [`before ${a} middle-from-the-book ${z} after`];
		const found = locate(texts, `${a} middle tidied by koreader ${z}`);
		expect(found?.start).toEqual({ node: 0, offset: 7 });
		expect(found?.end.offset).toBe(texts[0].length - ' after'.length);
	});
});

describe('keep screen awake (#1093)', () => {
	it('is on by default and survives saving', () => {
		expect(defaultSettings().keepAwake).toBe(true);
		expect(sanitize({ keepAwake: false }).keepAwake).toBe(false);
		expect(sanitize({ keepAwake: 'yes' }).keepAwake).toBe(true);
		expect(sanitize({}).keepAwake).toBe(true);
	});
});

describe('labelComicPages', () => {
	it('names comic pages by number, keeping the same items', () => {
		const toc = [{ label: 'p01.jpg', href: 'p01.jpg' }, { label: 'p02.jpg', href: 'p02.jpg' }];
		const first = toc[0];
		labelComicPages(toc);
		expect(toc.map((t) => t.label)).toEqual(['Page 1', 'Page 2']);
		expect(toc[0]).toBe(first);
		expect(() => labelComicPages(undefined)).not.toThrow();
	});
});

describe('fixed font sizes follow the Text size setting', () => {
	const scale = 'var(--cwa-font-scale, 1)';

	it('scales keyword, point, pixel and rem sizes', () => {
		// The Lord of the Rings (HMH EPUB): every paragraph is `font-size: small`.
		expect(scaleStylesheet('p{display: block;font-size: small;margin-top: 0em;}')).toBe(
			`p{display: block;font-size: calc(13px * ${scale});margin-top: 0em;}`
		);
		expect(scaleStylesheet('h1.book-title{font-size: 21pt}')).toBe(`h1.book-title{font-size: calc(28px * ${scale})}`);
		expect(scaleStylesheet('.a { font-size:14px !important; }')).toBe(`.a { font-size:calc(14px * ${scale}) !important; }`);
		expect(scaleStylesheet('.b{font-size:1.6rem}')).toBe(`.b{font-size:calc(1.6rem * ${scale})}`);
		expect(scaleStylesheet('@media (min-width: 1px) { p { font-size: large } }')).toContain(`calc(18px * ${scale})`);
	});

	it('leaves relative sizes, other properties and the root alone', () => {
		const kept = 'p{font-size:1.2em} .x{font-size:90%} .y{font-size:larger} .z{font-size-adjust:0.5}';
		expect(scaleStylesheet(kept)).toBe(kept);
		const root = 'html { font-size: 12px } :root, .r { font-size: 62.5% }';
		expect(scaleStylesheet(root)).toBe(root);
	});

	it('rewrites style blocks and style attributes in pages, not text', () => {
		const page =
			'<html><head><style>p { font-size: 10pt }</style></head>' +
			'<body><p style="font-size: small; color: red">font-size: small</p></body></html>';
		const out = scaleBookResource(page, 'application/xhtml+xml') as string;
		expect(out).toContain(`<style>p { font-size: calc(13.333px * ${scale}) }</style>`);
		expect(out).toContain(`style="font-size: calc(13px * ${scale}); color: red"`);
		expect(out).toContain('>font-size: small</p>');
	});

	it('passes images and other resources through', () => {
		const blob = { size: 1 };
		expect(scaleBookResource(blob, 'image/jpeg')).toBe(blob);
		expect(scaleBookResource('font-size: small', 'text/plain')).toBe('font-size: small');
	});

	it('sets the scale from the setting', () => {
		expect(bookCSS({ ...defaultSettings(), fontSize: 170 })).toContain('--cwa-font-scale: 1.7;');
	});
});

describe("book's own styles setting", () => {
	it('defaults to on and keeps a saved choice', () => {
		expect(defaultSettings().bookStyles).toBe(true);
		expect(sanitize({ bookStyles: false }).bookStyles).toBe(false);
		expect(sanitize({ bookStyles: 'no' }).bookStyles).toBe(true);
	});
});

describe('pageLabelText', () => {
	it('drops the braces Gutenberg books put round page numbers', () => {
		expect(pageLabelText('{185}')).toBe('185');
		expect(pageLabelText('[xii]')).toBe('xii');
		expect(pageLabelText(' ( 7 ) ')).toBe('7');
	});
	it('leaves plain labels alone and empties as none', () => {
		expect(pageLabelText('185')).toBe('185');
		expect(pageLabelText('{a} and {b}')).toBe('{a} and {b}');
		expect(pageLabelText('  ')).toBeNull();
		expect(pageLabelText(undefined)).toBeNull();
	});
});

describe('PDF', () => {
	it('drops unknown settings', () => {
		expect(sanitizePdf(null)).toEqual({ page: 'original', fit: 'auto', flow: 'scrolled', spread: false, cover: true });
		expect(sanitizePdf({ page: 'toString', fit: '3', flow: 'paginated', spread: 'yes', cover: false })).toEqual({
			page: 'original',
			fit: 'auto',
			flow: 'paginated',
			spread: false,
			cover: false
		});
	});
	it('cuts a match out of its text, with line ends as spaces', () => {
		const raw = 'She lit thelantern andlooked at the map';
		expect(excerpt(raw, [11, 22], 11, 7)).toEqual({ pre: 'She lit the ', match: 'lantern', post: ' and looked at the map' });
	});
	it('keeps whole words at the ends of a long text', () => {
		const e = excerpt('word '.repeat(40) + 'here ' + 'word '.repeat(40), [], 200, 4);
		expect(e.match).toBe('here');
		expect(e.pre).toMatch(/^…(word )+$/);
		expect(e.post).toMatch(/^( word)+…$/);
	});
	it('maps black to the ink and white to the ground', () => {
		expect(pageTint('black')).toEqual(['0.784 0.000', '0.784 0.000', '0.784 0.000']);
	});
});
