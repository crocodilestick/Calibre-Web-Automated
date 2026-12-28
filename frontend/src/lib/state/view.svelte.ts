import type { SpineStyle } from '$lib/spine-art';

// How book lists are shown: spines on shelves (the default), spines coloured from each
// book's cover, or covers.
export type BookView = 'stack' | 'cloth' | 'covers';

const KEY = 'cwa-book-view';

function read(): BookView {
	try {
		const v = localStorage.getItem(KEY);
		return v === 'covers' || v === 'cloth' ? v : 'stack';
	} catch {
		return 'stack';
	}
}

class ViewState {
	mode = $state<BookView>(typeof localStorage === 'undefined' ? 'stack' : read());

	set(mode: BookView) {
		this.mode = mode;
		try {
			localStorage.setItem(KEY, mode);
		} catch {
			// Private mode: the choice lasts for this page only.
		}
	}
}

export const bookView = new ViewState();

// How the cover-colour shelf view draws spines from covers (see $lib/spine-art).
const STYLE_KEY = 'cwa-spine-style';
const STYLES: SpineStyle[] = ['soft', 'tritone', 'mix', 'blend'];

class SpineStyleState {
	value = $state<SpineStyle>(
		(() => {
			try {
				const v = localStorage.getItem(STYLE_KEY) as SpineStyle;
				return STYLES.includes(v) ? v : 'blend';
			} catch {
				return 'blend';
			}
		})()
	);

	set(v: SpineStyle) {
		this.value = v;
		try {
			localStorage.setItem(STYLE_KEY, v);
		} catch {
			// Private mode: the choice lasts for this page only.
		}
	}
}

export const spineStyle = new SpineStyleState();

// What sets a spine's width in the shelf views: the book's page count (calibre 9 counts
// pages; books without a count keep the varied width), or always the varied width.
export type SpineWidth = 'pages' | 'varied';
const WIDTH_KEY = 'cwa-spine-width';

class SpineWidthState {
	value = $state<SpineWidth>(
		(() => {
			try {
				return localStorage.getItem(WIDTH_KEY) === 'varied' ? 'varied' : 'pages';
			} catch {
				return 'pages';
			}
		})()
	);

	set(v: SpineWidth) {
		this.value = v;
		try {
			localStorage.setItem(WIDTH_KEY, v);
		} catch {
			// Private mode: the choice lasts for this page only.
		}
	}

	/** The page count to size a spine by, or null for the varied width. */
	pagesOf(book: { pages?: number | null }): number | null {
		return this.value === 'pages' ? (book.pages ?? null) : null;
	}
}

export const spineWidth = new SpineWidthState();

// Whether opening a book plays the pull-off animation (lib/pull-off.ts), in every view.
// With no saved choice it follows the system's reduced-motion setting.
const MOTION_KEY = 'cwa-book-motion';

function systemMotion(): boolean {
	try {
		return !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
	} catch {
		return true;
	}
}

class BookMotionState {
	on = $state<boolean>(
		(() => {
			try {
				const v = localStorage.getItem(MOTION_KEY);
				if (v === 'on') return true;
				if (v === 'off') return false;
			} catch {
				// No storage: fall through to the system setting.
			}
			return typeof window === 'undefined' ? true : systemMotion();
		})()
	);

	set(on: boolean) {
		this.on = on;
		try {
			localStorage.setItem(MOTION_KEY, on ? 'on' : 'off');
		} catch {
			// Private mode: the choice lasts for this page only.
		}
	}
}

export const bookMotion = new BookMotionState();
