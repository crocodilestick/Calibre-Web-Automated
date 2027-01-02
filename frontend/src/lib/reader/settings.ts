// Reader preferences: kept per browser, applied to foliate's renderer and, as a
// stylesheet, to the book's own pages.
import literataNormal from '@fontsource-variable/literata/files/literata-latin-opsz-normal.woff2?url';
import literataItalic from '@fontsource-variable/literata/files/literata-latin-opsz-italic.woff2?url';

export type ReaderTheme = 'night' | 'paper' | 'sepia' | 'black';
export type ReaderFont = 'publisher' | 'literata' | 'serif' | 'sans' | 'songti' | 'heiti' | 'kaiti';

export interface ReaderSettings {
	theme: ReaderTheme;
	font: ReaderFont;
	/** Percent of the book's own size. */
	fontSize: number;
	lineHeight: number;
	/** 0 to 15; sets both the page margin and the column gap. */
	margin: number;
	flow: 'paginated' | 'scrolled';
	columns: 1 | 2;
	justify: boolean;
	hyphenate: boolean;
	/** Use the book's own stylesheets and style attributes. Off: only the reader's styles. */
	bookStyles: boolean;
	/** Keep the screen from dimming or sleeping while the reader is open (Screen Wake Lock). */
	keepAwake: boolean;
}

/** Page colours. Night and Paper are Night Shelf's own ground and ink. */
export const THEMES: Record<ReaderTheme, { label: string; bg: string; fg: string; link: string; dark: boolean }> = {
	night: { label: 'Night', bg: '#0e1a17', fg: '#e6dcc4', link: '#e0b04a', dark: true },
	paper: { label: 'Paper', bg: '#f7f2e7', fg: '#13241f', link: '#8a5f12', dark: false },
	sepia: { label: 'Sepia', bg: '#f1e5c9', fg: '#433422', link: '#7a4b12', dark: false },
	black: { label: 'Black', bg: '#000000', fg: '#c8c8c8', link: '#e0b04a', dark: true }
};

/** The Night page takes the user's night palette ground (Profile > Appearance). */
export function setNightGround(bg: string) {
	THEMES.night.bg = bg;
}

const LIGHT_CHROME =
	'--cwa-surface:#fbf7ee;--cwa-surface-2:#efe7d6;--cwa-surface-3:#e2d8c2;--cwa-line:#d6caaf;--cwa-muted:#4d5d55;--cwa-subtle:#66756d;--cwa-accent:#8a5f12;--cwa-accent-hover:#6f4c0e;--cwa-accent-fg:#fbf6ea;--cwa-accent-soft:#eadcb6;--cwa-wood:#8a6440;--cwa-wood-lip:#a87f57;color-scheme:light;';
const BLACK_CHROME = '--cwa-surface:#0d0d0d;--cwa-surface-2:#161616;--cwa-surface-3:#202020;--cwa-line:#2a2a2a;';

/** Style for .reader: its bars take the page's colours, so they never glare against the text. */
export function chromeColors(theme: ReaderTheme): string {
	const t = THEMES[theme];
	return `--cwa-bg:${t.bg};--cwa-fg:${t.fg};${t.dark ? (theme === 'black' ? BLACK_CHROME : '') : LIGHT_CHROME}`;
}

export const FONTS: Record<ReaderFont, { label: string; family: string | null }> = {
	publisher: { label: 'Publisher', family: null },
	literata: { label: 'Literata', family: "'CWA Literata', Georgia, serif" },
	serif: { label: 'Serif', family: 'Georgia, ui-serif, serif' },
	sans: { label: 'Sans', family: 'ui-sans-serif, system-ui, sans-serif' },
	songti: { label: '宋体', family: '"Songti SC", "STSong", "SimSun", "Noto Serif CJK SC", "Source Han Serif SC", serif' },
	heiti: { label: '黑体', family: '"PingFang SC", "Heiti SC", "STHeiti", "Microsoft YaHei", "Noto Sans CJK SC", "Source Han Sans SC", sans-serif' },
	kaiti: { label: '楷体', family: '"Kaiti SC", "STKaiti", "KaiTi", "楷体", "TW-Kai", serif' }
};

export const LIMITS = {
	fontSize: { min: 70, max: 200, step: 5 },
	lineHeight: { min: 1, max: 2.2, step: 0.1 },
	margin: { min: 0, max: 15, step: 1 }
} as const;

const KEY = 'cwa.reader.settings';

export function defaultSettings(appTheme: 'dark' | 'light' = 'dark'): ReaderSettings {
	return {
		theme: appTheme === 'light' ? 'paper' : 'night',
		font: 'publisher',
		fontSize: 100,
		lineHeight: 1.5,
		margin: 6,
		flow: 'paginated',
		columns: 2,
		justify: true,
		hyphenate: true,
		bookStyles: true,
		keepAwake: true
	};
}

