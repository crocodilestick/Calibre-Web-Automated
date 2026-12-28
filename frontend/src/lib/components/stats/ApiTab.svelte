<script lang="ts">
	import type { CwaStatsTab } from '$lib/api/admin';
	import { CATEGORY_COLORS, CLIENT_COLORS, PAL, slot } from '$lib/stats/palette';
	import { apiHeadline, clientHours, heatGrid, hourTotals, num, percents, rows, str } from '$lib/stats/shape';
	import HourColumns from './HourColumns.svelte';

	let { data }: { data: CwaStatsTab } = $props();

	const usage = $derived(rows(data.usage_breakdown).map(([c, n]) => [str(c), num(n)] as [string, number]).filter(([, n]) => n > 0));
	const shares = $derived(percents(usage.map(([, n]) => n)));
	const color = (client: string, i: number) => CLIENT_COLORS[client] ?? slot(i + 4);
	const hours = $derived(clientHours(data.client_hourly));
	const grid = $derived(heatGrid(data.timing_heatmap));
	// Stacked by client when the server splits the hours; one brass column per hour otherwise.
	const parts = $derived(
		hours.length
			? hours.map((h, i) => ({ label: h.client, color: color(h.client, i), counts: h.counts }))
			: [{ label: 'Requests', color: PAL.brass, counts: hourTotals(grid) }]
	);
	const lede = $derived(apiHeadline(usage, hours, grid));
	const endpoints = $derived(
		rows(data.endpoint_frequency)
			.map(([ep, cat, n, last]) => ({ ep: str(ep), cat: str(cat), n: num(n), last: str(last) }))
			.sort((a, b) => b.n - a.n)
	);
	const em = $derived(Math.max(1, ...endpoints.map((e) => e.n)));
	function ago(ts: string) {
		const t = Date.parse(ts.replace(' ', 'T') + 'Z');
		if (!Number.isFinite(t)) return ts;
		const m = Math.round((Date.now() - t) / 60_000);
		if (m < 60) return `${Math.max(1, m)}m ago`;
		if (m < 48 * 60) return `${Math.round(m / 60)}h ago`;
		return `${Math.round(m / 1440)}d ago`;
	}
</script>

<div class="st-lede">
	<h2>
		{#if lede}<em>{lede.subject}</em> made {lede.share} of all requests{lede.tail ? `, ${lede.tail}` : ''}.
		{:else}No API requests in this range.{/if}
	</h2>
	<div class="st-kp">
		{#each usage.slice(0, 4) as [client, n], i (client)}
			<div><b>{n.toLocaleString()}</b><span><span class="st-chip" style:background={color(client, i)}></span>{client}</span><span>{shares[i]}% of requests</span></div>
		{/each}
	</div>
</div>

<section class="st-card">
	<div class="st-hd">
		<div><h2>Requests by hour of day</h2><p class="st-sub">{hours.length ? 'Stacked by client, summed over the range' : 'Summed over the range'}</p></div>
		{#if hours.length}
			<div class="st-legend">{#each parts as p (p.label)}<span><span class="st-chip" style:background={p.color}></span>{p.label}</span>{/each}</div>
		{/if}
	</div>
	<HourColumns {parts} />
</section>

<section class="st-card">
	<h2>Endpoints</h2>
	{#if endpoints.length}
		<table class="st-table">
			<thead><tr><th>Endpoint</th><th>Client</th><th class="st-hide-s"></th><th class="n">Calls</th><th class="n st-hide-s">Last</th></tr></thead>
			<tbody>
				{#each endpoints as e (e.ep + e.cat)}
					<tr>
						<td class="break-all"><code class="text-[0.8rem]">{e.ep}</code></td>
						<td class="text-muted whitespace-nowrap"><span class="st-chip" style:background={CATEGORY_COLORS[e.cat] ?? PAL.sky}></span>{e.cat}</td>
						<td class="st-hide-s" style="width:30%"><div class="st-bar" style:--c={CATEGORY_COLORS[e.cat] ?? PAL.sky} style:width="{(e.n / em) * 100}%"></div></td>
						<td class="n">{e.n.toLocaleString()}</td>
						<td class="n text-muted st-hide-s" title={e.last}>{ago(e.last)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="st-empty">No requests recorded.</p>
	{/if}
</section>
