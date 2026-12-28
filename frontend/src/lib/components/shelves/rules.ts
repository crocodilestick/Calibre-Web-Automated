import type { MagicShelfRule, MagicShelfRuleGroup } from '$api';

// The fields and operators of the classic magic shelf editor
// (cps/templates/magic_shelf_edit.html) as cps/magic_shelf.build_filter_from_rule reads them.

export type FieldKind = 'text' | 'number' | 'date' | 'choice';

export interface FieldDef {
	id: string;
	label: string;
	/** QueryBuilder's `type`, stored with the rule. */
	type: 'string' | 'integer' | 'double' | 'date';
	kind: FieldKind;
	operators: string[];
	/** For 'choice' fields: value -> label. */
	choices?: { value: number; label: string }[];
	placeholder?: string;
	hint?: string;
	/**
	 * Where the value box gets its values: 'search' suggests the library's while you type,
	 * 'list' is a dropdown of the library's, and an array is a dropdown of exactly those.
	 */
	values?: 'search' | 'list' | string[];
	/** Only offered when the server has this feature (Features in $api). */
	needsFeature?: 'page_counts';
}

const TEXT_OPS = [
	'contains',
	'not_contains',
	'equal',
	'not_equal',
	'begins_with',
	'not_begins_with',
	'ends_with',
	'not_ends_with',
	'is_empty',
	'is_not_empty'
];
const LIST_OPS = ['in', 'not_in'];
/** Text operators for a field whose values are known, so several can be picked. */
const PICK_OPS = [...TEXT_OPS.slice(0, 4), ...LIST_OPS, ...TEXT_OPS.slice(4)];
const NUMBER_OPS = ['equal', 'not_equal', 'less', 'less_or_equal', 'greater', 'greater_or_equal'];
const DATE_OPS = ['newer_than', 'older_than', 'equal'];
const YES_NO = [
	{ value: 1, label: 'Yes' },
	{ value: 0, label: 'No' }
];

const STARS = Array.from({ length: 10 }, (_, i) => ({ value: i + 1, label: `${(i + 1) / 2} ★` }));

