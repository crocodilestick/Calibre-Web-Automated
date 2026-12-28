<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import type { CwaForm } from '$lib/cwa-form.svelte';

	// Format chips: on() says which are lit, locked() which can't be changed.
	let { form, key, label, hint, locked, on, lockNote, formats }: {
		form: CwaForm; key: string; label: string; hint: string;
		locked: (f: string) => boolean; on: (f: string) => boolean; lockNote: string;
		formats?: string[];
	} = $props();

	function toggle(fmt: string) {
		const cur = form.list(key);
		form.set(key, cur.includes(fmt) ? cur.filter((f) => f !== fmt) : [...cur, fmt]);
	}
</script>

<fieldset>
	<legend class="text-sm">{label}<WikiHelp {label} /></legend>
	<p class="mb-2 text-xs text-subtle">{hint}</p>
	<div class="flex flex-wrap gap-1.5">
		{#each formats ?? form.saved.options.formats as fmt (fmt)}
			{@const isOn = on(fmt)}
			<button type="button"
				class="chip uppercase disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:border-line disabled:hover:text-fg {isOn ? 'border-accent bg-accent-soft text-accent' : ''}"
				aria-pressed={isOn} disabled={locked(fmt)} title={locked(fmt) ? lockNote : undefined}
				onclick={() => toggle(fmt)}>{fmt}</button>
		{/each}
	</div>
</fieldset>