const clamp = (v: unknown, { min, max }: { min: number; max: number }, d: number) =>
	typeof v === 'number' && Number.isFinite(v) ? Math.min(Math.max(v, min), max) : d;

/** Saved settings over the defaults; anything unknown or out of range falls back. */
export function sanitize(raw: unknown, appTheme: 'dark' | 'light' = 'dark'): ReaderSettings {
	const d = defaultSettings(appTheme);
	if (!raw || typeof raw !== 'object') return d;
	const r = raw as Record<string, unknown>;
	return {
		theme: typeof r.theme === 'string' && r.theme in THEMES ? (r.theme as ReaderTheme) : d.theme,
		font: typeof r.font === 'string' && r.font in FONTS ? (r.font as ReaderFont) : d.font,
		fontSize: clamp(r.fontSize, LIMITS.fontSize, d.fontSize),
		lineHeight: clamp(r.lineHeight, LIMITS.lineHeight, d.lineHeight),
		margin: clamp(r.margin, LIMITS.margin, d.margin),
		flow: r.flow === 'scrolled' ? 'scrolled' : 'paginated',
		columns: r.columns === 1 || r.columns === '1' ? 1 : 2,
		justify: typeof r.justify === 'boolean' ? r.justify : d.justify,
		hyphenate: typeof r.hyphenate === 'boolean' ? r.hyphenate : d.hyphenate,
		bookStyles: typeof r.bookStyles === 'boolean' ? r.bookStyles : d.bookStyles,
		keepAwake: typeof r.keepAwake === 'boolean' ? r.keepAwake : d.keepAwake
	};
}

export function loadSettings(appTheme: 'dark' | 'light' = 'dark'): ReaderSettings {
	try {
		return sanitize(JSON.parse(localStorage.getItem(KEY) ?? 'null'), appTheme);
	} catch {
		return defaultSettings(appTheme);
	}
}

export function saveSettings(s: ReaderSettings) {
	try {
		localStorage.setItem(KEY, JSON.stringify(s));
	} catch {
		// Private mode: the settings last for this page only.
	}
}

/** Renderer attributes foliate's paginator reads. */
export function rendererAttributes(s: ReaderSettings): Record<string, string> {
	return {
		flow: s.flow,
		'max-column-count': String(s.columns),
		margin: `${Math.max(s.margin * 4, 24)}px`,
		gap: `${s.margin}%`,
		'max-inline-size': '720px'
	};
}

/** The stylesheet injected into every page of the book. */
export function bookCSS(s: ReaderSettings, fontUrls = { normal: literataNormal, italic: literataItalic }, accent = ''): string {
	const t = THEMES[s.theme];
	const family = FONTS[s.font].family;
	const hyphens = s.hyphenate ? 'auto' : 'manual';
	return `
	@namespace epub "http://www.idpf.org/2007/ops";
	${
		s.font === 'literata'
			? `@font-face { font-family: 'CWA Literata'; font-style: normal; font-weight: 200 900; src: url(${new URL(fontUrls.normal, globalThis.location?.href ?? 'http://localhost/').href}) format('woff2'); }
	@font-face { font-family: 'CWA Literata'; font-style: italic; font-weight: 200 900; src: url(${new URL(fontUrls.italic, globalThis.location?.href ?? 'http://localhost/').href}) format('woff2'); }`
			: ''
	}
	:root { --cwa-font-scale: ${s.fontSize / 100}; }
	::selection { background: color-mix(in srgb, ${accent || t.link} 35%, transparent); }
	/* Set on touch screens, where the reader selects words itself (touch-select.ts). */
	.cwa-touch, .cwa-touch * { -webkit-user-select: none !important; user-select: none !important; -webkit-touch-callout: none !important; }
	html { color-scheme: ${t.dark ? 'dark' : 'light'}; }
	html, body { background: ${t.bg} !important; color: ${t.fg} !important; }
	body { font-size: ${s.fontSize}% !important; }
	${family ? `body, p, div, span, li, blockquote, dd, td { font-family: ${family} !important; }` : ''}
	p, li, blockquote, dd {
		line-height: ${s.lineHeight} !important;
		text-align: ${s.justify ? 'justify' : 'start'};
		-webkit-hyphens: ${hyphens};
		hyphens: ${hyphens};
		widows: 2; orphans: 2;
	}
	[align="left"] { text-align: left; } [align="right"] { text-align: right; }
	[align="center"] { text-align: center; } [align="justify"] { text-align: justify; }
	a:link, a:visited { color: ${t.link} !important; }
	pre { white-space: pre-wrap !important; }
	img, svg, video { max-width: 100%; height: auto; }
	${t.dark ? 'img { filter: brightness(.9); }' : ''}
	aside[epub|type~="footnote"], aside[epub|type~="endnote"],
	aside[epub|type~="note"], aside[epub|type~="rearnote"] { display: none; }`;
}