export const FIELDS: FieldDef[] = [
	{ id: 'title', label: 'Title', type: 'string', kind: 'text', operators: TEXT_OPS },
	{ id: 'author', label: 'Author', type: 'string', kind: 'text', operators: PICK_OPS, values: 'search' },
	{ id: 'tag', label: 'Tag', type: 'string', kind: 'text', operators: PICK_OPS, values: 'search' },
	{ id: 'series', label: 'Series', type: 'string', kind: 'text', operators: PICK_OPS, values: 'search' },
	{ id: 'publisher', label: 'Publisher', type: 'string', kind: 'text', operators: PICK_OPS, values: 'search' },
	{
		id: 'shelf',
		label: 'Shelf',
		type: 'integer',
		kind: 'choice',
		operators: ['equal', 'not_equal'],
		// Filled in by RuleGroup from the shelves the user can see (own and public).
		choices: [],
		hint: 'Books on one of your shelves or a public shelf.'
	},
	{
		id: 'format',
		label: 'File format',
		type: 'string',
		kind: 'text',
		operators: ['equal', 'not_equal', ...LIST_OPS, 'contains', 'not_contains'],
		placeholder: 'PDF',
		values: 'list',
		hint: 'Matches books that have this format'
	},
	{
		id: 'language',
		label: 'Language',
		type: 'string',
		kind: 'text',
		operators: ['equal', 'not_equal', ...LIST_OPS, 'is_empty', 'is_not_empty'],
		placeholder: 'eng',
		values: 'list'
	},
	{
		id: 'rating',
		label: 'Rating',
		type: 'integer',
		kind: 'choice',
		operators: [...NUMBER_OPS, 'is_empty', 'is_not_empty'],
		choices: STARS,
		hint: 'The stars on the book’s page: the average of the readers here, or else Calibre’s rating.'
	},
	{
		id: 'my_rating',
		label: 'My rating',
		type: 'integer',
		kind: 'choice',
		operators: [...NUMBER_OPS, 'is_empty', 'is_not_empty'],
		choices: STARS,
		hint: 'Only the stars you gave.'
	},
	{
		id: 'pubdate',
		label: 'Published',
		type: 'date',
		kind: 'date',
		operators: [...DATE_OPS, 'is_empty', 'is_not_empty'],
		placeholder: '30 or 2024-01-15',
		hint: 'Days ago, or YYYY-MM-DD'
	},
	{
		id: 'timestamp',
		label: 'Date added',
		type: 'date',
		kind: 'date',
		operators: DATE_OPS,
		placeholder: '30 or 2024-01-15',
		hint: 'Days ago, or YYYY-MM-DD'
	},
	{
		id: 'last_modified',
		label: 'Last modified',
		type: 'date',
		kind: 'date',
		operators: DATE_OPS,
		placeholder: '30 or 2024-01-15',
		hint: 'Days ago, or YYYY-MM-DD'
	},
	{ id: 'series_index', label: 'Series number', type: 'double', kind: 'number', operators: NUMBER_OPS },
	{
		id: 'pages',
		label: 'Pages',
		type: 'integer',
		kind: 'number',
		operators: NUMBER_OPS,
		placeholder: '300',
		hint: 'Page count from Calibre 9 (Count pages). Books without a count never match.',
		needsFeature: 'page_counts'
	},
	{
		id: 'comments',
		label: 'Description',
		type: 'string',
		kind: 'text',
		operators: ['contains', 'not_contains', 'is_empty', 'is_not_empty']
	},
	{ id: 'has_cover', label: 'Has cover', type: 'integer', kind: 'choice', operators: ['equal', 'not_equal'], choices: YES_NO },
	{
		id: 'read_status',
		label: 'Read status',
		type: 'integer',
		kind: 'choice',
		operators: ['equal', 'not_equal'],
		choices: [
			{ value: 0, label: 'Unread' },
			{ value: 2, label: 'Currently reading' },
			{ value: 1, label: 'Read' }
		]
	},
	{
		id: 'progress',
		label: 'How far I’ve read (%)',
		type: 'double',
		kind: 'number',
		operators: NUMBER_OPS,
		placeholder: '50',
		hint: '0 to 100. A finished book is 100, one you never opened is 0.'
	},
	{
		id: 'finished',
		label: 'Date I finished it',
		type: 'date',
		kind: 'date',
		operators: [...DATE_OPS, 'is_empty', 'is_not_empty'],
		placeholder: '30 or 2024-01-15',
		hint: 'Days ago, or YYYY-MM-DD'
	},
	{
		id: 'last_read',
		label: 'Date I last read it',
		type: 'date',
		kind: 'date',
		operators: [...DATE_OPS, 'is_empty', 'is_not_empty'],
		placeholder: '30 or 2024-01-15',
		hint: 'Days ago, or YYYY-MM-DD'
	},
	{
		id: 'file_size',
		label: 'File size (MB)',
		type: 'double',
		kind: 'number',
		operators: ['less', 'less_or_equal', 'greater', 'greater_or_equal'],
		placeholder: '50',
		hint: 'Matches books with a file of this size.'
	},
	{
		id: 'hardcover_id',
		label: 'Has Hardcover ID',
		type: 'integer',
		kind: 'choice',
		operators: ['equal', 'not_equal'],
		choices: YES_NO
	}
];

export const FIELD_BY_ID = new Map(FIELDS.map((f) => [f.id, f]));

/** A custom column as /auth/me lists it (cps/api/serializers.serialize_rule_columns). */
export interface RuleColumn {
	id: number;
	name: string;
	datatype: string;
	is_multiple: boolean;
	enum_values?: string[];
}

