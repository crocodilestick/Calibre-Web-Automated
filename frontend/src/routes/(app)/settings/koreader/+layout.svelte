<script lang="ts">
	import { base } from '$app/paths';
	import { page } from '$app/state';
	import AdminNav from '$lib/components/admin/AdminNav.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import SubTabs from '$lib/components/admin/cwa/SubTabs.svelte';
	import KoreaderSwitch from '$lib/components/admin/KoreaderSwitch.svelte';

	let { data, children } = $props();
	const onDevices = $derived(page.url.pathname.endsWith('/koreader/devices'));
</script>

<!-- The KOReader tab of Settings for admins, so it is laid out like the other tabs
     (admin/+layout.svelte); everyone else reaches it from their own settings page. -->
<div class="mx-auto {data.settings ? 'max-w-5xl' : 'max-w-4xl'}">
	{#if data.settings}
		<p class="mb-1 text-xs font-semibold tracking-[0.2em] text-subtle uppercase">Settings</p>
		<AdminNav />
	{:else}
		<header class="mb-6">
			<a class="text-sm text-muted hover:underline" href="{base}/settings">← Your settings</a>
			<h1 class="mt-3 font-serif text-4xl">KOReader sync</h1>
			<p class="mt-2 text-sm text-muted">
				Read in KOReader, Readest or another app with KOReader sync, and carry on where you left off, here in the
				browser too.
			</p>
		</header>
	{/if}

	<SubTabs tabs={[
		{ href: '/settings/koreader', label: 'With the CWA plugin' },
		{ href: '/settings/koreader/manual', label: 'Without the plugin' },
		{ href: '/settings/koreader/apps', label: 'Readest and other apps' },
		{ href: '/settings/koreader/devices', label: 'Your devices' }
	]} />

	{#if !data.setup.enabled}
		{#if data.settings}
			<!-- Nothing here works before it is on, so the switch comes first. It lives under Your devices. -->
			{#if !onDevices}<KoreaderSwitch settings={data.settings} />{/if}
			<Notice>Sync is off, so the steps below wait until you switch it on and save.</Notice>
		{:else}
			<Notice kind="error"><strong>KOReader sync is turned off.</strong> Ask an administrator to turn it on under Settings → KOReader.</Notice>
		{/if}
	{/if}

	{@render children()}
</div>