// Font sizes a book fixes in absolute terms (keywords such as `small`, px, pt) or
// against the root (rem) ignore the size set on <body>, so the Text size slider
// would not move them. They are rewritten as the same size times
// --cwa-font-scale, which bookCSS sets from the slider.
const KEYWORD_PX: Record<string, number> = {
	'xx-small': 9,
	'x-small': 10,
	small: 13,
	medium: 16,
	large: 18,
	'x-large': 24,
	'xx-large': 32,
	'xxx-large': 48
};
const UNIT_PX: Record<string, number> = { px: 1, pt: 4 / 3, pc: 16, in: 96, cm: 96 / 2.54, mm: 96 / 25.4 };
const SCALE = 'var(--cwa-font-scale, 1)';

function scaledSize(value: string): string | null {
	const v = value.trim().toLowerCase();
	if (v in KEYWORD_PX) return `calc(${KEYWORD_PX[v]}px * ${SCALE})`;
	const m = /^(-?\d*\.?\d+)(px|pt|pc|in|cm|mm|rem)$/.exec(v);
	if (!m) return null; // em, %, larger, calc(), inherit...: already follow <body>
	const n = parseFloat(m[1]);
	if (m[2] === 'rem') return `calc(${n}rem * ${SCALE})`;
	return `calc(${+(n * UNIT_PX[m[2]]).toFixed(3)}px * ${SCALE})`;
}

/** Rewrites the font-size declarations in a run of declarations (a rule body or a style attribute). */
function scaleDeclarations(decls: string): string {
	return decls.replace(/(^|[\s;{"'])(font-size\s*:\s*)([^;}!"']+)/gi, (all, pre, prop, value) => {
		const scaled = scaledSize(value);
		return scaled ? `${pre}${prop}${scaled}${/\s$/.test(value) ? ' ' : ''}` : all;
	});
}

/** Rewrites a stylesheet. Rules for html or :root keep their size: <body> is scaled
 * already, and scaling the root as well would scale em text twice. */
export function scaleStylesheet(css: string): string {
	return css.replace(/([^{}]*)\{([^{}]*)\}/g, (all, selector: string, body: string) =>
		selector
			.split(',')
			.map((x) => x.trim().toLowerCase())
			.some((x) => x === 'html' || x === ':root')
			? all
			: `${selector}{${scaleDeclarations(body)}}`
	);
}

/** Rewrites a book's resource as foliate loads it: stylesheets, and the <style>
 * blocks and style attributes of its pages. Anything else is returned unchanged. */
export function scaleBookResource(data: unknown, type: string): unknown {
	if (typeof data !== 'string') return data;
	if (type === 'text/css') return scaleStylesheet(data);
	if (/html|xml/.test(type))
		return data
			.replace(/(<style\b[^>]*>)([\s\S]*?)(<\/style>)/gi, (_, a, css, b) => a + scaleStylesheet(css) + b)
			.replace(/(\sstyle\s*=\s*)("[^"]*"|'[^']*')/gi, (_, a, attr) => a + scaleDeclarations(attr));
	return data;
}

// The book's own styling, switched off and on in a page already shown. foliate adds
// two <style> elements of its own to each page (first and last in <head>); every
// other stylesheet, and every style attribute in <body> except on pictures (foliate
// sizes those through it), is the book's.
const BOOK_SHEETS = 'link[rel~="stylesheet" i], style';
const MEDIA = new Set(['img', 'svg', 'video', 'image']);

/** Marks a freshly loaded page's own styles, so they can be switched later. */
export function markBookStyles(doc: Document): void {
	const head = doc.head;
	const ours = [head?.firstElementChild, head?.lastElementChild];
	for (const el of doc.querySelectorAll(BOOK_SHEETS)) if (!ours.includes(el)) el.setAttribute('data-cwa-book', '');
	for (const el of doc.body?.querySelectorAll('[style]') ?? [])
		if (!MEDIA.has(el.localName)) el.setAttribute('data-cwa-style', el.getAttribute('style') ?? '');
}

/** Turns a page's own styles off or back on. */
export function setBookStyles(doc: Document, on: boolean): void {
	for (const el of doc.querySelectorAll<HTMLStyleElement | HTMLLinkElement>('[data-cwa-book]')) el.disabled = !on;
	for (const el of doc.querySelectorAll('[data-cwa-style]')) {
		if (on) el.setAttribute('style', el.getAttribute('data-cwa-style') ?? '');
		else el.removeAttribute('style');
	}
}