/** Rule fields for the library's custom columns (#974); ids are cc_<column id>. */
export function customFieldDefs(columns: RuleColumn[] | null | undefined): FieldDef[] {
	return (columns ?? []).map((c): FieldDef => {
		const base = { id: `cc_${c.id}`, label: c.name };
		switch (c.datatype) {
			case 'bool':
				return { ...base, type: 'integer', kind: 'choice', operators: ['equal', 'not_equal'], choices: YES_NO };
			case 'int':
			case 'float':
				return { ...base, type: 'double', kind: 'number', operators: [...NUMBER_OPS, 'is_empty', 'is_not_empty'] };
			case 'rating':
				return {
					...base,
					type: 'integer',
					kind: 'choice',
					operators: NUMBER_OPS,
					choices: STARS
				};
			case 'datetime':
				return { ...base, type: 'date', kind: 'date', operators: DATE_OPS, placeholder: '30 or 2024-01-15', hint: 'Days ago, or YYYY-MM-DD' };
			case 'enumeration':
				return {
					...base,
					type: 'string',
					kind: 'text',
					operators: ['equal', 'not_equal', ...(c.enum_values?.length ? LIST_OPS : []), 'is_empty', 'is_not_empty'],
					values: c.enum_values?.length ? c.enum_values : undefined
				};
			case 'text':
				return { ...base, type: 'string', kind: 'text', operators: PICK_OPS, values: 'search' };
			default:
				return { ...base, type: 'string', kind: 'text', operators: TEXT_OPS };
		}
	});
}

/** Make custom column fields known to validation and normalizing; returns them. */
export function registerCustomFields(columns: RuleColumn[] | null | undefined): FieldDef[] {
	const defs = customFieldDefs(columns);
	for (const f of defs) FIELD_BY_ID.set(f.id, f);
	return defs;
}

export const OPERATOR_LABELS: Record<string, string> = {
	equal: 'is',
	not_equal: 'is not',
	in: 'is any of',
	not_in: 'is none of',
	contains: 'contains',
	not_contains: "doesn't contain",
	begins_with: 'begins with',
	not_begins_with: "doesn't begin with",
	ends_with: 'ends with',
	not_ends_with: "doesn't end with",
	is_empty: 'is empty',
	is_not_empty: 'is not empty',
	less: 'less than',
	less_or_equal: 'at most',
	greater: 'more than',
	greater_or_equal: 'at least',
	newer_than: 'within the last / since',
	older_than: 'more than … ago / before'
};

const NO_VALUE = new Set(['is_empty', 'is_not_empty', 'is_null', 'is_not_null']);

export function needsValue(operator: string): boolean {
	return !NO_VALUE.has(operator);
}

const EXACT = new Set(['equal', 'not_equal']);

/** 'is' and 'is not' compare the whole value; the others take part of one. */
export function isExact(operator: string): boolean {
	return EXACT.has(operator);
}

/** Whether a rule holds a list of values: 'is any of' and 'is none of', where the editor can pick them. */
export function takesList(f: FieldDef, operator: string): boolean {
	return !!f.values && LIST_OPS.includes(operator);
}

/** The value to start with after changing a rule's operator. */
export function valueFor(rule: MagicShelfRule, operator: string): MagicShelfRule['value'] {
	const f = FIELD_BY_ID.get(rule.id);
	if (!f || !needsValue(operator)) return null;
	const v = rule.value;
	if (takesList(f, operator)) {
		if (Array.isArray(v)) return v;
		// Part of a name ("contains lgbt") is not a value to pick.
		return isExact(rule.operator) && String(v ?? '').trim() ? [String(v)] : [];
	}
	if (Array.isArray(v)) return v[0] ?? '';
	return v ?? newRule(rule.id).value;
}

export function isGroup(r: MagicShelfRule | MagicShelfRuleGroup): r is MagicShelfRuleGroup {
	return 'condition' in r;
}

export function newRule(fieldId = 'title'): MagicShelfRule {
	const f = FIELD_BY_ID.get(fieldId)!;
	return {
		id: f.id,
		field: f.id,
		type: f.type,
		input: f.kind === 'choice' ? 'select' : 'text',
		operator: f.operators[0],
		value: f.kind === 'choice' ? (f.choices?.[0]?.value ?? null) : ''
	};
}

export function newGroup(): MagicShelfRuleGroup {
	return { condition: 'AND', rules: [newRule()] };
}

