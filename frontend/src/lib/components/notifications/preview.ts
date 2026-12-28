/** Fills in a message's {fields} the way the server does (_fill in cps/services/notification_events.py):
 * a name it doesn't know stays as typed, and a line that held only empty fields goes. */
export function fillText(text: string, fields: readonly string[], values: Record<string, string>): string {
	return text
		.split('\n')
		.map((line) => ({ line, filled: line.replace(/\{(\w+)\}/g, (all, name) => (fields.includes(name) ? (values[name] ?? '') : all)) }))
		.filter(({ line, filled }) => filled.trim() || !line.trim())
		.map(({ filled }) => filled)
		.join('\n')
		.trim();
}
