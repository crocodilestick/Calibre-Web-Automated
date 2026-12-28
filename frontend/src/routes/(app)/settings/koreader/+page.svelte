<script lang="ts">
	import { base } from '$app/paths';
	import CopyRow from '$lib/components/koreader/CopyRow.svelte';
	import PluginDownload from '$lib/components/koreader/PluginDownload.svelte';
	import Section from '$lib/components/admin/Section.svelte';

	let { data } = $props();
	const setup = $derived(data.setup);
</script>

<svelte:head><title>KOReader sync · CWA</title></svelte:head>

<Section id="pair" title="1. Choose what to install"
	description="The CWA plugin pairs your e-reader by QR code, shows your whole library on it, and syncs your place, highlights and reading times">
	{#if !setup.enabled}
		<p class="text-sm text-muted">The plugin download appears here once KOReader sync is turned on.</p>
	{:else if setup.plugin.available}
		<div class="flex flex-col gap-4"><PluginDownload {setup} /></div>
	{:else}
		<p class="text-sm text-muted">
			This server has no download. Take the <code>{setup.plugin.folder}</code> folder from CWA's source code
			(<code>koreader/plugins</code>) instead.
		</p>
	{/if}
</Section>

<Section id="copy" title="2. Copy it to your e-reader">
	<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm">
		<li>
			Leave KOReader (<strong>Exit</strong> in its menu), then connect the e-reader to your computer. A Kindle
			doesn't show up there while KOReader is open.
		</li>
		<li>
			Extract the download and copy every folder in it into KOReader's <code>koreader/plugins</code> folder. On a
			Kobo that is <code>.adds/koreader/plugins</code>, a hidden folder.
		</li>
		<li>Eject the e-reader and open KOReader, on a Kindle from KUAL.</li>
	</ol>
</Section>

<Section id="finish" title="3. Finish on the e-reader">
	<div class="flex flex-col gap-4">
		<p class="rounded-md border border-accent bg-accent-soft px-4 py-3 text-sm">
			<strong class="block text-accent">Installed ZenOS? Finish its tutorial first</strong>
			Tap through its welcome screen and tutorial to the end. CWA's setup doesn't appear before that.
		</p>
		<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm">
			<li>
				If you added anything to the plugin, <strong>CWA - Setup Wizard</strong> opens. Tap <strong>Set up</strong>
				and KOReader restarts.
			</li>
			<li>
				KOReader offers to pair with CWA. Tap <strong>Pair</strong>. If it asks for an address, enter the plugin
				server address below.
			</li>
			<li>
				Scan the QR code with your phone and approve the device. Without a camera, open
				<a class="text-accent underline" href="{base}/pair">the pairing page</a> and type the code.
			</li>
		</ol>
		<CopyRow label="Plugin server address" value={setup.server_url} />
		<p class="text-xs text-subtle">
			Missed a question? Both are under <strong>Tools → CWA</strong> in KOReader.
		</p>
		<p class="text-xs text-subtle">
			The rest happens by itself, also what KOReader already knows about your reading: it fills
			<a class="text-accent underline" href="{base}/reading">My reading</a>. New versions of the plugin come over Wi-Fi.
		</p>
	</div>
</Section>
