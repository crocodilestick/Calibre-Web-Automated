<script lang="ts">
	import type { RuleValues } from '$api';
	import { untrack } from 'svelte';

	// One field's values as chips with the number of books each would leave. With `excluded`, a
	// second tap leaves the value out and a third clears it.
	let {
		label,
		load,
		chosen,
		excluded,
		onchange,
		find,
		names = (v) => v
	}: {
		label: string;
		/** The values, most books first. A new function means the counts have changed. */
		load: (q: string, signal: AbortSignal) => Promise<RuleValues>;
		chosen: string[];
		excluded?: string[];
		onchange: (chosen: string[], excluded: string[]) => void;
		/** Offers a search box, and names it. */
		find?: string;
		/** What to call a chosen value the list doesn't have. */
		names?: (value: string) => string;
	} = $props();

	const FEW = 12;
	let q = $state('');
	let all = $state(false);
	let found = $state<RuleValues | null>(null);
	let failed = $state(false);

	$effect(() => {
		const [from, words] = [load, q.trim()];
		const stop = new AbortController();
		const wait = setTimeout(
			() =>
				from(words, stop.signal)
					.then((r) => {
						found = r;
						failed = false;
					})
					.catch(() => {
						if (!stop.signal.aborted) failed = true;
					}),
			untrack(() => found) ? 150 : 0
		);
		return () => {
			clearTimeout(wait);
			stop.abort();
		};
	});

	const items = $derived.by(() => {
		const shown = (found?.items ?? []).slice(0, all || q.trim() ? undefined : FEW);
		const picked = [...chosen, ...(excluded ?? [])];
		// A choice stays in sight, so it can be taken back.
		const missing = picked.filter((v) => !shown.some((i) => i.value === v));
		return [...missing.map((v) => found?.items.find((i) => i.value === v) ?? { value: v, label: names(v), count: 0 }), ...shown];
	});
	const more = $derived(!all && !q.trim() ? Math.max(0, (found?.items.length ?? 0) - FEW) : 0);
	const beyond = $derived(found ? found.total - found.items.length : 0);

	function tap(value: string) {
		const without = (list: string[]) => list.filter((v) => v !== value);
		if (excluded?.includes(value)) onchange(chosen, without(excluded));
		else if (!chosen.includes(value)) onchange([...chosen, value], excluded ?? []);
		else onchange(without(chosen), excluded ? [...excluded, value] : []);
	}
</script>

{#if find && (q || (found && found.total > FEW))}
	<input type="search" class="input mb-3 max-sm:text-base" placeholder={find} aria-label={find} bind:value={q} />
{/if}
<div class="flex flex-wrap gap-2" role="group" aria-label={label}>
	{#each items as item (item.value)}
		{@const on = chosen.includes(item.value)}
		{@const off = !!excluded?.includes(item.value)}
		<button
			type="button"
			class="inline-flex min-h-9 max-w-full items-center gap-1.5 rounded-full border px-3 py-1 text-left text-sm transition-colors {on
				? 'border-accent bg-accent font-medium text-accent-fg'
				: off
					? 'border-danger text-danger'
					: 'border-line bg-surface-2 hover:border-accent'}"
			aria-pressed={on || off}
			onclick={() => tap(item.value)}
		>
			{#if off}<span class="sr-only">Without</span>{/if}
			<span class="min-w-0 [overflow-wrap:anywhere] {off ? 'line-through' : ''}">{item.label}</span>
			{#if !off && (item.count || !on)}<span class="text-xs tabular-nums opacity-75">{item.count.toLocaleString()}</span>{/if}
		</button>
	{/each}
</div>
{#if failed}
	<p class="mt-2 text-sm text-danger" role="alert">The choices didn’t load.</p>
{:else if !found}
	<p class="text-sm text-subtle">Loading…</p>
{:else if !items.length}
	<p class="text-sm text-subtle">{q.trim() ? `Nothing matches “${q.trim()}”.` : 'None of these books has one.'}</p>
{:else if more}
	<button type="button" class="mt-2 min-h-9 text-sm text-accent hover:underline" onclick={() => (all = true)}>Show {more} more</button>
{:else if find && beyond > 0}
	<p class="mt-2 text-xs text-subtle">{beyond.toLocaleString()} more. Search to find them.</p>
{/if}
