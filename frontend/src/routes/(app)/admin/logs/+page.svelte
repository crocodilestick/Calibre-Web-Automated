<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { untrack } from 'svelte';
	import { ApiError } from '$api';
	import { adminServer, cwaInfo } from '$lib/api/admin';
	import LogViewer from '$lib/components/admin/LogViewer.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import ConfigNotices from '$lib/components/admin/config/ConfigNotices.svelte';
	import ConfigText from '$lib/components/admin/config/ConfigText.svelte';
	import CwaSection from '$lib/components/admin/cwa/CwaSection.svelte';
	import CwaSelect from '$lib/components/admin/cwa/CwaSelect.svelte';
	import CwaToggle from '$lib/components/admin/cwa/CwaToggle.svelte';
	import { ConfigForm } from '$lib/config-form.svelte';

	let { data } = $props();
	const config = new ConfigForm(untrack(() => data.config));
	const LEVELS = [
		{ value: '10', label: 'Debug', hint: 'Everything, for chasing a problem. Grows fast.' },
		{ value: '20', label: 'Info', hint: 'What CWA does, plus warnings and errors.' },
		{ value: '30', label: 'Warning', hint: 'Only what looks wrong, and errors.' },
		{ value: '40', label: 'Error', hint: 'Only what failed.' }
	];

	// "server:main" / "server:access" are Calibre-Web's logs; "cwa:<name>" CWA's run logs and archive.
	let source = $state('server:main');
	let lineCount = $state(200);
	let lines = $state<string[]>([]);
	let truncated = $state(false);
	let note = $state('');
	let error = $state('');
	let busy = $state(false);
	let cwaLogs = $state(data.cwaLogs);

	const size = (b: number) => (b > 1048576 ? `${(b / 1048576).toFixed(1)} MB` : `${Math.ceil(b / 1024)} KB`);

	async function load() {
		busy = true;
		error = '';
		note = '';
		const wanted = source;
		try {
			if (wanted.startsWith('server:')) {
				const r = await adminServer.logs(wanted.slice(7) as 'main' | 'access', lineCount);
				if (wanted !== source) return;
				lines = r.lines;
				truncated = r.truncated;
				if (r.source === 'memory')
					note = `CWA sends this log to the container output (docker logs). Shown here: the last ${(r.capacity ?? 5000).toLocaleString()} lines kept since the server started.`;
				else if (!r.enabled) note = 'This log is turned off below; it shows what was written before.';
			} else {
				const r = await cwaInfo.log(wanted.slice(4), lineCount);
				if (wanted !== source) return;
				lines = r.lines;
				truncated = r.truncated;
				cwaInfo.logs().then((l) => (cwaLogs = l.items)).catch(() => {});
			}
		} catch (e) {
			if (wanted !== source) return;
			lines = [];
			truncated = false;
			error = e instanceof ApiError ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	$effect(() => {
		void source;
		void lineCount;
		load();
	});
</script>

<svelte:head><title>Logs · Admin</title></svelte:head>

<Section title="Logs" description="The newest lines of the server and CWA service logs">
	{#snippet actions()}
		<button class="btn-outline" disabled={busy} onclick={load}>{busy ? 'Loading…' : 'Refresh'}</button>
	{/snippet}
	<div class="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-[1fr_auto]">
		<label class="min-w-0 text-sm">Log<WikiHelp label="Log" />
			<select class="input mt-1" bind:value={source}>
				<optgroup label="Calibre-Web">
					<option value="server:main">Main log</option>
					<option value="server:access">Access log</option>
				</optgroup>
				{#if cwaLogs.some((l) => l.kind === 'current')}
					<optgroup label="CWA runs">
						{#each cwaLogs.filter((l) => l.kind === 'current') as l (l.name)}
							<option value="cwa:{l.name}">{l.name} ({size(l.size_bytes)})</option>
						{/each}
					</optgroup>
				{/if}
				{#if cwaLogs.some((l) => l.kind === 'archive')}
					<optgroup label="CWA archive">
						{#each cwaLogs.filter((l) => l.kind === 'archive') as l (l.name)}
							<option value="cwa:{l.name}">{l.name} · {new Date(l.modified).toLocaleDateString()}</option>
						{/each}
					</optgroup>
				{/if}
			</select>
		</label>
		<label class="text-sm">Lines<WikiHelp label="Lines" />
			<select class="input mt-1" bind:value={lineCount}>
				{#each [100, 200, 500, 1000, 2000] as n (n)}<option value={n}>{n}</option>{/each}
			</select>
		</label>
	</div>
	{#if error}<Notice kind="error">{error}</Notice>{/if}
	{#if note}<Notice>{note}</Notice>{/if}
	{#if !error}<LogViewer {lines} {truncated} {busy} />{/if}
</Section>

<ConfigNotices form={config} />
<CwaSection form={config} title="What gets logged" description="For the logs of the web app itself" keys={['logging.log_level', 'logging.access_log', 'logging.access_logfile']}>
	<div class="max-w-md">
		<CwaSelect form={config} key="logging.log_level" label="Detail" options={LEVELS} />
	</div>
	<div class="mt-4">
		<CwaToggle form={config} key="logging.access_log" label="Access log" hint="One line for every request: who asked for what, and when." />
	</div>
	<div class="mt-3 max-w-md">
		<ConfigText form={config} key="logging.access_logfile" label="Access log file" placeholder="access.log" mono disabled={!config.bool('logging.access_log')} />
	</div>
</CwaSection>
