// Metadata manager (cps/api/metadata_manager.py): rename, merge and delete tags, series,
// publishers and languages across the whole library.
import { api, API_ROOT, type RequestOptions } from './client';

type Opts = Pick<RequestOptions, 'fetch' | 'signal'>;

export type ManagedField = 'tags' | 'series' | 'publishers' | 'languages';
export const MANAGED_FIELDS: ManagedField[] = ['tags', 'series', 'publishers', 'languages'];

export interface ManagedValue {
	id: number;
	name: string;
	/** Languages only: the ISO 639-3 code stored in the library. */
	code?: string;
	count: number;
}

export interface ManagedList {
	field: ManagedField;
	/** Tags can be split into several values; the others take one. */
	multi_target: boolean;
	values: ManagedValue[];
	total: number;
	unused: number;
	/** How many rules the field has. */
	rules: number;
}

export interface ManagedPreview {
	field: ManagedField;
	books: number;
	sources: { id: number; name: string }[];
	targets?: { name: string; id: number | null; new: boolean }[];
	removed?: number;
	used_by: UsedBy;
	sample: { id: number; title: string }[];
}

export interface ManagedResult {
	field: ManagedField;
	books_changed: number;
	removed: { id: number; name: string }[];
	targets?: { id: number; name: string }[];
	renamed?: { id: number; from: string; to: string } | null;
	/** What undoes it. */
	change: number | null;
}

/** What outside the books looks for a value, and follows a new name. */
export interface UsedBy {
	shelves: number;
	/** Accounts that don't see books with it. */
	hidden_from: number;
	/** Accounts that see only books with it. */
	limited_to: number;
}

/** A name a rule looks for. Languages: `source` is the code, `name` the word for it. */
export interface RuleSource {
	name: string;
	source: string;
	hits: number;
	by: string | null;
	at: number | null;
	/** Books of the library that still have it. */
	library: number;
}

/** Rules with the same outcome: every source becomes the targets, or is left out without any. */
export interface RuleLine {
	targets: string[];
	target_names: string[];
	sources: RuleSource[];
	hits: number;
	last_hit: number | null;
	/** Stays as it is, for "only tags already in use". */
	kept: boolean;
}

export interface RuleOptions {
	split?: boolean;
	known_only?: boolean;
	/** The rules are kept but do nothing for new books (a switch NextGen had). */
	paused?: boolean;
}

export interface ValueRules {
	field: ManagedField;
	lines: RuleLine[];
	total: number;
	options: RuleOptions;
	left_out: { name: string; times: number; last_at: number }[];
	library: { values: number; books: number; changes: { from: string[]; to: string[] }[] };
}

export interface RuleBody {
	sources: string[];
	targets: string[];
	/** The sources of the line being edited: those no longer in `sources` lose their rule. */
	instead_of?: string[];
	apply?: boolean;
}

export interface RulePreview {
	library: { name: string; count: number }[];
	library_total: number;
	books: number;
	sample: { id: number; title: string }[];
	replaces: { source: string; targets: string[] }[];
	used_by: UsedBy;
}

export interface RuleTry {
	results: { value: string; becomes: string[]; unknown: string[]; rules: string[] }[];
	book: string[];
}

export interface RuleImport {
	added: number;
	replaced: number;
	same: number;
	skipped: { line: number; name: string; why: string }[];
	skipped_total: number;
}

export interface ValueChange {
	id: number;
	kind: 'merge' | 'delete' | 'rules';
	summary: { from: string[]; from_count: number; to: string[]; for_new_books: boolean; rules: number };
	books: number;
	made_at: number;
	made_by: string | null;
	undone_at: number | null;
	undone_books: number | null;
}

type Applied = ValueRules & { books_changed: number; change: number | null };

export const metadataManager = {
	list: (field: ManagedField, opts?: Opts) => api.get<ManagedList>(`/metadata-manager/${field}`, undefined, opts),
	similar: (field: ManagedField, opts?: Opts) =>
		api.get<{ field: ManagedField; groups: ManagedValue[][] }>(`/metadata-manager/${field}/similar`, undefined, opts),
	preview: (field: ManagedField, sourceIds: number[], targets?: string[], opts?: Opts) =>
		api.post<ManagedPreview>(
			`/metadata-manager/${field}/preview`,
			targets ? { source_ids: sourceIds, targets } : { source_ids: sourceIds },
			opts
		),
	merge: (field: ManagedField, sourceIds: number[], targets: string[], forNewBooks = false) =>
		api.post<ManagedResult>(`/metadata-manager/${field}/merge`, { source_ids: sourceIds, targets, for_new_books: forNewBooks }),
	remove: (field: ManagedField, ids: number[], forNewBooks = false) =>
		api.post<ManagedResult>(`/metadata-manager/${field}/delete`, { ids, for_new_books: forNewBooks }),
	changes: (field: ManagedField, opts?: Opts) =>
		api.get<{ changes: ValueChange[] }>(`/metadata-manager/${field}/changes`, undefined, opts),
	undoPreview: (field: ManagedField, id: number) =>
		api.post<{ books: number; skipped: number; rules: number }>(`/metadata-manager/${field}/changes/${id}/undo`, { dry_run: true }),
	undo: (field: ManagedField, id: number) =>
		api.post<{ books_changed: number; skipped: number; rules: number }>(`/metadata-manager/${field}/changes/${id}/undo`, {}),
	rules: {
		list: (field: ManagedField, opts?: Opts) => api.get<ValueRules>(`/metadata-manager/${field}/rules`, undefined, opts),
		preview: (field: ManagedField, body: RuleBody, opts?: Opts) =>
			api.post<RulePreview>(`/metadata-manager/${field}/rules/preview`, body, opts),
		save: (field: ManagedField, body: RuleBody) => api.post<Applied>(`/metadata-manager/${field}/rules`, body),
		remove: (field: ManagedField, sources: string[]) =>
			api.post<ValueRules>(`/metadata-manager/${field}/rules/delete`, { sources }),
		apply: (field: ManagedField) => api.post<Applied>(`/metadata-manager/${field}/rules/apply`, {}),
		try: (field: ManagedField, values: string[], opts?: Opts) =>
			api.post<RuleTry>(`/metadata-manager/${field}/rules/try`, { values }, opts),
		setOptions: (field: ManagedField, options: RuleOptions) =>
			api.patch<ValueRules>(`/metadata-manager/${field}/rules/options`, options),
		forgetLeftOut: (field: ManagedField) => api.post<ValueRules>(`/metadata-manager/${field}/rules/left-out`, {}),
		exportUrl: (field: ManagedField) => `${API_ROOT}/metadata-manager/${field}/rules/export`,
		readFile: (field: ManagedField, text: string) =>
			api.post<RuleImport>(`/metadata-manager/${field}/rules/import`, { text, dry_run: true }),
		import: (field: ManagedField, text: string) =>
			api.post<ValueRules & { imported: RuleImport }>(`/metadata-manager/${field}/rules/import`, { text })
	}
};
