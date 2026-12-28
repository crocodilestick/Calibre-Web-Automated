<script lang="ts">
	import { base } from '$app/paths';
	import { root } from '$lib/root';
	import type { CwaStatsTab } from '$lib/api/admin';
	import Cover from '$lib/components/Cover.svelte';
	import { EVENTS, PAL, slot } from '$lib/stats/palette';
	import {
		busiestPhrase, changeLabel, dailyTotals, eventChanges, firstDay, heatGrid, hourTotals, num, previousPeriodName,
		rangeDays, rows, sessionBins, SESSION_BINS, seriesByEvent, str, todayUtc, type Range
	} from '$lib/stats/shape';
	import Columns from './Columns.svelte';
	import HourStrip from './HourStrip.svelte';
	import Lollipops from './Lollipops.svelte';
	import MiniArea from './MiniArea.svelte';
	import MonthCalendar from './MonthCalendar.svelte';
	import Waffle from './Waffle.svelte';

	let { data, range }: { data: CwaStatsTab; range: Range } = $props();

	type Dash = { timeline?: unknown; top_users?: unknown; top_books?: unknown; recent_searches?: unknown; event_breakdown?: unknown; totals?: Record<string, number> };
	const dash = $derived((data.dashboard ?? {}) as Dash);
	const totals = $derived(dash.totals ?? {});
	const days = $derived(rangeDays(range, todayUtc(), firstDay(dash.timeline)));
	const series = $derived(seriesByEvent(dash.timeline, days));
	const perDay = $derived(dailyTotals(series, Object.keys(series), days.length));
	const grid = $derived(heatGrid(data.hourly_heatmap));
	const changes = $derived(eventChanges(data.event_changes));
	const breakdown = $derived(Object.fromEntries(rows(dash.event_breakdown).map(([k, n]) => [str(k), num(n)])));
	const countOf = (k: string) => changes[k]?.current ?? breakdown[k] ?? 0;
	const singleUser = $derived(range.user_id != null);

	// Headline: reading against the period before, then the busiest hour of the week.
	// Whole sentences, so they translate; the part between asterisks is set in brass.
	const lede = $derived.by(() => {
		const read = changes.READ;
		const busy = busiestPhrase(grid);
		const events = num(totals.total_events);
		if (!events) return 'No activity was recorded in this range.';
		const pct = Math.round(read?.change_pct ?? 0);
		const before = previousPeriodName(range);
		const total = events.toLocaleString();
		const first =
			pct > 0
				? `Reading is up *${pct}%* on ${before}.`
				: pct < 0
					? `Reading is down *${-pct}%* on ${before}.`
					: singleUser
						? `This reader logged *${total}* events.`
						: `The house logged *${total}* events.`;
		if (!busy) return first;
		const second = singleUser ? `This reader is busiest on ${busy}.` : `The library is busiest on ${busy}.`;
		return `${first} ${second}`;
	});

	const kp = $derived([
		{ label: 'events', value: num(totals.total_events), change: changeLabel(sumChange(Object.values(changes))) },
		{ label: 'reads', value: num(totals.total_reads), change: changeLabel(changes.READ) },
		{ label: 'downloads', value: num(totals.total_downloads), change: changeLabel(merge(changes.DOWNLOAD, changes.EMAIL)) },
		singleUser
			? { label: 'searches', value: num(totals.total_searches), change: changeLabel(changes.SEARCH) }
			: { label: 'active readers', value: num(totals.active_users), change: '' }
	]);
	function sumChange(list: { current: number; previous: number }[]) {
		if (!list.length) return undefined;
		const c = list.reduce((s, e) => s + e.current, 0), p = list.reduce((s, e) => s + e.previous, 0);
		return { change: c - p, change_pct: p ? ((c - p) / p) * 100 : null };
	}
	function merge(...list: ({ current: number; previous: number } | undefined)[]) {
		return sumChange(list.filter((x): x is { current: number; previous: number } => !!x));
	}

	// Readers (or, for one reader, their busiest days), most opened books.
	const readers = $derived(
		rows(dash.top_users).map((r) =>
			singleUser
				? { label: str(r[0]), value: num(r[1]), color: PAL.lapis }
				: { label: str(r[1]), value: num(r[2]), color: PAL.lapis, tip: `${str(r[1])}\n${num(r[2])} events` }
		)
	);
	const books = $derived(rows(dash.top_books).map(([title, id, hits]) => ({ title: str(title), id: num(id), hits: num(hits) })));
	const bookMax = $derived(Math.max(1, ...books.map((b) => b.hits)));

	const search = $derived((data.search_success ?? {}) as Record<string, number>);
	const searchRate = $derived(num(search.success_rate));
	const lastRate = $derived(searchRate - num(search.trend));
	const recent = $derived([...new Set(rows(dash.recent_searches).map((r) => str(r[0]).trim()).filter(Boolean))].slice(0, 5));
	const session = $derived((data.session_duration ?? {}) as Record<string, unknown>);
	const bins = $derived(sessionBins(session.distribution));

	const pairs = (v: unknown, colors: Record<string, string> = {}, names: Record<string, string> = {}) =>
		rows(v).map(([k, n], i) => ({ label: names[str(k)] ?? prettify(str(k)), value: num(n), color: colors[str(k)] ?? slot(i) }));
	const prettify = (s: string) => (s ? s.charAt(0).toUpperCase() + s.slice(1).replace(/_/g, ' ') : 'Unknown');
	const formats = $derived.by(() => {
		// format_preferences is [user, format, count]; sum over users.
		const by = new Map<string, number>();
		for (const r of rows(data.format_preferences)) {
			const f = str(r.length > 2 ? r[1] : r[0]).toUpperCase() || 'UNKNOWN';
			by.set(f, (by.get(f) ?? 0) + num(r.length > 2 ? r[2] : r[1]));
		}
		return [...by].sort((a, b) => b[1] - a[1]).map(([label, value], i) => ({ label, value, color: slot(i) }));
	});

	const velocity = $derived(rows(data.reading_velocity).map(([w, n]) => ({ label: weekLabel(str(w)), value: num(n), tip: `Week ${str(w).split('-W')[1] ?? ''}\n${num(n)} books opened` })));
	function weekLabel(w: string) {
		const [y, n] = w.split('-W').map(Number);
		if (!y) return w;
		// SQLite %W: weeks start on Monday; week 0 holds the days before the first Monday.
		const jan1 = Date.UTC(y, 0, 1);
		const firstMon = jan1 + ((8 - new Date(jan1).getUTCDay()) % 7) * 86_400_000;
		const d = new Date(firstMon + (n - 1) * 7 * 86_400_000);
		return `${d.getUTCDate()} ${d.toLocaleString(undefined, { month: 'short', timeZone: 'UTC' })}`;
	}
	const shelves = $derived(rows(data.shelf_activity).map((r) => ({ name: str(r[0]), add: num(r[1]), remove: num(r[2]), views: num(r[4]), type: str(r[5]) })));
	const fails = $derived(rows(data.failed_logins).map(([ip, user, when, n]) => ({ ip: str(ip), user: str(user) || 'unknown', when: str(when), n: num(n) })));
