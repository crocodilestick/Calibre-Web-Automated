<script lang="ts">
	import { shelves } from '$api';
	import ValueSearch from '$lib/components/shelves/ValueSearch.svelte';

	// Free-text list editor: type and press Enter (or the separator) to add a value.
	// With `suggest` it also lists what the library already has.
	let {
		values = $bindable([]),
		draft = $bindable(''),
		single = false,
		respell,
		id,
		placeholder = '',
		separator = ',',
		dirty = false,
		suggest,
		label = '',
		names = {},
		blocked,
		boxClass = 'ns-input',
		chipClass = 'ns-chip'
	}: {
		values: string[];
		/** What is typed and not added yet. */
		draft?: string;
		/** One value at most: a new one takes the place of the old. */
		single?: boolean;
		/** Names whose typed spelling counts: renaming “scifi” to “SciFi”. */
		respell?: string[];
		id: string;
		placeholder?: string;
		separator?: string;
		dirty?: boolean;
		/** The field whose values to suggest (GET /magic-shelves/values). */
		suggest?: string;
		/** What one value is called, for the list of suggestions. */
		label?: string;
		/** Languages are stored as codes: the names already known. */
		names?: Record<string, string>;
		/** Why a suggestion can't be picked. */
		blocked?: (value: string) => string | undefined;
		/** For pages outside the Night Shelf style. */
		boxClass?: string;
		chipClass?: string;
	} = $props();

	type Item = { value: string; label: string };

	let learned = $state<Record<string, string>>({});
	const nameOf = (value: string) => names[value] ?? learned[value] ?? value;
	const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

	// Codes that came from a metadata source or were typed: look their names up once.
	const asked = new Set<string>();
	$effect(() => {
		if (suggest !== 'language') return;
		for (const code of values) {
			if (nameOf(code) !== code || asked.has(code)) continue;
			asked.add(code);
			shelves.magic
				.values('language', code, { all: true })
				.then((res) => {
					const found = res.items.find((i) => i.value === code);
					if (found) learned[code] = found.label;
				})
				.catch(() => {}); // the chip then shows the code
		}
	});

	/** The value to store for typed text: as the library spells it, when it knows it. */
	function resolve(text: string, items: Item[]): string | null {
		const known = items.find((i) => same(i.label, text) || same(i.value, text));
		if (known) return respell?.some((n) => same(n, text)) ? text : known.value;
		if (suggest !== 'language') return text;
		return /^[a-z]{2,3}$/i.test(text) ? text.toLowerCase() : null; // a code; the server checks it
	}

	function commit(items: Item[] = []) {
		const next = single && draft.trim() ? [] : [...values];
		const left: string[] = [];
		for (const part of single ? [draft] : draft.split(separator)) {
			const text = part.trim();
			if (!text) continue;
			const value = resolve(text, items);
			if (value === null) left.push(text);
			else if (!next.some((v) => same(v, value))) next.push(value);
		}
		if (left.length && !next.length) return;
		if (single ? next.length : next.length !== values.length) values = next;
		draft = left.join(`${separator} `);
	}

	function choose([item]: Item[]) {
		learned[item.value] = item.label;
		values = values.some((v) => same(v, item.value))
			? values.filter((v) => !same(v, item.value))
			: [...(single ? [] : values), item.value];
		draft = '';
	}

	function onkeydown(e: KeyboardEvent, items: Item[] = []) {
		if ((e.key === separator && !single) || (e.key === 'Enter' && !suggest)) {
			e.preventDefault();
			commit(items);
		} else if (e.key === 'Backspace' && !draft && values.length) {
			values = values.slice(0, -1);
		}
	}
</script>

<div class="{boxClass} relative flex flex-wrap items-center gap-1.5 !py-1.5" class:is-dirty={dirty}>
	<!-- Not keyed by value: a metadata source can send the same tag twice. -->
	{#each values as value, i}
		<span class={chipClass}>
			{nameOf(value)}
			<button type="button" aria-label="Remove {nameOf(value)}" onclick={() => (values = values.filter((_, j) => j !== i))}>×</button>
		</span>
	{/each}
	{#if suggest}
		<ValueSearch
			{id}
			class="w-full bg-transparent py-1 outline-none placeholder:text-[var(--ns-ink-3,var(--cwa-subtle))]"
			rootClass="min-w-[8rem] flex-1"
			field={suggest}
			{label}
			operator="in"
			all={suggest === 'language'}
			addAll={false}
			placeholder={values.length ? '' : placeholder}
			value={draft}
			onchange={(v) => (draft = v)}
			chosen={values}
			{blocked}
			onchoose={choose}
			onenter={commit}
			onleave={commit}
			onkey={onkeydown}
		/>
	{:else}
		<input
			{id}
			class="min-w-[8rem] flex-1 bg-transparent py-1 outline-none placeholder:text-[var(--ns-ink-3,var(--cwa-subtle))]"
			placeholder={values.length ? '' : placeholder}
			bind:value={draft}
			onkeydown={(e) => onkeydown(e)}
			onblur={() => commit()}
		/>
	{/if}
</div>
