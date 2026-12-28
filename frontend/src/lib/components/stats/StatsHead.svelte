<script lang="ts">
	import type { CwaStatus } from '$lib/api/admin';
	import type { LedgerItem } from '$lib/stats/load';
	import { bookName, str, sum } from '$lib/stats/shape';
	import Sparkline from './Sparkline.svelte';
	import { inSentence, translateServer } from '$lib/i18n';
	import { runLabel } from '$lib/labels';

	// Lamplight's ledger of all-time totals with Stacks' Services lamp panel beside it.
	let { ledger, status, checkedAt }: { ledger: Promise<LedgerItem[]>; status: CwaStatus | null; checkedAt: number } = $props();

	type Lamp = { name: string; state: 'on' | 'ok' | 'bad' | 'off'; text: string };
	const lamps = $derived.by((): Lamp[] => {
		if (!status) return [];
		const svc = (v: boolean | null): Pick<Lamp, 'state' | 'text'> =>
			v === null ? { state: 'off', text: 'unknown' } : v ? { state: 'on', text: 'watching' } : { state: 'bad', text: 'stopped' };
		const run = (s: string): Pick<Lamp, 'state' | 'text'> => ({
			state: /run|progress|start/i.test(s) ? 'on' : /finish|complete|done/i.test(s) ? 'ok' : /fail|error|cancel|termin/i.test(s) ? 'bad' : 'off',
			text: inSentence(runLabel(s || 'idle'))
		});
		const queue = status.ingest.retry_queue_size ?? 0;
		const w = status.services.worker;
		const worker: Lamp[] =
			status.services.mode === 'worker'
				? [
						{
							name: 'Job worker',
							...(!w
								? { state: 'off', text: 'unknown' }
								: !w.alive
									? { state: 'bad', text: 'not running' }
									: w.starting
										? { state: 'on', text: 'starting' }
										: { state: 'on', text: 'running' })
						} as Lamp
					]
				: [];
		return [
			...worker,
			{ name: 'Ingest service', ...svc(status.services.ingest) },
			{ name: 'Metadata change detector', ...svc(status.services.metadata_change_detector) },
			{ name: 'Convert library', ...run(status.convert_library) },
			{ name: 'EPUB fixer', ...run(status.epub_fixer) },
			{ name: 'Duplicate scan', ...(status.duplicate_scan_running ? { state: 'on', text: 'running' } : { state: 'off', text: 'idle' }) } as Lamp,
			{ name: 'Ingest retry queue', state: queue ? 'on' : 'off', text: `${queue} waiting` }
		];
	});
	const lastImport = $derived(status ? bookName(str(status.ingest.filename)) : '');
	const ingestState = $derived(status ? str(status.ingest.state) : '');
	let now = $state(Date.now());
	$effect(() => {
		const id = setInterval(() => (now = Date.now()), 30_000);
		return () => clearInterval(id);
	});
	const checked = $derived.by(() => {
		const m = Math.floor((now - checkedAt) / 60_000);
		return m < 1 ? 'checked just now' : `checked ${m} min ago`;
	});
</script>

<div class="head">
	<div class="panel">
		<div class="st-hd"><h3>What CWA has done so far</h3><span class="st-sub">all time</span></div>
		{#await ledger}
			<div class="ledger" aria-busy="true">
				{#each { length: 5 } as _, i (i)}<div><b class="text-subtle">·</b><span class="text-xs text-subtle">…</span></div>{/each}
			</div>
		{:then items}
			<dl class="ledger">
				{#each items as it (it.key)}
					{@const month = sum(it.month)}
					<div data-tip="{it.label}\n+{month} in the last 30 days">
						<dt>{it.label}</dt>
						<dd class="st-num">{it.total.toLocaleString()}</dd>
						<Sparkline values={it.month} color={it.color} />
						<span class="month {month ? 'st-up' : 'text-subtle'}">{month ? `+${month.toLocaleString()} this month` : 'none this month'}</span>
					</div>
				{/each}
			</dl>
		{:catch}
			<p class="text-sm text-danger">The totals could not be read.</p>
		{/await}
	</div>
	<div class="panel lamps" aria-label="Services">
		<div class="st-hd"><h3>Services</h3><span class="st-sub">{checked}</span></div>
		{#if status}
			<ul class="grid gap-2">
				{#each lamps as l (l.name)}
					<li class="lamp"><i class={l.state} aria-hidden="true"></i>{l.name}<em>{l.text}</em></li>
				{/each}
			</ul>
			{#if !status.services.ok && status.services.code !== null}
				<p class="text-sm text-danger">{translateServer(status.services.message)}</p>
			{/if}
			{#if lastImport}
				<p class="st-sub">Last import: {lastImport}{ingestState && ingestState !== 'unknown' ? ` · ${ingestState}` : ''}</p>
			{/if}
		{:else}
			<p class="text-sm text-danger">The service status could not be read.</p>
		{/if}
	</div>
</div>

<style>
	.head {
		display: grid;
		gap: 1.25rem;
		margin-bottom: 1.75rem;
	}
	@container (min-width: 820px) {
		.head {
			grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr);
		}
	}
	.panel {
		display: grid;
		gap: 0.5rem;
		align-content: space-between;
		border: 1px solid var(--color-line);
		border-radius: 14px;
		background: var(--color-surface);
		padding: 1rem 1.1rem;
	}
	.panel h3 {
		font-family: var(--font-serif);
		font-size: 1.3rem;
		font-weight: 400;
	}
	.ledger {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 0.75rem 0;
	}
	@container (min-width: 560px) {
		.ledger {
			grid-template-columns: repeat(5, minmax(0, 1fr));
		}
		.ledger > div + div {
			border-left: 1px solid var(--color-line);
			padding-left: 1rem;
		}
	}
	.ledger > div {
		display: grid;
		align-content: start;
		padding: 0.4rem 0.75rem 0.2rem 0;
	}
	.ledger dd,
	.ledger b {
		font: 400 clamp(2rem, 4.2cqi, 3.6rem) / 1 var(--font-serif);
		margin-bottom: 0.3rem;
		order: -1;
	}
	.ledger dt {
		font-size: 0.8125rem;
		color: var(--color-muted);
	}
	.month {
		margin-top: 0.4rem;
		font-size: 0.78rem;
	}
	.lamps {
		align-content: start;
	}
	.lamp {
		display: flex;
		gap: 10px;
		align-items: center;
		font-size: 14px;
	}
	.lamp i {
		width: 10px;
		height: 10px;
		flex: none;
		border-radius: 50%;
		background: var(--color-subtle);
		opacity: 0.6;
	}
	.lamp i.on {
		opacity: 1;
		background: var(--cwa-lamp);
		box-shadow: 0 0 0 3px color-mix(in srgb, var(--cwa-lamp) 15%, transparent), 0 0 12px var(--cwa-lamp);
	}
	.lamp i.ok {
		opacity: 1;
		background: var(--color-success);
	}
	.lamp i.bad {
		opacity: 1;
		background: var(--color-danger);
	}
	.lamp em {
		margin-left: auto;
		font-style: normal;
		font-size: 13px;
		color: var(--color-muted);
		text-align: right;
	}
</style>
