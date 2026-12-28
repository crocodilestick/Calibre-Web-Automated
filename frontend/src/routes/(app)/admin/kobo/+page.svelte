<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import Section from '$lib/components/admin/Section.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import ConfigNumber from '$lib/components/admin/config/ConfigNumber.svelte';
	import ConfigText from '$lib/components/admin/config/ConfigText.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaSelect from '$lib/components/admin/cwa/CwaSelect.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';

	let { data } = $props();
	const form = new ConfigForm(untrack(() => data.config));
	const off = $derived(!form.bool('features.kobo_sync'));
	// What the CWA plugin adds to KOReader, row by row.
	const PLUGIN = [
		{
			what: 'Highlights you make in KOReader',
			without: 'Copied to CWA when you export them. They arrive without their place in the book, so they show as a list in CWA and go nowhere else.',
			with: 'Synced by themselves, on the exact words. They show in the web reader, in Readest and in the Kobo’s own reader.'
		},
		{
			what: 'Highlights you make elsewhere',
			without: 'Don’t reach KOReader.',
			with: 'Appear in KOReader on the same words, with their note and colour. That includes those from the Kobo’s own reader.'
		},
		{
			what: 'Changing or deleting a highlight',
			without: 'Each export replaces the copy in CWA.',
			with: 'Changes sync both ways. One made offline waits for the next connection.'
		},
		{
			what: 'Signing in',
			without: 'Type the address, your username and a sync password on the e-reader.',
			with: 'Scan a QR code. The plugin fills in progress sync and the book catalog for you.'
		}
	];
	const noSubtitle = $derived(off || !Number(form.str('features.kobo_subtitle_column')));
</script>

<svelte:head><title>Kobo · Admin</title></svelte:head>

<ConfigNotices {form} />

<CwaSection {form} title="Kobo sync" description="Books, shelves and reading progress on Kobo e-readers, over Wi-Fi"
	keys={['features.kobo_sync', 'features.kobo_proxy', 'features.kobo_sync_magic_shelves', 'features.external_port']}>
	<div class="divide-y divide-line">
		<CwaToggle {form} key="features.kobo_sync" label="Kobo sync for this server" hint="Turning it on or off restarts CWA." />
		<CwaToggle {form} key="features.kobo_proxy" label="Keep the Kobo store working" hint="Passes on what CWA doesn’t handle to Kobo, so the store and books bought there stay on the device." disabled={off} />
		<CwaToggle {form} key="features.kobo_sync_magic_shelves" label="Sync magic shelves" hint="Magic shelves marked “Sync to Kobo” appear on the device as collections." disabled={off} />
	</div>
	<div class="mt-3">
		<ConfigNumber {form} key="features.external_port" label="Port for download links" placeholder="8083" disabled={off}
			hint="Only without a reverse proxy: the port in the address your Kobo uses. Set it if books don’t download or covers stay blank." />
	</div>
	<p class="mt-5 text-sm text-muted">Everyone connects their own Kobo from <a class="text-accent hover:underline" href="{base}/settings#kobo">their profile</a>. Sending progress on to Hardcover is under <a class="text-accent hover:underline" href="{base}/admin/hardcover">Hardcover</a>.</p>
</CwaSection>

<CwaSection {form} title="Book details from your columns" description="Fill in details on the Kobo from Calibre custom columns"
	keys={['features.kobo_pages_column', 'features.kobo_words_column', 'features.kobo_subtitle_column', 'features.kobo_subtitle_prefix', 'features.kobo_subtitle_suffix']}>
	<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
		<CwaSelect {form} key="features.kobo_pages_column" label="Page count" options={form.choices('features.kobo_pages_column')} hint="A column of whole numbers." disabled={off} />
		<CwaSelect {form} key="features.kobo_words_column" label="Word count" options={form.choices('features.kobo_words_column')} hint="A column of whole numbers." disabled={off} />
		<div class="sm:col-span-2 sm:w-[calc(50%-1rem)]">
			<CwaSelect {form} key="features.kobo_subtitle_column" label="Subtitle" options={form.choices('features.kobo_subtitle_column')} hint="A text column." disabled={off} />
		</div>
		<ConfigText {form} key="features.kobo_subtitle_prefix" label="Text before the subtitle" disabled={noSubtitle} />
		<ConfigText {form} key="features.kobo_subtitle_suffix" label="Text after the subtitle" disabled={noSubtitle} />
	</div>
</CwaSection>

<Section id="koreader-plugin" title="Why there’s a KOReader plugin"
	description="The Kobo’s own reader never needs one. This is only for people who also read in KOReader">
	<div class="flex flex-col gap-5 text-sm">
		<p class="text-muted">
			KOReader can sync your place in a book by itself, but not your highlights. Its export sends the words without
			saying where they are in the book. The CWA plugin sends the exact place, so a highlight can appear on the same words everywhere.
		</p>
		<dl class="divide-y divide-line border-y border-line">
			{#each PLUGIN as row (row.what)}
				<div class="grid gap-x-6 gap-y-2 py-3 sm:grid-cols-3">
					<dt class="font-semibold">{row.what}</dt>
					<dd class="text-muted"><span class="block text-xs text-subtle">Without the plugin</span>{row.without}</dd>
					<dd><span class="block text-xs text-subtle">With the plugin</span>{row.with}</dd>
				</div>
			{/each}
		</dl>
		<p class="text-muted">
			Your place in a book, the book catalog, the Send to device shelf and reading history work without it.
			PDFs don’t sync highlights either way: the Kobo’s own reader can’t highlight them.
		</p>
		<p class="text-muted">
			While “Keep the Kobo store working” is on, the Kobo asks Kobo’s servers for highlights, so those made elsewhere
			don’t appear in its own reader.
		</p>
		<a class="btn-outline self-start" href="{base}/settings/koreader#pair">Get the plugin</a>
	</div>
</Section>
