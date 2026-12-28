// foliate-js (MIT) is vendored once, in cps/static/js/libs/foliate, and shared
// with the classic reader page. The web app loads it from there at run time
// rather than bundling a second copy.

import { root } from '../root';

export const FOLIATE_URL = `${root}/static/js/libs/foliate/view.js`;
export const OVERLAYER_URL = `${root}/static/js/libs/foliate/overlayer.js`;

export interface TocItem {
	label?: string;
	href?: string;
	subitems?: TocItem[];
}

export interface RelocateDetail {
	fraction?: number;
	cfi?: string;
	tocItem?: TocItem | null;
	pageItem?: { label?: string } | null;
	location?: { current: number; total: number };
}

export interface FoliateRenderer extends HTMLElement {
	setStyles?(css: string): void;
	/** The sections on screen, each with its document once loaded. */
	getContents?(): { index: number; doc?: Document }[];
	next?(): Promise<void>;
	prev?(): Promise<void>;
}

export interface FoliateBook {
	metadata?: { title?: unknown };
	toc?: TocItem[];
	dir?: string;
	transformTarget?: EventTarget;
}

/** The <foliate-view> custom element. */
export interface FoliateView extends HTMLElement {
	book: FoliateBook;
	renderer: FoliateRenderer;
	open(book: string | Blob): Promise<void>;
	init(opts: { lastLocation?: string; showTextStart?: boolean }): Promise<void>;
	close(): void;
	goTo(target: string): Promise<unknown>;
	goToFraction(fraction: number): Promise<void>;
	goLeft(): Promise<void> | void;
	getCFI(index: number, range: Range): string;
	addAnnotation(annotation: { value: string }, remove?: boolean): Promise<unknown>;
	resolveNavigation(target: string): { index: number };
	goRight(): Promise<void> | void;
	/** Forward / back in reading order, whatever the page direction. */
	next(): Promise<void> | void;
	prev(): Promise<void> | void;
	search(opts: SearchOptions): AsyncGenerator<SearchEvent>;
	clearSearch(): void;
	deleteAnnotation(annotation: { value: string }): Promise<unknown>;
}

export interface SearchOptions {
	query: string;
	matchCase?: boolean;
	matchWholeWords?: boolean;
	matchDiacritics?: boolean;
	draw?: unknown;
	drawOptions?: unknown;
}

export interface SearchExcerpt {
	pre: string;
	match: string;
	post: string;
}

/** What view.search() yields: progress, then each section's matches, then 'done'. */
export type SearchEvent =
	| 'done'
	| { progress: number }
	| { label: string; subitems: { cfi: string; excerpt: SearchExcerpt }[] };

let loading: Promise<void> | null = null;

/** Registers <foliate-view> once per page. */
export function loadFoliate(url = FOLIATE_URL): Promise<void> {
	loading ??= import(/* @vite-ignore */ url).then(
		() => undefined,
		(e) => {
			loading = null;
			throw e;
		}
	);
	return loading;
}

export function createView(): FoliateView {
	return document.createElement('foliate-view') as FoliateView;
}

/** foliate names a comic's pages after their image files ("p02.jpg"); call them "Page N".
 * Relabels in place: foliate keeps these same items for the footer's current-page label. */
export function labelComicPages(toc: TocItem[] | undefined): void {
	toc?.forEach((item, i) => (item.label = `Page ${i + 1}`));
}
