/**
 * Data colours for the stats page: eight bookbinding hues, validated for lightness,
 * chroma and colour-blind separation of neighbours on the Night Shelf ground
 * (#15241f, #0e1a17). Use them in this order and keep a colour on its entity, not its
 * rank. The UI accent (#e0b04a) is too light for data marks; brass is slot 1.
 * Catalogue: frontend/design-library/stats-viz/README.md.
 */
export const PAL = {
	brass: '#c7922e',
	verdigris: '#14a596',
	madder: '#d65f55',
	lapis: '#6a8ae0',
	moss: '#78a84f',
	heather: '#b07cc6',
	copper: '#c46f35',
	sky: '#44a9cc'
} as const;

export const SLOTS = Object.values(PAL);

/** Activity event types shown on the page, in palette order. */
export const EVENTS = [
	{ key: 'DOWNLOAD', label: 'Downloads', color: PAL.brass },
	{ key: 'READ', label: 'Reads', color: PAL.verdigris },
	{ key: 'EMAIL', label: 'Send to e-reader', color: PAL.madder },
	{ key: 'LOGIN', label: 'Logins', color: PAL.lapis },
	{ key: 'KOBO_SYNC', label: 'Kobo syncs', color: PAL.moss },
	{ key: 'SEARCH', label: 'Searches', color: PAL.heather },
	{ key: 'OPDS_ACCESS', label: 'OPDS', color: PAL.copper }
] as const;

/** API clients as get_api_usage_breakdown names them. */
export const CLIENT_COLORS: Record<string, string> = {
	'Kobo Sync': PAL.moss,
	'Web UI': PAL.brass,
	'OPDS Feed': PAL.copper,
	'Email Delivery': PAL.madder
};

/** Endpoint categories as get_endpoint_frequency_grouped names them. */
export const CATEGORY_COLORS: Record<string, string> = {
	Kobo: PAL.moss,
	OPDS: PAL.copper,
	Downloads: PAL.brass,
	Reading: PAL.verdigris,
	Search: PAL.heather,
	Authentication: PAL.lapis,
	Email: PAL.madder
};

/** CWA's own services (history tables), in the order the Machinery tab lists them. */
export const SERVICES = [
	{ tab: 'imports', label: 'Imports', color: PAL.brass },
	{ tab: 'conversions', label: 'Conversions', color: PAL.verdigris },
	{ tab: 'enforcement', label: 'Enforcement', color: PAL.lapis },
	{ tab: 'epub_fixer', label: 'EPUB fixes', color: PAL.heather }
] as const;

export type ServiceTab = (typeof SERVICES)[number]['tab'];

/** Colour for anything without a fixed entity colour, by position. */
export const slot = (i: number) => SLOTS[((i % SLOTS.length) + SLOTS.length) % SLOTS.length];

/**
 * Sequential ramp for heatmaps, from the ground to brass glow. A CSS colour that follows
 * the theme (--stat-ground / --stat-glow in app.css); 0 is an empty cell.
 */
export function heat(t: number): string {
	if (!(t > 0)) return 'var(--stat-ground)';
	const k = Math.round((0.12 + 0.88 * Math.min(1, t)) * 100);
	return `color-mix(in oklab, var(--stat-glow) ${k}%, var(--stat-ground))`;
}

/** Publication-year eras for the one-dot-per-book chart (see eraOf in shape.ts). */
export const ERAS = [
	{ label: 'Before 1980', color: PAL.heather },
	{ label: '1980s–90s', color: PAL.lapis },
	{ label: '2000s–10s', color: PAL.verdigris },
	{ label: '2020s', color: PAL.brass }
];
