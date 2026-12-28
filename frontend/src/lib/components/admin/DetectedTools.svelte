<script lang="ts">
	// Settings > Import > Conversion: what the server found, read only.
	// Nothing here is a setting: cps/paths.py looks on PATH and in the usual places on every use.
	import { onMount } from 'svelte';
	import { base } from '$app/paths';
	import { admin, type DetectedTools } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { translateServer } from '$lib/i18n';

	let result = $state<DetectedTools | null>(null);
	let error = $state('');
	let busy = $state(false);

	async function load() {
		busy = true;
		error = '';
		try {
			result = await admin.tools();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}
	onMount(load);

	const calibreMissing = $derived(!!result && !result.tools.find((t) => t.key === 'calibre')?.found);
</script>

<div class="mb-4" data-search="skip">
	<div class="mb-2 flex items-center gap-3">
		<p class="text-sm text-muted">Nothing to set: CWA looks for these each time it needs them.</p>
		<button type="button" class="btn-ghost ml-auto text-xs" disabled={busy} onclick={load}>{busy ? 'Checking…' : 'Check again'}</button>
	</div>
	{#if error}<Notice kind="error">{error}</Notice>{/if}
	{#if result}
		<ul class="divide-y divide-line rounded-md border border-line">
			{#each result.tools as t (t.key)}
				<li class="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-3 py-2 text-sm">
					<span class="w-28 font-medium">{t.label}</span>
					{#if t.found}
						<span class="text-success">Found{t.version ? ` · ${t.version}` : ''}</span>
						<span class="min-w-0 flex-1 truncate font-mono text-xs text-subtle" title={t.path}>{t.path}</span>
					{:else}
						<span class={t.key === 'calibre' ? 'text-danger' : 'text-muted'}>Not found</span>
						<span class="min-w-0 flex-1 text-xs text-subtle">Needed for: {translateServer(t.used_for)}</span>
					{/if}
				</li>
			{/each}
		</ul>
		{#if calibreMissing}
			<Notice kind="error">
				{#if result.pip_install}
					Calibre isn't installed. Install it from <a class="underline" href="{base}/admin/server">Settings › Server</a>; CWA uses it as soon as it's there.
				{:else}
					Calibre is missing, but the Docker image always ships it. Recreate the container from the current image.
				{/if}
			</Notice>
		{/if}
		{#each Object.entries(result.overrides_set ?? {}) as [name, value] (name)}
			<Notice kind="info">Set by the environment: <code>{name}={value}</code>. Remove it to let CWA find the tool itself.</Notice>
		{/each}
		<p class="mt-2 text-xs text-subtle">
			Somewhere unusual? Set {#each result.overrides as name, i (name)}{i ? ', ' : ''}<code>{name}</code>{/each} in the environment.
		</p>
	{/if}
</div>
