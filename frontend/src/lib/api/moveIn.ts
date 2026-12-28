// Moving in from another book server (/api/v1/admin/move-in). Admin only.
import { api, type RequestOptions } from './client';

export type MoveApp = 'grimmory' | 'bookorbit';
export type MovePhase = 'empty' | 'ready' | 'queued' | 'running' | 'done' | 'failed';
/** How a person signs in afterwards; `own` keeps the password of the account that was here. */
export type MoveSignIn = 'password' | 'sso' | 'reset' | 'own';
/** A new account, no account, or the id of one that exists. */
export type MoveAccount = 'new' | 'skip' | number;

export interface MovePerson {
	id: string;
	name: string;
	email: string;
	admin: boolean;
	active: boolean;
	/** What CWA suggests. */
	account: MoveAccount;
	name_taken: boolean;
	sign_in: MoveSignIn;
	koreader: boolean;
	/** The libraries this person could see; null for all of them. */
	libraries: string[] | null;
	allowed_tags: string[];
	denied_tags: string[];
	shelves: number;
	read: number;
	places: number;
	highlights: number;
	/** Ratings and reviews. */
	reviews: number;
	bookmarks: number;
	/** Reading time. */
	hours: number;
	goal: number | null;
}

export interface MoveChoice {
	account: MoveAccount;
	/** A new account is a child’s, which sees only the libraries this person saw there. */
	child: boolean;
}

export type MoveProblem = 'no_file' | 'spare_files' | 'failed' | 'library' | 'account' | 'ereader_mail' | 'koreader' | 'reading' | 'highlight' | 'bookmark';

/** Counts that are 0 are left out. */
export interface MoveReport {
	books_added?: number;
	books_known?: number;
	books_missing?: number;
	books_failed?: number;
	books_without_cover?: number;
	formats_added?: number;
	spare_files?: number;
	libraries?: number;
	accounts_added?: number;
	accounts_skipped?: number;
	shelves?: number;
	magic_shelves?: number;
	places?: number;
	read?: number;
	reading?: number;
	highlights?: number;
	ratings?: number;
	reviews?: number;
	bookmarks?: number;
	sessions?: number;
	goals?: number;
	problems?: number;
	accounts: { name: string; account: string; created: boolean; child: boolean; sign_in: MoveSignIn; koreader: boolean }[];
	/** The first few hundred problems. */
	listed: { what: MoveProblem; about: string; detail: string }[];
	left_out: Record<string, number>;
	left_shelves?: MoveLeftShelf[];
}

/** A magic shelf that stays behind, whose it is, and the old app's name of the field that stopped it. */
export interface MoveLeftShelf {
	name: string;
	person: string | null;
	rule: string | null;
}

export interface MoveIn {
	phase: MovePhase;
	app: MoveApp;
	file: string;
	uploaded_at: string;
	holds: { books: number; people: number; shelves: number; read: number; places: number; highlights: number; reviews: number; bookmarks?: number; hours?: number; left_out: Record<string, number>; left_shelves?: MoveLeftShelf[] };
	folder: string;
	people: MovePerson[];
	/** The choices of the last start. */
	chosen: Record<string, MoveChoice>;
	accounts: { id: number; name: string }[];
	/** 0..1 while it runs. */
	progress: number | null;
	error: { code: string; message: string } | null;
	report: MoveReport | null;
}

export interface MoveCheck {
	folder: string;
	books: number;
	new: number;
	known: number;
	missing: number;
	missing_files: string[];
	spare_files: number;
	covers: number;
	covers_found: number;
	bytes: number;
	free: number;
	/** Shared libraries that will be made. */
	libraries: string[];
}

const root = '/admin/move-in';

export const moveIn = {
	get: (o?: RequestOptions) => api.get<MoveIn | { phase: 'empty' }>(root, undefined, o),
	upload: (file: File) => {
		const body = new FormData();
		body.append('file', file);
		return api.post<MoveIn>(root, body);
	},
	check: (folder: string) => api.post<MoveCheck>(`${root}/check`, { folder }),
	start: (folder: string, people: Record<string, MoveChoice>) => api.post<MoveIn>(`${root}/start`, { folder, people }),
	stop: () => api.post<MoveIn>(`${root}/stop`),
	forget: () => api.delete<void>(root)
};
