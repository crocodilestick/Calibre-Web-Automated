<script lang="ts">
	import { koreader, type KoreaderAddon, type KoreaderPart, type KoreaderSetup } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import PartPreview from './PartPreview.svelte';
	import bookends from '$lib/assets/koreader/bookends.webp';
	import bookshelf from '$lib/assets/koreader/bookshelf.webp';
	import lookPage from '$lib/assets/koreader/look-page.webp';
	import lookShelf from '$lib/assets/koreader/look-shelf.webp';
	import zenosHome from '$lib/assets/koreader/zenos-home.webp';
	import zenosLibrary from '$lib/assets/koreader/zenos-library.webp';
	import Notice from '$lib/components/admin/Notice.svelte';

	let { setup }: { setup: KoreaderSetup } = $props();

	const PARTS: { key: KoreaderPart; label: string; text: string; needs?: string; pictures: { src: string; caption: string }[] }[] = [
		{
			key: 'bookshelf',
			label: 'Bookshelf and Bookends',
			text: 'KOReader opens on shelves of your books, your CWA library among them. While you read, the page shows the title, the time left or whatever you like.',
			needs: 'Needs KOReader 2025.08 or newer.',
			pictures: [
				{ src: bookshelf, caption: 'Bookshelf: your books on shelves, the one you are reading on top' },
				{ src: bookends, caption: 'Bookends: details around the page while you read' }
			]
		},
		{
			key: 'look',
			label: 'The CWA look',
			text: 'Makes KOReader look like CWA: your books as coloured spines on a shelf, white by day and dark green at night. It dresses Bookshelf and Bookends and gives ZenOS its colour, so add those too or have them already.',
			pictures: [
				{ src: lookShelf, caption: 'Bookshelf with the CWA look' },
				{ src: lookPage, caption: 'A page with the CWA look' }
			]
		},
		{
			key: 'zenos',
			label: 'ZenOS',
			text: 'Makes KOReader simpler to use, with a tidy home page and clearer menus and settings.',
			needs: 'Needs KOReader 2026.03 or newer.',
			pictures: [
				{ src: zenosHome, caption: 'ZenOS: the home page' },
				{ src: zenosLibrary, caption: 'ZenOS: your library' }
			]
		}
	];

	let chosen = $state<KoreaderPart[]>([]);
	let busy = $state(false);
	let error = $state<string | null>(null);
	let missing = $state<KoreaderAddon[]>([]);
	let done = $state(false);

	const all = $derived(chosen.length === PARTS.length);

	const megabytes = (addons: KoreaderAddon[]) => Math.max(1, Math.round(addons.reduce((n, a) => n + a.size, 0) / 1e6));

	async function download() {
		busy = true;
		done = false;
		error = null;
		missing = [];
		try {
			const bundle = await koreader.prepareBundle(chosen);
			missing = bundle.missing;
			const link = document.createElement('a');
			link.href = bundle.url;
			link.download = bundle.filename;
			link.click();
			done = true;
		} catch (e) {
			error = e instanceof Error ? e.message : 'Something went wrong. Try again.';
		} finally {
			busy = false;
		}
	}
</script>

<fieldset class="flex flex-col gap-3 text-sm" disabled={busy}>
	<legend class="mb-3">Choose what else goes on your e-reader. Tap a picture to see it large.</legend>
	<div class="flex flex-wrap items-center gap-x-3 gap-y-2">
		<button type="button" class="btn-outline" onclick={() => (chosen = all ? [] : PARTS.map((part) => part.key))}>
			<Icon name={all ? 'x' : 'check'} size={16} />{all ? 'Clear all' : 'Select all (recommended)'}
		</button>
		<span class="min-w-0 basis-60 grow text-xs text-subtle">
			For KOReader 2026.03 or newer. Yours is under <strong>☰ → Help</strong> on the e-reader.
		</span>
	</div>
	{#each PARTS as part (part.key)}
		{@const addons = setup.extras[part.key]}
		<div
			class="flex flex-col gap-3 rounded-card border p-3 sm:flex-row sm:justify-between {chosen.includes(part.key)
				? 'border-accent'
				: 'border-line'}"
		>
			<label class="flex grow cursor-pointer items-start gap-3">
				<input type="checkbox" class="mt-0.5 size-4 shrink-0 accent-accent" value={part.key} bind:group={chosen} />
				<span>
					{part.label}
					<span class="mt-1 block text-muted">{part.text}</span>
					{#if part.needs}<span class="mt-1 block text-xs text-subtle">{part.needs}</span>{/if}
					{#if addons.length}
						<span class="block text-xs text-subtle">
							{addons.map((a) => `${a.name} ${a.version}`).join(', ')} · {megabytes(addons)} MB
						</span>
					{/if}
				</span>
			</label>
			<div class="shrink-0 pl-7 sm:pl-0"><PartPreview label={part.label} pictures={part.pictures} /></div>
		</div>
	{/each}
	<p class="text-xs text-subtle">
		Leave out plugins your e-reader already has, or an older version could replace yours.
	</p>
</fieldset>
<button type="button" class="btn-primary self-start" disabled={busy} onclick={download}>
	<Icon name="download" size={16} />{busy ? 'Getting it ready…' : chosen.length ? 'Download my choice' : 'Download the plugin'}
</button>
{#if error}
	<Notice kind="error">{error}</Notice>
{/if}
{#if missing.length}
	<Notice kind="error">
		<p>CWA couldn't fetch these from GitHub, so they aren't in the download. Get them there and copy them over the same way:</p>
		<ul class="mt-1 list-disc pl-5">
			{#each missing as addon (addon.name)}
				<li><a class="underline" href={addon.page} target="_blank" rel="noreferrer">{addon.name} {addon.version}</a></li>
			{/each}
		</ul>
	</Notice>
{:else if done}
	<p class="text-sm text-muted" role="status">Downloading. The steps below say where it goes.</p>
{/if}
{#if chosen.some((part) => setup.extras[part].length)}
	<p class="text-xs text-subtle">
		Bookshelf, Bookends and ZenOS are other people's free work. CWA fetches the versions it was tested with from
		their authors' GitHub, unchanged. Update them later from their own menus.
	</p>
{/if}