</script>

<div class="st-lede">
	<h2>{#each lede.split('*') as part, i (i)}{#if i % 2}<em>{part}</em>{:else}{part}{/if}{/each}</h2>
	<div class="st-kp">
		{#each kp as k (k.label)}
			<div>
				<b>{k.value.toLocaleString()}</b><span>{k.label}</span>
				{#if k.change}<span class={k.change.startsWith('−') ? 'st-dn' : 'st-up'}>{k.change}</span>{/if}
			</div>
		{/each}
	</div>
</div>

<section class="st-card">
	<div class="st-hd">
		<div><h2>Each kind of activity, day by day</h2><p class="st-sub">Same time axis, each on its own scale; the dashed line is the average</p></div>
	</div>
	<div class="sm">
		{#each EVENTS as e (e.key)}
			{@const c = changes[e.key]}
			<div class="mini">
				<div class="st-hd text-sm">
					<span><span class="st-chip" style:background={e.color}></span>{e.label}</span>
					<span><b class="st-num">{countOf(e.key).toLocaleString()}</b>
						{#if changeLabel(c)}<span class="text-xs {changeLabel(c).startsWith('−') ? 'st-dn' : 'st-up'}" title="Against {previousPeriodName(range)}">{changeLabel(c)}</span>{/if}</span>
				</div>
				<MiniArea values={series[e.key] ?? days.map(() => 0)} {days} color={e.color} label={e.label} />
			</div>
		{/each}
	</div>
</section>

<section class="st-card st-w7">
	<div class="st-hd">
		<div><h2>{days.length > 42 ? 'Every day at a glance' : 'The month at a glance'}</h2><p class="st-sub">Events per day</p></div>
		<div class="st-sub flex items-center gap-1.5">fewer <span class="ramp"></span> more</div>
	</div>
	<MonthCalendar {days} totals={perDay} />
	<p class="st-sub mt-1">Hour of day, all days</p>
	<HourStrip hours={hourTotals(grid)} />
</section>

<section class="st-card st-w5">
	<div class="st-hd"><h2>{singleUser ? 'Busiest days' : 'Readers'}</h2><span class="st-sub">{singleUser ? 'events per day' : 'events in this range'}</span></div>
	{#if readers.length}
		<Lollipops items={readers} labelWidth="7em" />
	{:else}
		<p class="st-empty">No one has been active.</p>
	{/if}
</section>

<section class="st-card st-w7">
	<div class="st-hd"><h2>Most opened books</h2><span class="st-sub">reads, downloads and sends</span></div>
	{#if books.length}
		<table class="st-table">
			<tbody>
				{#each books as b, i (b.id || i)}
					<tr>
						<td class="text-subtle st-num" style="width:2em">{i + 1}</td>
						<td>
							<a href="{base}/book/{b.id}" class="bk group">
								<Cover src="{root}/cover/{b.id}/sm" alt="" title={b.title} seed={b.id} class="w-7 shrink-0" />
								<span class="group-hover:text-accent">{b.title}</span>
							</a>
						</td>
						<td class="st-hide-s" style="width:34%"><div class="st-bar" style:width="{(b.hits / bookMax) * 100}%"></div></td>
						<td class="n">{b.hits}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="st-empty">No books opened in this range.</p>
	{/if}
</section>

<section class="st-card st-w5">
	<h2>Search</h2>
	{#if num(search.total_searches)}
		<p><b class="big">{searchRate.toFixed(1)}%</b> <span class="text-muted">of {num(search.total_searches).toLocaleString()} searches led to a read or download</span></p>
		<div class="bullet" title="This period against the one before">
			<i style:width="{Math.min(100, searchRate)}%"></i>
			{#if num(search.trend) && lastRate >= 0}<u style:left="{Math.min(100, lastRate)}%"></u>{/if}
		</div>
		<div class="st-axis"><span>0</span>{#if num(search.trend) && lastRate >= 0}<span>{previousPeriodName(range)} {lastRate.toFixed(1)}%</span>{/if}<span>100</span></div>
		{#if recent.length}<p class="st-sub">Recent: {recent.join(' · ')}</p>{/if}
	{:else}
		<p class="st-empty">No searches in this range.</p>
	{/if}
	<h3 class="mt-1">Session length</h3>
	{#if bins.some(Boolean)}
		<p class="st-sub">average {num(session.average_minutes).toFixed(1)} min{session.median_minutes != null ? `, median ${num(session.median_minutes)}` : ''} · time between sign-ins, under a day</p>
		<Columns cols={bins.map((v, i) => ({ label: i === SESSION_BINS.length - 1 ? `${SESSION_BINS[i]}+` : String(SESSION_BINS[i]), value: v, tip: `${SESSION_BINS[i]}${i === SESSION_BINS.length - 1 ? '+' : `–${SESSION_BINS[i + 1]}`} min\n${v} sessions` }))} color={PAL.lapis} height={110} showValues={false} average={false} />
	{:else}
		<p class="st-sub">Not enough sign-ins to measure.</p>
	{/if}
</section>

<section class="st-card st-w8">
	<div class="st-hd"><h2>Out of every hundred</h2><span class="st-sub">one square, one percent</span></div>
	<div class="waffles">
		<Waffle title="Devices" items={pairs(data.device_breakdown)} />
		<Waffle title="How books were found" items={pairs(data.discovery_sources)} />
		<Waffle title="Formats read" items={formats} />
	</div>
</section>

<section class="st-card st-w4">
	<h2>Books opened</h2>
	<p class="st-sub -mt-2">different books per week</p>
	{#if velocity.length}
		<Columns cols={velocity} color={PAL.verdigris} />
	{:else}
		<p class="st-sub">No reads yet.</p>
	{/if}
	<h3 class="mt-1">Shelves</h3>
	{#if shelves.length}
		<table class="st-table">
			<tbody>
				{#each shelves.slice(0, 5) as s (s.name)}
					<tr>
						<td>{s.name}</td>
						{#if s.type === 'magic'}
							<td class="n text-muted" colspan="2">{s.views} view{s.views === 1 ? '' : 's'}</td>
						{:else}
							<td class="n st-up">{s.add ? `+${s.add}` : ''}</td>
							<td class="n st-dn">{s.remove ? `−${s.remove}` : ''}</td>
						{/if}
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="st-sub">No shelf changes.</p>
	{/if}
	<h3 class="mt-1">Failed sign-ins</h3>
	{#if fails.length}
		<table class="st-table">
			<tbody>
				{#each fails.slice(0, 6) as f, i (i)}
					<tr data-tip="{f.user} from {f.ip}\nlast {f.when}">
						<td>{f.user} <span class="st-sub">{f.ip}</span></td>
						<td class="n {f.n > 3 ? 'st-dn' : ''}">{f.n}×</td>
					</tr>
				{/each}
			</tbody>
		</table>
	{:else}
		<p class="st-sub">None.</p>
	{/if}
</section>

<style>
	.sm {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
		gap: 14px;
	}
	.mini {
		border-top: 1px solid var(--color-line);
		padding-top: 10px;
	}
	.mini b {
		font: 400 1.5rem var(--font-serif);
	}
	.ramp {
		width: 90px;
		height: 8px;
		border-radius: 4px;
		background: linear-gradient(90deg, var(--stat-ground), var(--stat-glow));
	}
	.bk {
		display: flex;
		gap: 10px;
		align-items: center;
	}
	.big {
		font: 400 2.75rem var(--font-serif);
	}
	.bullet {
		position: relative;
		height: 22px;
		border-radius: 4px;
		background: var(--stat-ground);
	}
	.bullet i {
		position: absolute;
		inset: 5px auto 5px 0;
		border-radius: 3px;
		background: #b07cc6;
	}
	.bullet u {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 2px;
		background: var(--color-fg);
	}
	.waffles {
		display: grid;
		gap: 18px;
		grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
	}
</style>
