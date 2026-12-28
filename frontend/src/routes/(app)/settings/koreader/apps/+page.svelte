<script lang="ts">
	import AddDevice from '$lib/components/koreader/AddDevice.svelte';
	import CopyRow from '$lib/components/koreader/CopyRow.svelte';
	import Trouble from '$lib/components/koreader/Trouble.svelte';
	import Section from '$lib/components/admin/Section.svelte';

	let { data } = $props();
	const setup = $derived(data.setup);
	const more = $derived((data.devices?.passwords.length ?? 0) > 0);

	type App = 'readest' | 'other';
	const APPS: { key: App; label: string }[] = [
		{ key: 'readest', label: 'Readest' },
		{ key: 'other', label: 'Another app' }
	];
	let app = $state<App>('readest');
</script>

<svelte:head><title>Readest and other apps · CWA</title></svelte:head>

<Section id="devices" title="1. Create a sync password"
	description="Your reading app signs in with it instead of your CWA password">
	<div class="flex flex-col gap-4"><AddDevice enabled={setup.enabled} {more} /></div>
</Section>

<Section id="app" title="2. Set up your reading app">
	<div class="flex flex-col gap-4">
		<div class="flex flex-wrap gap-2" role="group" aria-label="Your reading app">
			{#each APPS as { key, label } (key)}
				<button type="button" class="btn-outline {app === key ? 'border-accent bg-accent-soft text-accent' : ''}"
					aria-pressed={app === key} onclick={() => (app = key)}>{label}</button>
			{/each}
		</div>
		{#if app === 'readest'}
			<p class="text-sm text-muted">
				Readest syncs highlights, notes, bookmarks, progress and read status with CWA, both ways. Readest calls
				the connection <strong>Grimmory</strong>, but CWA answers it; you don't need Grimmory.
			</p>
			{#if data.highlights}<CopyRow label="Server URL" value={data.highlights.readest_url} />{/if}
			<CopyRow label="Username" value={setup.username} />
			<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm" data-app={app}>
				<li>In Readest, open <strong>Settings → Integrations → Grimmory</strong>.</li>
				<li>
					Enter the URL above, your username and a <strong>sync password</strong> (step 1), then tap
					<strong>Connect</strong>.
				</li>
				<li>
					Open a book you downloaded from CWA. Readest finds it in your library by its file, so use the same
					file.
				</li>
			</ol>
		{:else}
			<CopyRow label="Server address" value={setup.sync_url} />
			<CopyRow label="Username" value={setup.username} />
			<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm" data-app={app}>
				<li>Look in the app's settings for <strong>KOReader sync</strong> or <strong>KOSync</strong>.</li>
				<li>Enter the server address, your username and your sync password.</li>
				<li>If it asks how to match books, choose <strong>binary</strong> or <strong>file content</strong>.</li>
				<li>If it can send the book's title and author (document metadata), turn that on.</li>
			</ol>
		{/if}
	</div>
</Section>

{#if app === 'readest'}
	<Section id="readest-place" title="If your Readest has no Grimmory option" folded>
		<div class="flex flex-col gap-4">
			<p class="text-sm text-muted">
				Readest's KOReader option syncs your place in each book, without highlights. Use one of the two, so they
				don't compete.
			</p>
			<CopyRow label="Server address" value={setup.sync_url} />
			<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm">
				<li>Open <strong>Settings → Integrations → KOReader Sync</strong>.</li>
				<li>
					Enter the server address, your username and your sync password, then tap <strong>Connect</strong>.
				</li>
				<li>Set <strong>Checksum Method</strong> to <strong>File Content</strong>.</li>
				<li>Turn on <strong>Send Document Metadata</strong>.</li>
			</ol>
		</div>
	</Section>
{/if}

<Trouble />
