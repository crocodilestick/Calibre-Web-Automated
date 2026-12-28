<script lang="ts">
	import { page } from '$app/state';
	import { cwaInfo, type CwaStatsDebug, type CwaStatsTab } from '$lib/api/admin';
	import Pager from '$lib/components/Pager.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import StatsValue from '$lib/components/admin/StatsValue.svelte';
	import { withParams } from '$lib/paging';
	import type { HistoryRow } from '$lib/stats/load';
	import { SERVICES } from '$lib/stats/palette';
	import { max, periodName, serviceDaily, shortDate, type Range } from '$lib/stats/shape';
	import { Task } from '$lib/task.svelte';
	import DayStrips from './DayStrips.svelte';
	import { describe, when } from './history';

	let { data, range, log, history, allHistory }: { data: CwaStatsTab | null; range: Range; log: string; history: CwaStatsTab | null; allHistory: HistoryRow[] | null } = $props();

	// service_daily calls the fixer "epub_fixes"; the history tab is "epub_fixer".
	const TAB_OF: Record<string, string> = { epub_fixes: 'epub_fixer' };
	const daily = $derived(serviceDaily(data?.service_daily));
	const streams = $derived(
		(daily?.services ?? []).map((s) => {
			const tab = TAB_OF[s.service] ?? s.service;
			const meta = SERVICES.find((x) => x.tab === tab);
			return { ...s, tab, label: meta?.label ?? s.label, color: meta?.color ?? '#44a9cc', href: withParams(page.url, { tab, page: null }) };
		})
	);
	const lede = $derived.by(() => {
		if (!daily) return null;
		const of = (t: string) => streams.find((s) => s.tab === t);
		const imports = of('imports')?.total ?? 0;
		const parts = [
			`${(of('conversions')?.total ?? 0).toLocaleString()} conversion${of('conversions')?.total === 1 ? '' : 's'}`,
			`${(of('enforcement')?.total ?? 0).toLocaleString()} enforcement${of('enforcement')?.total === 1 ? '' : 's'}`
		];
		const fixer = of('epub_fixer');
		if (fixer?.total) {
			const peak = max(fixer.counts);
			parts.push(`fixer busiest on ${shortDate(daily.days[fixer.counts.indexOf(peak)])}`);
		}
		const p = periodName(range);
		const lead = p[0].toUpperCase() + p.slice(1);
		return { pre: `${lead}: `, em: `${imports.toLocaleString()} import${imports === 1 ? '' : 's'}`, post: `, ${parts.join(', ')}.` };
	});

	const LOGS = [
		['all', 'All'],
		['imports', 'Imports'],
		['conversions', 'Conversions'],
		['enforcement', 'Enforcement'],
		['epub_fixer', 'EPUB fixer'],
		['enforcement_paths', 'Enforcement paths'],
		['epub_fixer_fixes', 'Fixes applied']
	] as const;
	const logHref = (k: string) => withParams(page.url, { tab: k === 'all' ? 'machinery' : k, page: null });
	const colorOf = (svc: string) => SERVICES.find((s) => s.tab === svc.replace(/_(paths|fixes)$/, ''))?.color ?? '#44a9cc';
	const items = $derived(
		log === 'all'
			? (allHistory ?? []).map((r) => ({ svc: r._service, row: r as Record<string, unknown> }))
			: (history?.items ?? []).map((r) => ({ svc: log, row: r }))
	);

	// Diagnostics (classic /cwa-stats-debug), fetched only when opened.
	let debug = $state<CwaStatsDebug | null>(null);
	const debugTask = new Task();
	function openDebug(e: Event) {
		if ((e.currentTarget as HTMLDetailsElement).open && !debug && !debugTask.busy)
			debugTask.run(async () => {
				debug = await cwaInfo.statsDebug();
			});
	}
</script>

