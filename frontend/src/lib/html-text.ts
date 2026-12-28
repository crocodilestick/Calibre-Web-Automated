// Plain text out of HTML, for places that show a description in one line.
const ENTITIES: Record<string, string> = {
	amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', ndash: '\u2013', mdash: '\u2014',
	lsquo: '\u2018', rsquo: '\u2019', ldquo: '\u201c', rdquo: '\u201d', hellip: '\u2026'
};

export function unescapeHtml(text: string): string {
	return text.replace(/&(#\d+|#x[0-9a-f]+|[a-z]+);/gi, (m, name: string) => {
		const key = name.toLowerCase();
		if (key in ENTITIES) return ENTITIES[key];
		if (!key.startsWith('#')) return m;
		const code = key.startsWith('#x') ? parseInt(key.slice(2), 16) : parseInt(key.slice(1), 10);
		return code <= 0x10ffff ? String.fromCodePoint(code) : m;
	});
}

export function htmlText(html: string): string {
	return unescapeHtml(html.replace(/<[^>]*>/g, ' ')).replace(/\s+/g, ' ').trim();
}
