/** The form after a save: what the server returned, but any field changed while the save
 *  was running keeps what was typed. `sent` is the form as it was when the save began. */
export function keepTyping<T extends object>(sent: T, now: T, saved: T): T {
	const out = { ...saved };
	for (const key of Object.keys(saved) as (keyof T)[])
		if (JSON.stringify(now[key]) !== JSON.stringify(sent[key])) out[key] = now[key];
	return out;
}
