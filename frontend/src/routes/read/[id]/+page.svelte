<script lang="ts">
	import AudioReader from './AudioReader.svelte';
	import FlowReader from './FlowReader.svelte';
	import PageReader from './PageReader.svelte';
	import PdfReader from './PdfReader.svelte';

	let { data } = $props();
	const book = $derived(data.book);
</script>

{#key book ? `${book.book_id}-${book.format}` : 'none'}
	{#if book?.format === 'PDF'}<PdfReader {book} />{:else if book?.kind === 'page'}<PageReader {book} />{:else if book?.kind === 'audio'}<AudioReader {book} />{:else}<FlowReader {data} />{/if}
{/key}
