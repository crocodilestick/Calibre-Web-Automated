<script lang="ts">
	import type { CwaStatsTab } from '$lib/api/admin';
	import { ERAS, PAL, slot } from '$lib/stats/palette';
	import {
		alignDaily, authorFromPath, bookName, firstDay, num, parseRuns, percents, periodName, pubYearSummary, rangeDays,
		rows, shortDate, str, sum, todayUtc, type Range
	} from '$lib/stats/shape';
	import FlowChart from './FlowChart.svelte';
	import GrowthChart from './GrowthChart.svelte';
	import Lollipops from './Lollipops.svelte';
	import YearDots from './YearDots.svelte';

	let { data, range, totalBooks }: { data: CwaStatsTab; range: Range; totalBooks: number } = $props();

	const days = $derived(rangeDays(range, todayUtc(), firstDay(data.library_growth)));
	const added = $derived(alignDaily(data.library_growth, days));
	const addedTotal = $derived(sum(added));
	const conv = $derived((data.conversion_stats ?? {}) as Record<string, number>);
	const rating = $derived((data.rating_statistics ?? {}) as Record<string, unknown>);
	const formats = $derived(rows(data.library_formats).map(([f, n], i) => ({ label: str(f), value: num(n), color: slot(i) })));
	const epubShare = $derived.by(() => {
		const e = formats.find((f) => f.label === 'EPUB')?.value ?? 0;
		// library_formats and rating_statistics cover the books added in the range.
		return addedTotal ? Math.min(1, e / addedTotal) : 0;
	});

	const lede = $derived.by(() => {
		const period = periodName(range);
		if (!addedTotal)
			return { pre: `No books were added ${period}; the library holds `, em: `${totalBooks.toLocaleString()} books`, post: '.' };
		const tail =
			epubShare >= 0.995 ? ', and every one of them is stored as EPUB.'
			: epubShare > 0 ? `, and ${Math.round(epubShare * 100)}% of them are stored as EPUB.`
			: '.';
		return { pre: `The library grew by `, em: `${addedTotal.toLocaleString()} book${addedTotal === 1 ? '' : 's'}`, post: ` ${period}${tail}` };
	});

	const kp = $derived([
		{ label: 'books', value: totalBooks.toLocaleString(), note: addedTotal ? `+${addedTotal}` : '', up: true },
		{ label: 'added', value: num((data.books_added as Record<string, number>)?.total ?? addedTotal).toLocaleString(), note: trend((data.books_added as Record<string, number>)?.trend), up: num((data.books_added as Record<string, number>)?.trend) >= 0 },
		{ label: 'conversions OK', value: num(conv.total) ? `${num(conv.success_rate).toFixed(1)}%` : '—', note: num(conv.failed) ? `${num(conv.failed)} failed` : num(conv.total) ? 'none failed' : '', up: !num(conv.failed) },
		{ label: 'average rating', value: num(rating.rated_books) ? num(rating.average_rating).toFixed(1) : '—', note: trend(num(rating.trend)), up: num(rating.trend) >= 0 }
	]);
	function trend(v: unknown, digits = 0, unit = '%') {
		const n = num(v);
		if (!n) return '';
		return `${n > 0 ? '+' : '−'}${Math.abs(n).toFixed(digits)}${unit}`;
	}

	const scope = $derived(range.days === 'all' ? '' : ` · books added ${periodName(range)}`);
	const flows = $derived(rows(data.import_source_flows).map(([from, to, n]) => ({ from: str(from), to: str(to) || 'EPUB', value: num(n) })).filter((f) => f.value > 0));
	const series = $derived(rows(data.series_completion).map(([name, have, top]) => ({ name: str(name), have: num(have), top: Math.max(num(top), num(have)) })));
	const ratings = $derived.by(() => {
		const dist = new Map(rows(rating.rating_distribution).map(([s, n]) => [num(s), num(n)]));
		return [5, 4, 3, 2, 1].map((s) => ({ label: '★'.repeat(s), value: dist.get(s) ?? 0, color: PAL.brass, tip: `${s} star${s === 1 ? '' : 's'}\n${dist.get(s) ?? 0} books`, labelClass: 'stars' }));
	});
	const fmtPct = $derived(percents(formats.map((f) => f.value)));
	const years = $derived(pubYearSummary(data.publication_years, Number(todayUtc().slice(0, 4))));
	const fixed = $derived(
		rows(data.most_fixed_books).map(([file, runs, perRun, last, path]) => {
			const fixes = parseRuns(perRun);
			return { title: bookName(file), author: authorFromPath(path), runs: num(runs), fixes, total: sum(fixes), last: str(last).slice(0, 10) };
		})
	);
</script>

