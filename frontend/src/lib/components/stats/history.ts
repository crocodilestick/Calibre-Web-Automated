import { bookName, str } from '$lib/stats/shape';

/** One history row as Machinery's log shows it: what happened and how it ended. */
export function describe(service: string, r: Record<string, unknown>): { what: string; result: string; bad: boolean } {
	const yes = (v: unknown) => /^(true|1|yes)$/i.test(str(v));
	switch (service) {
		case 'imports':
			return { what: bookName(r.filename), result: yes(r.original_backed_up) ? 'original backed up' : 'imported', bad: false };
		case 'conversions': {
			const ok = !!str(r.end_format);
			return {
				what: `${bookName(r.filename)}: ${str(r.original_format).toUpperCase()} → ${str(r.end_format).toUpperCase() || '?'}`,
				result: ok ? 'converted' : 'failed',
				bad: !ok
			};
		}
		case 'enforcement': {
			const author = str(r.author);
			return { what: `${str(r.book_title)}${author && author !== 'Unknown' ? `, ${author}` : ''}`, result: str(r.trigger_type), bad: false };
		}
		case 'enforcement_paths':
			return { what: str(r.file_path), result: `book ${str(r.book_id)}`, bad: false };
		case 'epub_fixer': {
			const n = Number(r.num_of_fixes_applied) || 0;
			return { what: bookName(r.filename), result: `${n} fix${n === 1 ? '' : 'es'}` + (yes(r.manually_triggered) ? ', run by hand' : ''), bad: false };
		}
		case 'epub_fixer_fixes': {
			let fixes = str(r.fixes_applied);
			try {
				const list = JSON.parse(fixes);
				if (Array.isArray(list)) fixes = list.join(', ');
			} catch {
				/* plain text */
			}
			return { what: bookName(r.filename), result: fixes || 'no details', bad: false };
		}
		default:
			return { what: str(r.filename ?? r.book_title ?? ''), result: '', bad: false };
	}
}

/** "21:14" today, "Mon" this week, "3 Dec" before that. */
export function when(ts: unknown, now = new Date()): string {
	const s = str(ts);
	const t = Date.parse(s.replace(' ', 'T') + 'Z');
	if (!Number.isFinite(t)) return s;
	const d = new Date(t);
	const age = now.getTime() - t;
	if (s.slice(0, 10) === now.toISOString().slice(0, 10)) return s.slice(11, 16);
	if (age < 6 * 86_400_000) return d.toLocaleDateString(undefined, { weekday: 'short', timeZone: 'UTC' });
	return `${d.getUTCDate()} ${d.toLocaleDateString(undefined, { month: 'short', timeZone: 'UTC' })}`;
}