{#if lede}
	<div class="st-lede">
		<h2>{lede.pre}<em>{lede.em}</em>{lede.post}</h2>
		<div class="st-kp">
			{#each streams as s (s.tab)}<div><b>{s.total.toLocaleString()}</b><span>{s.label}</span><span>{periodName(range)}</span></div>{/each}
		</div>
	</div>

	<section class="st-card">
		<div><h2>The machinery, day by day</h2><p class="st-sub">Each square is a {daily && daily.days.length > 92 ? 'week' : 'day'}; brighter means busier</p></div>
		<DayStrips days={daily?.days ?? []} {streams} />
	</section>
{/if}

<section class="st-card">
	<div class="st-hd">
		<h2>History</h2>
		<nav class="seg" aria-label="History">
			{#each LOGS as [k, label] (k)}
				<a href={logHref(k)} aria-current={k === log ? 'page' : undefined} data-sveltekit-noscroll data-sveltekit-keepfocus>{label}</a>
			{/each}
		</nav>
	</div>
	{#if items.length}
		<table class="st-table">
			<thead><tr><th>When</th><th>What</th>{#if log === 'all'}<th class="st-hide-s">Service</th>{/if}<th>Result</th></tr></thead>
			<tbody>
				{#each items as { svc, row }, i (i)}
					{@const d = describe(svc, row)}
					<tr>
						<td class="st-num text-muted whitespace-nowrap" title={String(row.timestamp ?? '')}>{when(row.timestamp)}</td>
						<td class="break-words">{d.what}</td>
						{#if log === 'all'}<td class="st-hide-s whitespace-nowrap"><span class="st-chip" style:background={colorOf(svc)}></span>{SERVICES.find((s) => s.tab === svc)?.label ?? svc}</td>{/if}
						<td class={d.bad ? 'st-dn' : 'text-muted'}>{d.result}</td>
					</tr>
				{/each}
			</tbody>
		</table>
		{#if history && (history.pages ?? 1) > 1}<Pager page={history.page ?? 1} pages={history.pages ?? 1} />{/if}
		{#if log === 'all'}<p class="st-sub">The newest entries from each service. Pick one above for its full history.</p>{/if}
	{:else}
		<p class="st-empty">Nothing recorded yet.</p>
	{/if}

	<details class="diag" ontoggle={openDebug}>
		<summary>Diagnostics</summary>
		<p class="st-sub mt-1">Raw activity data, for when the numbers above look wrong.</p>
		<div class="mt-4" aria-busy={debugTask.busy}>
			{#if debugTask.error}
				<Notice kind="error">{debugTask.error}</Notice>
			{:else if !debug}
				<p class="text-sm text-muted">Reading the activity log…</p>
			{:else}
				<p class="mb-3 text-sm">
					Of the last {debug.json_stats.sample_size} downloads, reads, e-mails and logins,
					{debug.json_stats.valid_in_sample} have readable extra data{#if debug.json_stats.invalid_in_sample}
						and <span class="text-danger">{debug.json_stats.invalid_in_sample} do not</span>{/if}.
				</p>
				<h3 class="eyebrow mb-2">Events recorded</h3>
				<StatsValue value={debug.event_counts} />
				<h3 class="eyebrow mt-5 mb-2">Latest records</h3>
				<ul class="divide-y divide-line text-sm">
					{#each debug.sample_records as r, i (i)}
						<li class="min-w-0 py-2">
							<div class="flex flex-wrap items-baseline gap-x-2">
								<span class="chip">{r.event}</span>
								<span class="min-w-0 truncate">{r.item ?? '—'}</span>
								<span class="text-xs text-subtle">{r.user ?? ''} · {r.timestamp}</span>
							</div>
							{#if r.raw_extra_data}
								<code class="mt-1 block truncate font-mono text-xs {r.is_valid_json ? 'text-muted' : 'text-danger'}" title={r.parse_error ?? r.raw_extra_data}>{r.raw_extra_data}</code>
							{/if}
						</li>
					{:else}
						<li class="py-3 text-muted">No activity recorded yet.</li>
					{/each}
				</ul>
			{/if}
		</div>
	</details>
</section>

<style>
	.seg {
		display: flex;
		flex-wrap: wrap;
		gap: 2px;
		padding: 3px;
		border: 1px solid var(--color-line);
		border-radius: 10px;
		background: var(--color-bg);
	}
	.seg a {
		padding: 5px 10px;
		border-radius: 7px;
		font-size: 0.8125rem;
		color: var(--color-muted);
	}
	.seg a:hover {
		color: var(--color-fg);
	}
	.seg a[aria-current='page'] {
		background: var(--color-surface-3);
		color: var(--color-accent);
	}
	.diag {
		margin-top: 0.5rem;
		border: 1px solid var(--color-line);
		border-radius: 12px;
		padding: 0.75rem 1rem;
	}
	.diag summary {
		cursor: pointer;
		font: 400 1.15rem var(--font-serif);
	}
</style>
