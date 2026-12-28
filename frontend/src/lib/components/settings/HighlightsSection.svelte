<script lang="ts">
	// Every highlight the reader has (KOReader, Kobo and apps on the sync API), downloaded as one file.
	import { plural } from '$lib/i18n';
	import { koreader, type HighlightSummary } from '$api';
	import Section from '$lib/components/admin/Section.svelte';

	let summary = $state<HighlightSummary | null>(null);
	let failed = $state(false);

	$effect(() => {
		koreader
			.highlightSummary()
			.then((s) => (summary = s))
			.catch(() => (failed = true));
	});
</script>

<Section title="Highlights" description="Download every highlight and note you have made, grouped by book and chapter">
	{#if failed}
		<p class="text-sm text-muted">Your highlights could not be counted. The download still works.</p>
	{:else if summary && !summary.highlights}
		<p class="text-sm text-muted">
			No highlights yet. They arrive from KOReader's exporter, a Kobo, or a reading app that syncs with CWA.
		</p>
	{:else if summary}
		<p class="text-sm text-muted" data-testid="highlights-count">
			{plural(summary.highlights, 'highlight', 'highlights')} in {plural(summary.books, 'book', 'books')}.
		</p>
	{/if}
	{#if failed || summary?.highlights}
		<div class="mt-4 flex flex-wrap gap-2">
			<a class="btn-outline" href={koreader.highlightExportUrl('md')} download>Download Markdown</a>
			<a class="btn-outline" href={koreader.highlightExportUrl('csv')} download>Download CSV</a>
		</div>
		<p class="mt-3 text-xs text-subtle">
			Markdown opens in Obsidian, Notion or any notes app. CSV opens in Excel, Numbers or Google Sheets.
		</p>
	{/if}
</Section>
