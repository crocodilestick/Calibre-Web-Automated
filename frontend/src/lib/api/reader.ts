// The web app's readers (cps/api/reader.py): books and comics, PDF and DjVu pages, audio.
import { api } from './client';

type Opts = { fetch?: typeof fetch };

export interface ReaderPlace {
	/** web: this user's bookmark; koreader: a KOSync app (KOReader, Readest...); kobo: a Kobo. */
	source: 'web' | 'koreader' | 'kobo';
	/** epubcfi(...) in books and comics, "page:12" in a PDF or DjVu, "time:73.5" in audio. */
	cfi?: string;
	/** 0..1, when the place is only known as a percentage. */
	fraction?: number;
	/** 0..100, when known. */
	percentage?: number;
	/** The name the app sent with its place, e.g. "Readest (Android)". */
	device?: string;
	/** ISO time the place was saved. */
	at?: string | null;
}

/** The newest place, plus the others (newest first) for the reader to offer. */
export interface ReaderStart extends Omit<ReaderPlace, 'source'> {
	source: 'none' | ReaderPlace['source'];
	others?: ReaderPlace[];
}

export interface ReaderBook {
	book_id: number;
	title: string;
	authors: string[];
	format: string;
	/** Every format of the book this reader opens. */
	formats: string[];
	file_url: string;
	/** Which reader opens it: foliate, a page viewer in a frame, or the audio player. */
	kind: 'flow' | 'page' | 'audio';
	cover_url: string | null;
	start: ReaderStart;
	/** Whose place it is, null for anonymous browsing. */
	user_id: number | null;
	/** False for anonymous browsing: the place stays in this browser only. */
	can_save: boolean;
	/** The account may save and print the file. */
	can_download: boolean;
}

/** Comics, whose archives the server repacks as CBZ. */
export const COMICS = new Set(['CBZ', 'CBR', 'CBT', 'CB7']);
export const AUDIO = new Set(['M4B', 'FLAC', 'M4A', 'MP3', 'MP4', 'OGG', 'OPUS', 'WAV']);

/** Formats the web app opens, best first. */
export const READER_ORDER = ['EPUB', 'KEPUB', 'AZW3', 'MOBI', 'AZW', 'FB2', ...COMICS, 'PDF', 'DJVU', 'DJV', 'TXT', ...AUDIO];
export const READER_FORMATS = new Set(READER_ORDER);

/** Sort key for Read buttons: READER_ORDER, then the rest. */
export function readerRank(format: string): number {
	const i = READER_ORDER.indexOf(format.toUpperCase());
	return i < 0 ? READER_ORDER.length : i;
}

/** Where a format's Read button goes. */
export function readHref(bookId: number, f: { format: string }, base = ''): string {
	return `${base}/read/${bookId}?format=${f.format.toLowerCase()}`;
}

export const reader = {
	open: (bookId: number, format?: string | null, o: Opts = {}) =>
		api.get<ReaderBook>(`/books/${bookId}/reader`, { format: format ?? undefined }, o),
	save: (bookId: number, body: { format: string; cfi: string; fraction?: number }, keepalive = false) =>
		api.put<void>(`/books/${bookId}/reader/position`, body, { keepalive }),
	/** Time read in one sitting so far; the same key again brings it up to date. */
	session: (bookId: number, body: { key: string; elapsed: number; seconds: number; fraction?: number }, keepalive = false) =>
		api.put<void>(`/books/${bookId}/reader/session`, body, { keepalive })
};
