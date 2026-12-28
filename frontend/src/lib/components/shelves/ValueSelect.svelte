<script lang="ts">
	import { shelves, type RuleValues } from '$api';

	// A rule value picked from a short list: the library's own (languages, formats) or a fixed one.
	let {
		field,
		fixed,
		value,
		onchange
	}: { field: string; fixed?: string[]; value: string; onchange: (value: string) => void } = $props();

	let found = $state<RuleValues['items'] | null>(null);
	let failed = $state(false);
	const options = $derived(fixed ? fixed.map((v) => ({ value: v, label: v, count: null })) : (found ?? []));
	// Older rules may say "pdf"; the server ignores case here too.
	const current = $derived(options.find((o) => o.value.toLowerCase() === value.trim().toLowerCase()));

	$effect(() => {
		if (fixed) return;
		const ctrl = new AbortController();
		shelves.magic
			.values(field, '', { signal: ctrl.signal })
			.then((res) => (found = res.items))
			.catch(() => {
				if (!ctrl.signal.aborted) failed = true;
			});
		return () => ctrl.abort();
	});
</script>

{#if failed}
	<input class="input" aria-label="Value" {value} oninput={(e) => onchange(e.currentTarget.value)} />
	<span class="mt-1 block text-xs text-subtle">The list didn’t load. Type the value instead.</span>
{:else}
	<select
		class="input"
		aria-label="Value"
		value={current?.value ?? value}
		onchange={(e) => onchange(e.currentTarget.value)}
	>
		{#if !value}
			<option value="" disabled>{fixed || found ? 'Choose…' : 'Loading…'}</option>
		{:else if !current}
			<!-- Kept as it is: a rule may name something the library doesn't have yet. -->
			<option {value}>{value}{fixed || found ? ' (not in your library)' : ''}</option>
		{/if}
		{#each options as o (o.value)}
			<option value={o.value}>{o.label}{o.count === null ? '' : ` (${o.count.toLocaleString()})`}</option>
		{/each}
	</select>
{/if}