<div class="st-lede">
	<h2>{lede.pre}<em>{lede.em}</em>{lede.post}</h2>
	<div class="st-kp">
		{#each kp as k (k.label)}
			<div><b>{k.value}</b><span>{k.label}</span>{#if k.note}<span class={k.up ? 'st-up' : 'st-dn'}>{k.note}</span>{/if}</div>
		{/each}
	</div>
</div>

<section class="st-card st-w7">
	<div><h2>Size over {days.length} {days.length === 1 ? 'day' : 'days'}</h2><p class="st-sub">Total books; columns are daily arrivals</p></div>
	{#if days.length > 1}
		<GrowthChart {days} {added} total={totalBooks} />
	{:else}
		<p class="st-empty">Pick a longer range to see growth.</p>
	{/if}
</section>

<section class="st-card st-w5">
	<div><h2>How books arrive</h2><p class="st-sub">Import format to stored format, all conversions</p></div>
	<FlowChart {flows} />
</section>

<section class="st-card st-w7">
	<div class="st-hd"><h2>Series</h2><span class="st-sub">a cell per volume number</span></div>
	{#if series.length}
		<table class="st-table">
			<tbody>
				{#each series as s, i (s.name)}
					{@const cells = Math.min(s.top, 20)}
					<tr>
						<td>{s.name}</td>
						<td style="width:50%">
							<div class="vols" data-tip="{s.name}\n{s.have} of {s.top} volumes">
								{#each { length: cells } as _, k (k)}<i style:background={k < Math.round((s.have * cells) / s.top) ? slot(i) : 'var(--stat-ground)'}></i>{/each}
							</div>
						</td>
						<td class="n {s.have < s.top ? '' : 'text-muted'}">{s.have}/{s.top}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="st-empty">No series in the library.</p>
	{/if}
</section>

<section class="st-card st-w5">
	<div class="st-hd">
		<h2>Ratings</h2>
		{#if num(rating.rated_books)}<span class="st-sub">avg {num(rating.average_rating).toFixed(1)} · {num(rating.unrated_percentage).toFixed(1)}% unrated{scope}</span>{/if}
	</div>
	{#if ratings.some((r) => r.value)}
		<Lollipops items={ratings} labelWidth="6em" />
	{:else}
		<p class="st-sub">No books are rated yet.</p>
	{/if}
	<h3 class="mt-2">Formats held{#if scope}<span class="st-sub font-sans">{scope}</span>{/if}</h3>
	{#if formats.length}
		{@const fm = Math.max(1, ...formats.map((f) => f.value))}
		<table class="st-table">
			<tbody>
				{#each formats as f, i (f.label)}
					<tr data-tip="{f.label}\n{f.value} books · {fmtPct[i]}% of formats">
						<td style="width:6.5em;white-space:nowrap"><span class="st-chip" style:background={f.color}></span>{f.label}</td>
						<td><div class="st-bar" style:--c={f.color} style:width="{(f.value / fm) * 100}%"></div></td>
						<td class="n">{f.value.toLocaleString()}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="st-sub">No formats found.</p>
	{/if}
</section>

<section class="st-card">
	<div class="st-hd">
		<div><h2>When the books were written</h2>{#if years}<p class="st-sub">{years.text}</p>{/if}</div>
		<div class="st-legend">{#each ERAS as e (e.label)}<span><span class="st-chip" style:background={e.color}></span>{e.label}</span>{/each}</div>
	</div>
	{#if years}
		<YearDots years={years.years} />
	{:else}
		<p class="st-empty">No publication dates in the library.</p>
	{/if}
</section>

<section class="st-card">
	<div class="st-hd"><h2>Most fixed EPUBs</h2><span class="st-sub">one dot per fixer run, all time</span></div>
	{#if fixed.length}
		<table class="st-table">
			<tbody>
				{#each fixed as f, i (i)}
					<tr>
						<td>{f.title}<div class="st-sub">{f.author ? `${f.author} · ` : ''}last {shortDate(f.last)}</div></td>
						<td style="width:40%">
							<div class="fixdots" data-tip="{f.title}\n{f.runs} runs, {f.total} fixes">
								{#each { length: Math.min(f.runs, 60) } as _, k (k)}<i style:opacity={0.45 + 0.55 * Math.min(1, (f.fixes[k] ?? 1) / 4)}></i>{/each}
							</div>
						</td>
						<td class="n">{f.runs}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="st-empty">The EPUB fixer has not changed any books yet.</p>
	{/if}
</section>

<style>
	.vols {
		display: flex;
		gap: 2px;
	}
	.vols i {
		flex: 1;
		height: 10px;
		max-width: 16px;
		border-radius: 2px;
	}
	.fixdots {
		display: flex;
		flex-wrap: wrap;
		gap: 3px;
	}
	.fixdots i {
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: #c7922e;
	}
	:global(.stars) {
		color: var(--color-accent);
		letter-spacing: 1px;
		white-space: nowrap;
	}
</style>
