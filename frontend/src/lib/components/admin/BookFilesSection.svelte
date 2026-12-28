<script lang="ts">
	import type { ConfigForm } from '$lib/config-form.svelte';
	import type { CwaForm } from '$lib/cwa-form.svelte';
	import Notice from './Notice.svelte';
	import Section from './Section.svelte';
	import CwaToggle from './cwa/CwaToggle.svelte';

	// Settings > Metadata > Book files. One subject, but one setting is CWA's and the other the
	// server's, so Save sends each to its own place.
	let { form, config }: { form: CwaForm; config: ConfigForm } = $props();

	const TITLE = 'Book files';
	const parts = $derived([
		{ form, keys: ['auto_metadata_enforcement'] },
		{ form: config, keys: ['features.embed_metadata'] }
	]);
	const count = (p: (typeof parts)[number]) => Object.keys(p.form.changes(p.keys)).length;
	const changed = $derived(parts.reduce((n, p) => n + count(p), 0));
	const tasks = $derived(parts.map((p) => p.form.task(TITLE)));
	const busy = $derived(tasks.some((t) => t.busy));
	const error = $derived(tasks.map((t) => t.error).filter(Boolean).join(' '));

	async function save() {
		for (const p of parts) if (count(p)) await p.form.save(TITLE, p.keys);
	}
</script>

<Section title="Book files" description="Keep the metadata inside each book file in step with the library">
	{#snippet actions()}
		{#if changed}
			<button type="button" class="btn-ghost" disabled={busy} onclick={() => parts.forEach((p) => p.form.discard(p.keys))}>Discard</button>
		{/if}
		<button type="button" class="btn-primary" disabled={!changed || busy} onclick={save}>
			{busy ? 'Saving…' : changed ? `Save ${changed} change${changed === 1 ? '' : 's'}` : 'Saved'}
		</button>
	{/snippet}
	{#if error}<Notice kind="error">{error}</Notice>{/if}
	{#if !changed && !error && tasks.some((t) => t.done)}<Notice kind="success">Saved.</Notice>{/if}
	<div class="divide-y divide-line">
		<CwaToggle {form} key="auto_metadata_enforcement" label="Write metadata and covers into book files" hint="Edits made in the web app are written into the EPUB or AZW3 file itself, so e-readers show them too. Other formats are left as they are." />
		<CwaToggle form={config} key="features.embed_metadata" label="Add metadata when a book leaves CWA" hint="Downloads, conversions and emailed books carry the library’s current details, in every format Calibre can write except PDF. The file in the library isn’t touched." />
	</div>
</Section>
