<script lang="ts">
	import { untrack } from 'svelte';
	import { adminServer, type LdapImportResult } from '$lib/api/admin';
	import CalibreSetup from '$lib/components/admin/CalibreSetup.svelte';
	import ConfirmDialog from '$lib/components/admin/ConfirmDialog.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import ConfigPath from '$lib/components/admin/config/ConfigPath.svelte';
	import ConfigText from '$lib/components/admin/config/ConfigText.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';
	import { totalLabel } from '$lib/labels';
	import { Task, humanize } from '$lib/task.svelte';

	let { data } = $props();
	const info = $derived(data.info);
	const config = untrack(() => data.config && new ConfigForm(data.config));

	const power = new Task();
	let ask = $state<'restart' | 'shutdown' | null>(null);
	let stopped = $state<'restarting' | 'shutting_down' | null>(null);

	async function run(action: 'restart' | 'shutdown') {
		const r = await power.run(() => (action === 'restart' ? adminServer.restart() : adminServer.shutdown()));
		if (r) stopped = r.status;
		if (r?.status === 'restarting') {
			// Reload once the server answers again.
			const started = Date.now();
			const poll = setInterval(async () => {
				if (Date.now() - started > 120000) return clearInterval(poll);
				try {
					await adminServer.info();
					clearInterval(poll);
					location.reload();
				} catch {
					/* still down */
				}
			}, 3000);
		}
	}

	const ldap = new Task();
	let ldapResult = $state<LdapImportResult | null>(null);
	async function importLdap() {
		const r = await ldap.run(() => adminServer.ldapImport());
		if (r) ldapResult = r;
	}

	const stats = $derived(Object.entries(info.stats));
	// Calibre-Web's self-updater is always off in CWA (a new image is the update), so its chip says nothing.
	const features = $derived(Object.entries(info.features).filter(([k]) => k !== 'updater'));
	const FEATURE_LABELS: Record<string, string> = {
		gdrive: 'Google Drive', gmail: 'Gmail', ldap: 'LDAP', oauth: 'OAuth', rar: 'RAR (CBR comics)'
	};
	const packages = $derived([
		['Calibre-Web Automated', info.packages.calibre_web_automated],
		['Calibre', info.packages.calibre],
		['Kepubify', info.packages.kepubify]
	]);
</script>

<svelte:head><title>Server · Admin</title></svelte:head>

