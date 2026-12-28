<script lang="ts">
	import { metadataManager, type ManagedField, type RuleImport } from '$api';
	import { count } from './fields';
	import ManagerDialog from './ManagerDialog.svelte';
	import { sayError } from './notice.svelte';

	// The rules to and from a file. A file is read first and says what it would do.
	let { field, total, ondone }: { field: ManagedField; total: number; ondone: (r: RuleImport) => void } = $props();

	let picker = $state<HTMLInputElement>();
	let open = $state(false);
	let text = '';
	let name = $state('');
	let plan = $state<RuleImport | null>(null);
	let saving = $state(false);

	async function read(file: File | undefined) {
		if (!file) return;
		try {
			text = await file.text();
			name = file.name;
			plan = await metadataManager.rules.readFile(field, text);
			open = true;
		} catch (e) {
			sayError(e);
		} finally {
			if (picker) picker.value = '';
		}
	}

	async function save() {
		if (saving) return;
		saving = true;
		try {
			const r = await metadataManager.rules.import(field, text);
			ondone(r.imported);
		} catch (e) {
			sayError(e);
		} finally {
			saving = false;
			open = false;
		}
	}
	const news = $derived((plan?.added ?? 0) + (plan?.replaced ?? 0));
</script>

<section aria-labelledby="mr-file">
	<h2 id="mr-file" class="mb-2 font-serif text-xl">Rules as a file</h2>
	<p class="text-xs text-subtle">A CSV file: the old name first, then the new ones. Files from Calibre-Web NextGen work too.</p>
	<div class="mt-3 flex flex-wrap gap-2">
		<button type="button" class="btn-outline min-h-9 py-1.5" onclick={() => picker?.click()}>Import…</button>
		{#if total}<a class="btn-outline min-h-9 py-1.5" href={metadataManager.rules.exportUrl(field)} download>Export</a>{/if}
	</div>
	<input bind:this={picker} type="file" accept=".csv,.tsv,.txt,.json" class="hidden" aria-label="Rules file" onchange={(e) => read(e.currentTarget.files?.[0])} />
</section>

<ManagerDialog bind:open eyebrow="Import rules" title={name} onsubmit={save}>
	{#if plan}
		<ul class="space-y-1 text-sm">
			<li>{count(plan.added, 'new rule')}</li>
			{#if plan.replaced}<li>{count(plan.replaced, 'rule changes', 'rules change')} from what you have now</li>{/if}
			{#if plan.same}<li class="text-subtle">{count(plan.same, 'rule')} you have already</li>{/if}
		</ul>
		{#if plan.skipped_total}
			<p class="mt-4 text-sm text-danger">{count(plan.skipped_total, 'line')} can't be used:</p>
			<ul class="mt-1 space-y-0.5 text-xs text-muted [overflow-wrap:anywhere]">
				{#each plan.skipped as s (s.line)}<li>Line {s.line}: {s.name ? `“${s.name}”, ` : ''}{s.why}</li>{/each}
				{#if plan.skipped_total > plan.skipped.length}<li>and {plan.skipped_total - plan.skipped.length} more</li>{/if}
			</ul>
		{/if}
		<p class="mt-4 text-xs text-subtle">Books in the library don't change until you say so.</p>
	{/if}
	{#snippet footer()}
		<button type="button" class="btn-ghost" onclick={() => (open = false)}>Cancel</button>
		<button type="submit" class="btn-primary" disabled={saving || !news}>Import {count(news, 'rule')}</button>
	{/snippet}
</ManagerDialog>
