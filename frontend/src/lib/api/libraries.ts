// Libraries (cps/api/libraries.py): adding and removing books, offers, and the administrator's page.
import { api } from './client';
import type { BookListItem, LibraryChoice, MagicShelfRuleGroup } from './types';

type Opts = { fetch?: typeof fetch };

export interface LibraryOffer {
	book: BookListItem;
	from: { id: number; name: string } | null;
	at: string;
}

export interface LibraryOffers {
	items: LibraryOffer[];
	/** The people you always accept books from. */
	trusted: { id: number; name: string }[];
}

/** A book a child uploaded, which waits for an adult. */
export interface ChildUpload {
	book: BookListItem;
	child: { id: number; name: string };
	at: string;
}

/** A shared library, for an administrator. */
export interface SharedLibrary extends LibraryChoice {
	rules: MagicShelfRuleGroup | null;
	count: number;
	folder: string | null;
	folder_missing: boolean;
	/** Children (and the guest) who see it. */
	seen_by: string[];
}

export interface LibraryPerson {
	id: number;
	name: string;
	is_guest: boolean;
	is_admin: boolean;
	is_child: boolean;
	/** The shared libraries a child sees. */
	libraries: number[];
	/** The adults who answer a child's requests, besides administrators. */
	approvers: number[];
	/** A child's uploads wait for one of them. */
	check_uploads: boolean;
	/** Books in their own library; null when they have none. */
	count: number | null;
	folder_missing: boolean;
}

export interface LibraryAdmin {
	items: SharedLibrary[];
	people: LibraryPerson[];
	/** Every adult has a library of their own. null: one adult so far, or nobody has decided. */
	personal: boolean | null;
	needs_decision: boolean;
	loose_to_all: boolean;
	in_no_library: number;
}

export interface SharedLibraryInput {
	name?: string;
	icon?: string;
	rules?: MagicShelfRuleGroup | null;
	/** Only when creating: also make its folder in the originals folder. */
	originals_folder?: boolean;
}

export const libraries = {
	add: (book_ids: number[], to: number[]) =>
		api.post<{ added: number[]; offered: number[]; books: number }>('/libraries/add', { book_ids, libraries: to }),
	remove: (library: number, book_ids: number[]) =>
		api.post<{ removed: number }>(`/libraries/${library}/remove`, { book_ids }),
	/** How many of these books are on your Kobo, which drops them at its next sync. */
	onKobo: async (library: number, book_ids: number[]) =>
		(await api.post<{ on_kobo: number }>(`/libraries/${library}/remove`, { book_ids, check: true })).on_kobo,
	offers: (o: Opts = {}) => api.get<LibraryOffers>('/libraries/offers', undefined, o),
	answer: (book_ids: number[], accept: boolean) =>
		api.post<{ answered: number[]; left: number }>('/libraries/offers', { book_ids, accept }),
	childUploads: (o: Opts = {}) => api.get<{ items: ChildUpload[] }>('/libraries/child-uploads', undefined, o),
	answerUploads: (child: number, book_ids: number[], accept: boolean) =>
		api.post<{ answered: number[]; left: number }>('/libraries/child-uploads', { child, book_ids, accept }),
	/** For a child: its own uploads that wait for a grown-up or were turned down. */
	myUploads: (o: Opts = {}) =>
		api.get<{ items: { title: string; waiting: boolean; at: string; denied_by: string | null }[] }>('/libraries/my-uploads', undefined, o),
	trust: (person: number, on: boolean) =>
		on ? api.put<void>(`/libraries/trust/${person}`) : api.delete<void>(`/libraries/trust/${person}`),
	setPrivate: (is_private: boolean) => api.patch<LibraryChoice>('/libraries/own', { is_private }),
	admin: {
		get: (o: Opts = {}) => api.get<LibraryAdmin>('/admin/libraries', undefined, o),
		unclaimed: (o: Opts = {}) => api.get<{ items: BookListItem[]; total: number }>('/admin/libraries/unclaimed', undefined, o),
		create: (body: SharedLibraryInput) => api.post<SharedLibrary>('/admin/libraries', body),
		update: (id: number, body: SharedLibraryInput) => api.patch<SharedLibrary>(`/admin/libraries/${id}`, body),
		remove: (id: number) => api.delete<void>(`/admin/libraries/${id}`),
		settings: (body: { personal?: boolean; loose_to_all?: boolean }) => api.patch<LibraryAdmin>('/admin/libraries/settings', body),
		setChildren: (user_ids: number[]) => api.put<LibraryAdmin>('/admin/libraries/children', { user_ids })
	}
};
