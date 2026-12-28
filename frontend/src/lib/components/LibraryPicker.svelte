<script lang="ts" module>
	const KEY = 'cwa-add-to';

	function remembered(): number[] | null {
		try {
			const ids = JSON.parse(localStorage.getItem(KEY) ?? 'null');
			return Array.isArray(ids) ? ids.filter((i) => Number.isInteger(i)) : null;
		} catch {
			return null;
		}
	}
</script>

<script lang="ts">
	// "Add to": which libraries a new book goes into. Starts with your own, or what you chose last
	// time. Shows nothing, and leaves value undefined, when there is nothing to choose.
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { libraryLabel } from '$lib/state/library';
	import { session } from '$lib/state/session.svelte';

	let { value = $bindable(), disabled = false }: { value?: number[]; disabled?: boolean } = $props();

	const targets = $derived(session.user?.library_targets ?? []);
	const shown = $derived(targets.length > 1 || targets.some((t) => t.kind === 'shared'));
	let picked = $state<number[]>(start());
	const asked = $derived(targets.filter((t) => t.asks && picked.includes(t.id)).map((t) => t.name));

	function start() {
		const known = new Set((session.user?.library_targets ?? []).map((t) => t.id));
		const before = remembered()?.filter((i) => known.has(i));
		return before?.length ? before : session.myLibrary ? [session.myLibrary.id] : [];
	}

	$effect.pre(() => {
		value = shown ? picked : undefined;
	});

	function toggle(id: number) {
		picked = picked.includes(id) ? picked.filter((i) => i !== id) : [...picked, id];
		try {
			localStorage.setItem(KEY, JSON.stringify(picked));
		} catch {
			// Storage blocked: asked afresh next time.
		}
	}
</script>

{#if shown}
	<fieldset class="min-w-0" {disabled}>
		<legend class="eyebrow mb-2">Add to<WikiHelp label="Add to" /></legend>
		<div class="flex flex-wrap gap-2">
			{#each targets as t (t.id)}
				<label
					class="chip cursor-pointer gap-2 px-3 py-1.5 text-sm has-checked:border-accent has-checked:bg-accent-soft has-checked:text-accent has-focus-visible:ring-2 has-focus-visible:ring-accent has-disabled:opacity-60"
				>
					<input type="checkbox" class="size-3.5 accent-accent" checked={picked.includes(t.id)} onchange={() => toggle(t.id)} />
					{libraryLabel(t)}
				</label>
			{/each}
		</div>
		{#if asked.length}
			<p class="mt-2 text-xs text-subtle">{asked.join(' and ')} will be asked first.</p>
		{:else if !picked.length}
			<p class="mt-2 text-xs text-subtle">In no library: you find it under All books.</p>
		{/if}
	</fieldset>
{/if}
