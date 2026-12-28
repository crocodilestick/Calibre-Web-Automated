<script lang="ts">
	// The book's details as a definition list; shared by the wide layout sketches.
	import { base } from '$app/paths';
	import type { BookDetail } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import Stars from '$lib/components/Stars.svelte';
	import { formatDate, seriesIndex } from '$lib/format';

	let { book, class: className = '', dtClass = 'text-subtle' }: { book: BookDetail; class?: string; dtClass?: string } = $props();

	function displayValue(value: unknown): string {
		if (typeof value === 'boolean') return value ? 'Yes' : 'No';
		if (value === null || value === undefined) return '';
		return String(value);
	}
</script>

<dl class={className}>
	{#if book.publishers.length}
		<div><dt class={dtClass}>Publisher</dt><dd>{#each book.publishers as p, i (p.id)}{i ? ', ' : ''}<a class="hover:text-accent" href="{base}/browse/publishers/{p.id}">{p.name}</a>{/each}</dd></div>
	{/if}
	{#if book.pubdate}<div><dt class={dtClass}>Published</dt><dd>{formatDate(book.pubdate)}</dd></div>{/if}
	{#if book.languages.length}
		<div><dt class={dtClass}>Language</dt><dd>{#each book.languages as lang, i (lang.id)}{i ? ', ' : ''}<a class="hover:text-accent" href="{base}/browse/languages/{lang.id}">{lang.name}</a>{/each}</dd></div>
	{/if}
	{#if book.formats.length}
		<div><dt class={dtClass}>Formats</dt><dd>{#each book.formats as f, i (f.format)}{i ? ', ' : ''}<a class="hover:text-accent" href="{base}/browse/formats/{f.format}">{f.format}</a>{/each}</dd></div>
	{/if}
	{#if book.date_added}<div><dt class={dtClass}>Added</dt><dd>{formatDate(book.date_added)}</dd></div>{/if}
	{#each book.custom_columns as column (column.id)}
		{#if column.datatype !== 'comments'}
			<div>
				<dt class={dtClass}>{column.name}</dt>
				<dd>
					{#if column.datatype === 'rating'}<Stars rating={Number(column.values[0]?.value ?? 0)} size={14} />
					{:else}{column.values.map((v) => displayValue(v.value) + (v.extra != null ? ` [${seriesIndex(v.extra)}]` : '')).join(', ')}{/if}
				</dd>
			</div>
		{/if}
	{/each}
	{#if book.identifiers.length}
		<div>
			<dt class={dtClass}>Links</dt>
			<dd class="flex flex-wrap gap-x-4 gap-y-1">
				{#each book.identifiers as ident (ident.type + ident.val)}
					{#if ident.url}<a class="inline-flex items-center gap-1 text-accent hover:underline" href={ident.url} target="_blank" rel="noopener noreferrer">{ident.label}<Icon name="external" size={12} /></a>
					{:else}<span class="text-subtle">{ident.label}: {ident.val}</span>{/if}
				{/each}
			</dd>
		</div>
	{/if}
</dl>
