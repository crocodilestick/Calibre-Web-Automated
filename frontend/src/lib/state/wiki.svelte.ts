import { locale } from '$lib/i18n';
import { HelpIndex } from '$lib/wiki/help';
import type { WikiPage } from '$lib/wiki/compile';

export type WikiSpot = { slug: string; id: string };

/** The wiki inside the app: its pages (loaded when first needed) and the panel that shows them beside the page. */
class Wiki {
	pages = $state.raw<WikiPage[] | null>(null);
	help = $state.raw<HelpIndex | null>(null);
	/** What the panel shows; null when it is closed. */
	spot = $state.raw<WikiSpot | null>(null);
	/** Where the panel has been, for its Back button. */
	trail = $state.raw<WikiSpot[]>([]);
	failed = $state(false);
	#pages?: Promise<WikiPage[]>;
	#help?: Promise<void>;
	#opener: HTMLElement | null = null;

	loadPages(): Promise<WikiPage[]> {
		this.#pages ??= import('virtual:wiki').then(({ load }) => load(locale)).then(
			(m) => {
				this.failed = false;
				return (this.pages = m.pages);
			},
			(e) => {
				this.#pages = undefined; // e.g. the server was restarting: try again next time
				this.failed = true;
				throw e;
			}
		);
		return this.#pages;
	}

	loadHelp(): void {
		this.#help ??= import('virtual:wiki-help').then(({ load }) => load(locale)).then(
			(m) => void (this.help = new HelpIndex(m.help)),
			() => void (this.#help = undefined)
		);
	}

	/** Shows a section in the panel. `spot` reads "devices/kobo#before-you-start". */
	open(target: string, opener: HTMLElement | null = null) {
		const [slug, id = ''] = target.split('#');
		if (this.spot) this.trail = [...this.trail, this.spot];
		else this.#opener = opener;
		this.spot = { slug, id };
		this.loadPages().catch(() => {});
	}

	back() {
		const last = this.trail.at(-1);
		if (!last) return;
		this.trail = this.trail.slice(0, -1);
		this.spot = last;
	}

	close() {
		this.spot = null;
		this.trail = [];
		if (this.#opener?.isConnected) this.#opener.focus({ preventScroll: true });
		this.#opener = null;
	}
}

export const wiki = new Wiki();

/** How /wiki shows its pages: a plain list, or spines on shelves. Kept in this browser. */
export type WikiView = 'list' | 'shelves';
const VIEW_KEY = 'cwa-wiki-view';

class WikiViewState {
	mode = $state<WikiView>('list');

	constructor() {
		try {
			if (localStorage.getItem(VIEW_KEY) === 'shelves') this.mode = 'shelves';
		} catch {
			// Private mode: the list.
		}
	}

	set(mode: WikiView) {
		this.mode = mode;
		try {
			localStorage.setItem(VIEW_KEY, mode);
		} catch {
			// The choice lasts for this visit only.
		}
	}
}

export const wikiView = new WikiViewState();

/** The public site's address for a page, for sharing or for the newest text. */
export const wikiSite = ({ slug, id }: WikiSpot) => `https://calibre-web-automated.org/docs/${slug}/${id ? `#${id}` : ''}`;
export const wikiPath = ({ slug, id }: WikiSpot) => `/wiki/${slug}${id ? `#${id}` : ''}`;