<Section title="Library" description={info.library_dir ? `Calibre library at ${info.library_dir}` : 'No library configured'}>
	<dl class="grid grid-cols-2 gap-4 sm:grid-cols-5">
		{#each stats as [k, v] (k)}
			<div>
				<dt class="eyebrow">{totalLabel(k)}</dt>
				<dd class="font-serif text-3xl tabular-nums">{Number(v).toLocaleString()}</dd>
			</div>
		{/each}
	</dl>
</Section>

<Section title="Server" description="Restart to apply settings that need it; shutting down stops CWA until the container restarts">
	{#snippet actions()}
		<button class="btn-outline" disabled={power.busy || !!stopped} onclick={() => (ask = 'restart')}>Restart</button>
		<button class="btn-outline border-danger text-danger" disabled={power.busy || !!stopped} onclick={() => (ask = 'shutdown')}>Shut down</button>
	{/snippet}
	{#if power.error}<Notice kind="error">{power.error}</Notice>{/if}
	{#if stopped === 'restarting'}<Notice>Restarting… this page reloads when the server is back.</Notice>{/if}
	{#if stopped === 'shutting_down'}<Notice>The server is shutting down. It stays offline until it is started again.</Notice>{/if}
	<dl class="grid grid-cols-1 gap-x-8 gap-y-1 text-sm sm:grid-cols-2">
		{#each packages as [k, v] (k)}
			<div class="flex justify-between gap-3 border-b border-line/60 py-1.5"><dt class="text-muted">{k}</dt><dd class="min-w-0 truncate font-mono text-xs">{v || '—'}</dd></div>
		{/each}
	</dl>
</Section>

{#if config}
	<ConfigNotices form={config} />
	<CwaSection form={config} title="Address and HTTPS" description="How browsers reach CWA. Saving a change restarts it" keys={['server.certfile', 'server.keyfile', 'server.trusted_hosts']}>
		{#if config.str('server.port')}
			<p class="mb-5 text-sm text-muted">CWA listens on port <span class="font-mono text-fg">{config.str('server.port')}</span>. Change it with <code>CWA_PORT_OVERRIDE</code> in the environment.</p>
		{/if}
		<h3 class="eyebrow mb-1">HTTPS without a reverse proxy</h3>
		<p class="mb-3 text-xs text-subtle">Behind a proxy that handles HTTPS, leave both empty.</p>
		<div class="grid grid-cols-1 gap-x-8 gap-y-5 sm:grid-cols-2">
			<ConfigPath form={config} key="server.certfile" label="Certificate" hint="The full chain, such as Let’s Encrypt’s fullchain.pem. With cert.pem alone, some devices refuse to connect." />
			<ConfigPath form={config} key="server.keyfile" label="Private key" hint="Such as Let’s Encrypt’s privkey.pem." />
		</div>
		<h3 class="eyebrow mt-6 mb-3">Other sites</h3>
		<ConfigText form={config} key="server.trusted_hosts" label="Sites CWA’s pages may load from" placeholder="https://fonts.example.com, https://cdn.example.com"
			hint="Comma-separated. Browsers block everything else. Only needed if you add your own scripts, fonts or styles." />
	</CwaSection>
{/if}

{#if data.calibre?.available}
	<CalibreSetup initial={data.calibre} onrestart={() => (ask = 'restart')} />
{/if}

{#if data.ldap}
	<Section title="LDAP users" description="Create accounts for members of the configured LDAP group; existing names are skipped">
		{#snippet actions()}
			<button class="btn-outline" disabled={ldap.busy} onclick={importLdap}>{ldap.busy ? 'Importing…' : 'Import now'}</button>
		{/snippet}
		{#if ldap.error}<Notice kind="error">{ldap.error}</Notice>{/if}
		{#if ldapResult}
			<Notice kind="success">{ldapResult.imported} imported, {ldapResult.skipped} skipped.</Notice>
			{#if ldapResult.failures.length}
				<ul class="text-sm">
					{#each ldapResult.failures as f, i (i)}<li class="text-danger">{f.user}: {f.message}</li>{/each}
				</ul>
			{/if}
		{/if}
	</Section>
{/if}

<Section title="Features" description="Optional components; struck through means not available in this install">
	<ul class="flex flex-wrap gap-2">
		{#each features as [k, on] (k)}
			<li class="chip {on ? 'border-success/60 text-success' : 'text-subtle line-through'}" title={on ? 'Available' : 'Not available in this install'}>{FEATURE_LABELS[k] ?? humanize(k)}</li>
		{/each}
	</ul>
</Section>

<Section title="Versions" description="Python packages and runtime">
	<dl class="grid grid-cols-1 gap-x-8 text-sm sm:grid-cols-2">
		{#each Object.entries(info.versions) as [k, v] (k)}
			<div class="flex justify-between gap-3 border-b border-line/60 py-1.5"><dt class="shrink-0 text-muted">{k}</dt><dd class="min-w-0 truncate text-right font-mono text-xs">{v}</dd></div>
		{/each}
	</dl>
</Section>

<ConfirmDialog bind:open={() => ask === 'restart', (v) => !v && (ask = null)} title="Restart the server?" confirmLabel="Restart" onconfirm={() => run('restart')}>
	Everyone is disconnected for a few seconds while CWA restarts.
</ConfirmDialog>
<ConfirmDialog bind:open={() => ask === 'shutdown', (v) => !v && (ask = null)} title="Shut the server down?" confirmLabel="Shut down" danger onconfirm={() => run('shutdown')}>
	CWA stops and stays offline until the server or container is started again from outside.
</ConfirmDialog>
