<script lang="ts">
	// Settings > Server > Calibre: only on a pip install (the Docker image ships calibre).
	import { onDestroy } from 'svelte';
	import { adminServer, type CalibreSetup } from '$lib/api/admin';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { Task } from '$lib/task.svelte';

	let { initial, onrestart }: { initial: CalibreSetup; onrestart: () => void } = $props();

	// svelte-ignore state_referenced_locally
	let setup = $state<CalibreSetup>(initial);
	const install = new Task();
	let timer: ReturnType<typeof setInterval> | null = null;

	const status = $derived(setup.status!);
	const machine = $derived(setup.machine!);
	const job = $derived(setup.job ?? null);
	const running = $derived(!!job && ['queued', 'running', 'cancel_requested'].includes(job.state));
	const failed = $derived(!!job && ['failed', 'dead'].includes(job.state));
	// installed by this page in this session: the web app picks it up, but a restart
	// makes sure every web worker and the worker see it
	let justInstalled = $state(false);

	function poll() {
		if (timer) return;
		timer = setInterval(async () => {
			try {
				const next = await adminServer.calibre.get();
				const wasRunning = running;
				setup = next;
				const nowRunning = !!next.job && ['queued', 'running', 'cancel_requested'].includes(next.job.state);
				if (wasRunning && !nowRunning) {
					if (next.job?.state === 'done') justInstalled = true;
				}
				if (!nowRunning) stop();
			} catch {
				/* the server may be restarting */
			}
		}, 2000);
	}
	function stop() {
		if (timer) clearInterval(timer);
		timer = null;
	}
	onDestroy(stop);
	$effect(() => {
		if (running) poll();
	});

	async function start(force = false) {
		const r = await install.run(() => adminServer.calibre.install(force));
		if (r) {
			setup = r;
			poll();
		}
	}
</script>

<Section
	title="Calibre"
	description="Needed for formats other than EPUB and for conversions. A pip install can download it for you, with kepubify for fast Kobo KEPUBs; the Docker image always has both."
>
	{#snippet actions()}
		{#if !status.found && machine.ok}
			<button class="btn-primary" disabled={install.busy || running} onclick={() => start()}>
				{running ? 'Installing…' : `Install Calibre ${machine.version}`}
			</button>
		{:else if status.installed_by_cwa && status.version !== status.pinned_version && machine.ok}
			<button class="btn-outline" disabled={install.busy || running} onclick={() => start(true)}>
				{running ? 'Installing…' : `Update to ${status.pinned_version}`}
			</button>
		{/if}
	{/snippet}

	{#if install.error}<Notice kind="error">{install.error}</Notice>{/if}

	{#if status.found}
		<p class="text-sm">
			<span class="text-success">Installed</span>{status.version ? ` · Calibre ${status.version}` : ''}
			<span class="block truncate font-mono text-xs text-subtle">{status.path}</span>
		</p>
		{#if justInstalled}
			<Notice kind="success">
				Calibre is ready. CWA finds it by itself and uses it from now on; no restart or setting needed.
				<button class="ml-2 underline" onclick={onrestart}>Restart anyway</button>
			</Notice>
		{/if}
	{:else}
		{#if running && job}
			<div class="rounded-md border border-line bg-surface-2 px-4 py-3 text-sm">
				<p>{job.message || 'Waiting for the worker…'}</p>
				<div class="mt-2 h-1.5 overflow-hidden rounded bg-line" role="progressbar" aria-label="Installing Calibre" aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round((job.progress ?? 0) * 100)}>
					<div class="h-full bg-accent transition-[width]" style="width:{Math.max(3, (job.progress ?? 0) * 100)}%"></div>
				</div>
				<p class="mt-2 text-xs text-subtle">About 200 MB download; a few minutes on a Raspberry Pi.</p>
			</div>
		{:else if failed && job}
			<Notice kind="error">The last install failed: {job.error || 'unknown error'}</Notice>
		{/if}

		{#if !machine.ok}
			<Notice kind="error">
				This machine can't run Calibre {machine.version}:
				<ul class="mt-1 list-disc pl-5">
					{#each machine.problems as p (p)}<li>{p}</li>{/each}
				</ul>
			</Notice>
		{/if}

		<p class="mb-1 text-sm text-muted">Without Calibre, EPUB import and everything else works. These need it:</p>
		<ul class="list-disc pl-5 text-sm text-muted">
			{#each setup.needs_calibre ?? [] as item (item)}<li>{item}</li>{/each}
		</ul>
	{/if}

	{#each machine.notes as n (n)}<p class="mt-2 text-xs text-subtle">{n}</p>{/each}
</Section>
