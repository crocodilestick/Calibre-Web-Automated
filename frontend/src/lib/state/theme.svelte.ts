// Night Shelf is dark by default; daylight is the opt-in alternative. Each user may also
// pick a palette: a jewel-tone night ground with a matching tinted daylight paper.
export type ThemeChoice = 'dark' | 'light';
export type Palette = 'night' | 'ink' | 'amethyst' | 'ember' | 'garnet' | 'oxblood' | 'walnut' | 'ebony';

const KEY = 'cwa-theme';
const PALETTE_KEY = 'cwa-palette';

/** The night grounds a user can pick, in picker order. Keep in step with app.css,
 * app.html's pre-paint script and THEME_PALETTES in cps/api/serializers.py. */
type Swatch = { bg: string; surface: string; line: string };
export const PALETTES: (Swatch & { key: Palette; label: string; wood?: string; lip?: string; day: Swatch })[] = [
	{ key: 'night', label: 'Night Shelf', bg: '#0e1a17', surface: '#15241f', line: '#2b4239', day: { bg: '#efe8da', surface: '#f7f2e7', line: '#cfc4ab' } },
	{ key: 'ink', label: 'Ink', bg: '#0e1420', surface: '#151d2c', line: '#2d3a52', day: { bg: '#e6e8ec', surface: '#f3f4f6', line: '#bfc5d1' } },
	{ key: 'amethyst', label: 'Amethyst', bg: '#160f1c', surface: '#1f1627', line: '#3b2c48', day: { bg: '#ece6ee', surface: '#f6f2f7', line: '#c6b9cc' } },
	{ key: 'ember', label: 'Ember', bg: '#2a1309', surface: '#37190d', line: '#5e3320', wood: '#2e2016', lip: '#4e3824', day: { bg: '#f2e5d8', surface: '#f9f1e8', line: '#d2baa1' } },
	{ key: 'garnet', label: 'Garnet', bg: '#2a0a0e', surface: '#371017', line: '#64232c', day: { bg: '#f1e3e2', surface: '#f9f0ef', line: '#d1b1b0' } },
	{ key: 'oxblood', label: 'Oxblood', bg: '#1a0f10', surface: '#241517', line: '#4a2e31', day: { bg: '#ede4e1', surface: '#f7f1ef', line: '#c9b6b0' } },
	{ key: 'walnut', label: 'Walnut', bg: '#17120e', surface: '#211a14', line: '#45372a', wood: '#5a4129', lip: '#7a5a3a', day: { bg: '#eee6db', surface: '#f7f1e8', line: '#cab9a2' } },
	{ key: 'ebony', label: 'Ebony', bg: '#0c0b0a', surface: '#151412', line: '#33302b', day: { bg: '#ebeae7', surface: '#f6f5f3', line: '#c4c0b9' } }
];

export function isPalette(value: unknown): value is Palette {
	return PALETTES.some((p) => p.key === value);
}

/** --cwa-bg of the palette (night ground, or its daylight paper), for places that need a literal colour. */
export function paletteGround(palette: Palette, choice: ThemeChoice = 'dark'): string {
	const p = PALETTES.find((p) => p.key === palette) ?? PALETTES[0];
	return choice === 'light' ? p.day.bg : p.bg;
}

/** Tint the browser bar; with no colour, go back to the app theme's own. */
export function setThemeColor(color?: string) {
	const meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
	if (meta) meta.content = color ?? paletteGround(theme.palette, theme.choice);
}

function stored(key: string): string | null {
	try {
		return localStorage.getItem(key);
	} catch {
		return null;
	}
}

function store(key: string, value: string | null) {
	try {
		if (value === null) localStorage.removeItem(key);
		else localStorage.setItem(key, value);
	} catch {
		// Private mode: the choice lasts for this page only.
	}
}

class ThemeState {
	choice = $state<ThemeChoice>(stored(KEY) === 'light' ? 'light' : 'dark');
	// The palette is saved on the server per user; this device keeps a copy so the first
	// paint (app.html) already has it.
	palette = $state<Palette>(((p) => (isPalette(p) ? p : 'night'))(stored(PALETTE_KEY)));

	private apply() {
		const root = document.documentElement;
		if (this.choice === 'light') root.dataset.theme = 'light';
		else delete root.dataset.theme;
		if (this.palette === 'night') delete root.dataset.palette;
		else root.dataset.palette = this.palette;
		setThemeColor();
	}

	set(choice: ThemeChoice) {
		this.choice = choice;
		this.apply();
		store(KEY, choice === 'light' ? 'light' : null);
	}

	toggle() {
		this.set(this.choice === 'dark' ? 'light' : 'dark');
	}

	/** Use a palette on this device (the caller saves it to the user's profile). */
	setPalette(palette: Palette) {
		if (palette === this.palette && stored(PALETTE_KEY) === (palette === 'night' ? null : palette)) return;
		this.palette = palette;
		this.apply();
		store(PALETTE_KEY, palette === 'night' ? null : palette);
	}
}

export const theme = new ThemeState();
