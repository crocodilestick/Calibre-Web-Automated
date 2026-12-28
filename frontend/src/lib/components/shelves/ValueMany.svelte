<script lang="ts">
	import { shelves, type RuleValues } from '$api';
	import ValueSearch from './ValueSearch.svelte';

	// The values of an "is any of" or "is none of" rule: a search box that adds, and a chip for each.
	let {
		field,
		load,
		label,
		name,
		fixed,
		free,
		values,
		onchange
	}: {
		field: string;
		/** Where the values come from: the whole library, unless it says otherwise. */
		load?: (q: string, signal: AbortSignal) => Promise<RuleValues>;
		label: string;
		name?: string;
		fixed?: string[];
		/** Whether text that is on no list may be added. */
		free: boolean;
		values: string[];
		onchange: (values: string[]) => void;
	} = $props();

	type Item = { value: string; label: string };

	let search = $state('');
	// The search found what was wanted, so leaving the box must not add the search text too.
	let used = $state(false);
	let names = $state<Record<string, string>>({});

	const same = (a: string, b: string) => a.toLowerCase() === b.toLowerCase();

	// Languages are stored as codes; their names come with the list.
	$effect(() => {
		if (field !== 'language') return;
		const ctrl = new AbortController();
		shelves.magic
			.values(field, '', { signal: ctrl.signal })
			.then((res) => (names = Object.fromEntries(res.items.map((i) => [i.value, i.label]))))
			.catch(() => {}); // the chips then show the codes
		return () => ctrl.abort();
	});

	function choose(items: Item[]) {
		used = true;
		const only = items.length === 1 && values.some((v) => same(v, items[0].value));
		if (only) return onchange(values.filter((v) => !same(v, items[0].value)));
		onchange([...values, ...items.map((i) => i.value).filter((n) => !values.some((v) => same(v, n)))]);
	}

	/** Add what is in the box, as the library spells it when it knows it. */
	function commit(items: Item[], leaving: boolean) {
		const text = search.trim();
		if (!text) return;
		const known = items.find((i) => same(i.label, text) || same(i.value, text));
		const value = known?.value ?? (free ? text : null);
		if (!(leaving && used) && value && !values.some((v) => same(v, value))) onchange([...values, value]);
		if (value || leaving) search = '';
		used = false;
	}
</script>

<ValueSearch
	{field}
	{load}
	{label}
	{name}
	{fixed}
	{free}
	operator="in"
	value={search}
	onchange={(v) => {
		search = v;
		used = false;
	}}
	chosen={values}
	onchoose={choose}
	onenter={(items) => commit(items, false)}
	onleave={(items) => commit(items, true)}
/>
{#if values.length}
	<ul class="mt-2 flex flex-wrap gap-1.5" aria-label="{name ?? label}: picked values">
		{#each values as v (v)}
			<li class="chip max-w-full gap-1 py-0.5 text-sm">
				<span class="min-w-0 break-words">{names[v] ?? v}</span>
				<button
					type="button"
					class="-mr-1 grid size-6 shrink-0 place-items-center text-subtle hover:text-danger"
					aria-label="Remove {names[v] ?? v}"
					onclick={() => onchange(values.filter((x) => x !== v))}>×</button
				>
			</li>
		{/each}
	</ul>
{/if}