/** The first problem with a group, or '' when it can be sent. */
export function validateGroup(group: MagicShelfRuleGroup): string {
	if (!group.rules.length) return 'Every group needs at least one rule.';
	for (const r of group.rules) {
		const problem = isGroup(r) ? validateGroup(r) : validateRule(r);
		if (problem) return problem;
	}
	return '';
}

function validateRule(rule: MagicShelfRule): string {
	const f = FIELD_BY_ID.get(rule.id);
	if (!f) return `Unknown field "${rule.id}".`;
	if (!needsValue(rule.operator)) return '';
	if (takesList(f, rule.operator))
		return Array.isArray(rule.value) && rule.value.length ? '' : `${f.label}: pick at least one value.`;
	const v = rule.value === null ? '' : String(rule.value).trim();
	if (v === '') return `${f.label}: enter a value.`;
	if (f.kind === 'date' && !/^\d+$/.test(v) && !/^\d{4}-\d{2}-\d{2}$/.test(v))
		return `${f.label}: use a number of days or YYYY-MM-DD.`;
	if (f.kind === 'number' && !Number.isFinite(Number(v))) return `${f.label}: enter a number.`;
	return '';
}

/** A copy ready to send: numbers as numbers, no values on is_empty style operators. */
export function cleanGroup(group: MagicShelfRuleGroup): MagicShelfRuleGroup {
	return {
		condition: group.condition,
		rules: group.rules.map((r) => {
			if (isGroup(r)) return cleanGroup(r);
			const f = FIELD_BY_ID.get(r.id);
			if (!f) return r;
			let value = r.value;
			if (!needsValue(r.operator)) value = null;
			else if (Array.isArray(value)) value = value.map((v) => v.trim()).filter(Boolean);
			else if (f.kind === 'number' || f.kind === 'choice') value = Number(value);
			else value = String(value ?? '').trim();
			return { ...r, field: r.id, type: f.type, value };
		})
	};
}

/**
 * Stored rules (possibly written by the classic QueryBuilder editor) as an editable copy,
 * or null when they use something this editor can't represent (unknown fields, list values).
 */
export function normalizeGroup(raw: unknown): MagicShelfRuleGroup | null {
	if (!raw || typeof raw !== 'object') return null;
	const g = raw as { condition?: unknown; rules?: unknown };
	if (!Array.isArray(g.rules) || !g.rules.length) return null;
	const condition = String(g.condition ?? 'AND').toUpperCase();
	if (condition !== 'AND' && condition !== 'OR') return null;
	const rules: (MagicShelfRule | MagicShelfRuleGroup)[] = [];
	for (const r of g.rules as unknown[]) {
		if (!r || typeof r !== 'object') return null;
		if ('condition' in r) {
			const sub = normalizeGroup(r);
			if (!sub) return null;
			rules.push(sub);
			continue;
		}
		const rule = r as Partial<MagicShelfRule> & { value?: unknown };
		const f = FIELD_BY_ID.get(String(rule.id ?? rule.field ?? ''));
		if (!f || typeof rule.operator !== 'string') return null;
		if (takesList(f, rule.operator)) {
			const list = (Array.isArray(rule.value) ? rule.value : [rule.value]).filter((x) => x !== null && x !== undefined && x !== '');
			if (!list.every((x) => typeof x === 'string')) return null;
			rules.push({ id: f.id, field: f.id, type: f.type, input: rule.input ?? 'text', operator: rule.operator, value: [...new Set(list)] });
			continue;
		}
		const v = rule.value;
		if (v !== null && v !== undefined && typeof v !== 'string' && typeof v !== 'number') return null;
		// Shelf choices are filled in at run time, so only fixed choice lists are checked here.
		if (needsValue(rule.operator) && f.kind === 'choice' && f.choices?.length && !f.choices.some((c) => c.value === Number(v)))
			return null;
		rules.push({
			id: f.id,
			field: f.id,
			type: f.type,
			input: rule.input ?? (f.kind === 'choice' ? 'select' : 'text'),
			operator: rule.operator,
			value: needsValue(rule.operator) ? (f.kind === 'choice' ? Number(v) : (v ?? '')) : null
		});
	}
	return { condition, rules };
}
