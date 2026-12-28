<script lang="ts">
	// My reading: hours, streak and goal of the signed-in reader (cps/api/reading_stats.py).
	import { base } from '$app/paths';
	import { reading } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import StatsTip from '$lib/components/stats/StatsTip.svelte';
	import { plural } from '$lib/i18n';
	import {
		SOURCE_NAMES,
		calendar,
		duration,
		favourite,
		goalLine,
		hourLabel,
		longDay,
		monthName,
		shortDay,
		weekLine,
		weekday
	} from '$lib/reading/shape';
	import { SPINE_PALETTE } from '$lib/spines';
	import { PAL, SLOTS, heat } from '$lib/stats/palette';

	let { data } = $props();
	const s = $derived(data.stats);
	const cal = $derived(calendar(s));
	const best = $derived(favourite(s.clock));
	const clockMax = $derived(Math.max(1, ...s.clock.flat()));
	const weekMax = $derived(Math.max(1, ...s.week.days));
	const todayIndex = $derived((new Date(`${s.today}T00:00:00Z`).getUTCDay() + 6) % 7);
	const monthMax = $derived(Math.max(1, ...s.months.map((m) => m.seconds)));
	const bookMax = $derived(Math.max(1, ...s.books.map((b) => b.seconds)));
	const tagMax = $derived(Math.max(1, ...s.tags.map((t) => t.seconds)));
	const sourceSum = $derived(s.sources.reduce((a, x) => a + x.seconds, 0));
	const sourceColor = { web: PAL.brass, readest: PAL.lapis, koreader: PAL.verdigris, kobo: PAL.madder };
	const readDays = $derived(Object.keys(s.days).length);
	const empty = $derived(!s.total_seconds && !readDays);

	// The goal: a shelf with a place for every book, filled as they are finished.
	let changed = $state<{ books: number | null } | null>(null);
	const goal = $derived({ ...s.goal, books: changed ? changed.books : s.goal.books });
	let editing = $state(false);
	let draft = $state<number | null>(12);
	let saving = $state(false);
	let goalError = $state('');
	const places = $derived(Math.max(goal.books ?? 0, goal.finished));
	/** Above this many the shelf would be a comb; a plank fills up instead. */
	const SHELF_MAX = 60;
	// Without the cream one, which disappears on a daylight wall.
	const CLOTHS = SPINE_PALETTE.map((c) => c[0]).filter((c) => c !== '#ede4cf');
	const spine = (i: number) => CLOTHS[(i * 7 + 3) % CLOTHS.length];
	const spineHeight = (i: number) => 68 + ((i * 37) % 29);

	function edit() {
		draft = goal.books ?? 12;
		goalError = '';
		editing = true;
	}
	async function saveGoal(books: number | null) {
		saving = true;
		goalError = '';
		try {
			changed = await reading.setGoal(books);
			editing = false;
		} catch (e) {
			goalError = e instanceof Error ? e.message : 'The goal could not be saved.';
		} finally {
			saving = false;
		}
	}
</script>

<svelte:head><title>My reading · CWA</title></svelte:head>

<StatsTip />
<div class="mx-auto max-w-6xl">
	<PageHeader
		heading="My *reading*"
		subtitle={empty ? '' : `${duration(s.year_seconds)} in the last year, in ${plural(s.sittings, 'sitting')}.`}
	/>

	{#if empty}
		<section class="mb-10 rounded-lg border border-line bg-surface p-6 sm:p-8">
			<h2 class="font-serif text-3xl">Nothing on the clock yet.</h2>
			<p class="mt-2 max-w-prose text-sm text-muted">
				Open a book here in the web reader and your time starts counting. A synced Kobo and Readest report theirs by
				themselves, and KOReader can send its whole reading history.
			</p>
			<a class="btn-outline mt-5" href="{base}/settings/koreader/manual#statistics">Bring KOReader's history</a>
		</section>
	{/if}

	<div class="mb-12 grid grid-cols-1 gap-10 md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] md:gap-12">
		<!-- Streak -->
		<section aria-labelledby="streak">
			<h2 id="streak" class="eyebrow">Streak</h2>
			<p class="mt-1 flex items-baseline gap-3">
				<span class="font-serif text-7xl leading-none text-accent tabular-nums">{s.streak.current.toLocaleString()}</span>
				<span class="text-muted">{s.streak.current === 1 ? 'day in a row' : 'days in a row'}</span>
			</p>
			<p class="mt-3 text-sm text-muted">
				{#if s.streak.current && !s.streak.today}Read something today to keep it going.
				{:else if s.streak.current}Today counts already.
				{:else}Read today to start a new one.{/if}
				{#if s.streak.longest > s.streak.current && s.streak.from && s.streak.to}
					Your longest was {plural(s.streak.longest, 'day')}, until {shortDay(s.streak.to)}.
				{:else if s.streak.longest > 1}This is your longest yet.{/if}
			</p>
		</section>

		<!-- This week -->
		<section aria-labelledby="week">
			<div class="flex flex-wrap items-baseline justify-between gap-x-4">
				<h2 id="week" class="font-serif text-3xl">This week, {duration(s.week.seconds)}</h2>
				<p class="text-sm text-muted">{weekLine(s.week)}</p>
			</div>
			<div class="mt-4 grid grid-cols-7 gap-2">
				{#each s.week.days as seconds, i (i)}
					<div class="flex flex-col gap-1.5" data-tip="{weekday(i)}{'\n'}{duration(seconds)}">
						<div class="flex h-20 items-end border-b-4 border-[var(--cwa-plank,var(--color-line))]">
							<span class="w-full rounded-t-[3px]" style="height:{(seconds / weekMax) * 100}%;min-height:{seconds ? 3 : 0}px;background:{PAL.brass}"></span>
						</div>
						<span class="text-center text-xs {i === todayIndex ? 'text-accent' : 'text-subtle'}">{weekday(i, 'short')}</span>
						<span class="sr-only">{duration(seconds)}</span>
					</div>
				{/each}
			</div>
		</section>
	</div>

	<!-- Goal -->
	<section aria-labelledby="goal" class="mb-14">
		<div class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-2">
			<h2 id="goal" class="font-serif text-3xl">
				{#if goal.books}{goal.finished} of {goal.books} books in {goal.year}{:else}{plural(goal.finished, 'book')} finished in {goal.year}{/if}
			</h2>
			{#if !editing}
				<div class="flex items-center gap-3">
					{#if goal.books}<span class="text-sm text-muted">{goalLine(goal)}</span>{/if}
					<button type="button" class={goal.books ? 'btn-ghost' : 'btn-outline'} onclick={edit}>{goal.books ? 'Change goal' : 'Set a goal'}</button>
				</div>
			{/if}
		</div>
		{#if editing}
			<form
				class="mt-3 flex flex-wrap items-center gap-2 text-sm"
				onsubmit={(e) => {
					e.preventDefault();
					if (draft) saveGoal(Math.round(draft));
				}}
			>
				<label class="flex items-center gap-2">Books to finish in {goal.year}
					<input class="input w-24" type="number" min="1" max="1000" step="1" required bind:value={draft} />
				</label>
				<button class="btn-primary" disabled={saving}>Save goal</button>
				<button type="button" class="btn-ghost" onclick={() => (editing = false)}>Cancel</button>
				{#if goal.books}<button type="button" class="btn-ghost" disabled={saving} onclick={() => saveGoal(null)}>Remove goal</button>{/if}
				{#if goalError}<p class="w-full text-danger" role="alert">{goalError}</p>{/if}
			</form>
		{/if}
		{#if places > 0 && places <= SHELF_MAX}
			<div class="shelf mt-6" aria-hidden="true">
				{#each { length: places } as _, i (i)}
					<span class={i < goal.finished ? '' : 'gap'} style="height:{spineHeight(i)}%;{i < goal.finished ? `background:${spine(i)}` : ''}"></span>
				{/each}
			</div>
			<div class="plank"></div>
		{:else if goal.books}
			<div class="mt-6 h-3 overflow-hidden rounded-sm bg-[var(--stat-ground)]" aria-hidden="true">
				<div class="h-full" style="width:{Math.min(100, (goal.finished / goal.books) * 100)}%;background:{PAL.brass}"></div>
			</div>
		{/if}
	</section>

	{#if !empty}
		<!-- The year -->
		<section aria-labelledby="days" class="mb-14">
			<h2 id="days" class="font-serif text-3xl">You read on {plural(readDays, 'day')} of the last year</h2>
			<!-- On a phone the year scrolls; it starts at today. -->
			<div class="thin-scroll mt-4 overflow-x-auto pb-2" {@attach (el) => { el.scrollLeft = el.scrollWidth; }}>
				<div class="relative min-w-[44rem] pt-5">
					{#each cal.months as m (m.month)}
						<span class="absolute top-0 text-[0.65rem] text-subtle" style="left:{(m.column / cal.weeks.length) * 100}%">{monthName(m.month)}</span>
					{/each}
					<div class="cal" style="--weeks:{cal.weeks.length}" role="img" aria-label="Reading time per day over the last year">
						{#each cal.weeks as week, w (w)}
							{#each week as cell, d (d)}
								{#if cell}
									<i
										style="grid-column:{w + 1};grid-row:{d + 1};background:{heat(cell.level / 4)}"
										data-tip="{longDay(cell.iso)}{'\n'}{cell.seconds === null ? 'No reading' : cell.seconds ? duration(cell.seconds) : 'Read, time not known'}"
									></i>
								{/if}
							{/each}
						{/each}
					</div>
				</div>
			</div>
		</section>

		<div class="mb-14 grid grid-cols-1 gap-12 lg:grid-cols-2">
			<!-- Weekday and hour -->
			{#if best}
				<section aria-labelledby="clock">
					<h2 id="clock" class="font-serif text-3xl">{weekday(best.day)} is your day, {hourLabel(best.hour)} your hour</h2>
					<div class="clock mt-5" role="img" aria-label="Reading time by weekday and hour">
						{#each s.clock as row, d (d)}
							<span class="pr-2 text-right text-xs text-subtle">{weekday(d, 'short')}</span>
							{#each row as seconds, h (h)}
								<i style="background:{heat(seconds / clockMax)}" data-tip="{weekday(d)}, {hourLabel(h)}{'\n'}{duration(seconds)}"></i>
							{/each}
						{/each}
						<span></span>
						{#each [0, 6, 12, 18] as h (h)}<span class="col-span-6 text-[0.65rem] text-subtle">{hourLabel(h)}</span>{/each}
					</div>
				</section>
			{/if}

			<!-- Months -->
			<section aria-labelledby="months">
				<h2 id="months" class="font-serif text-3xl">Month by month</h2>
				<div class="mt-5 grid grid-cols-12 gap-1.5">
					{#each s.months as m (m.month)}
						<div class="flex flex-col items-center gap-1" data-tip="{monthName(m.month, 'long')}{'\n'}{duration(m.seconds)}{'\n'}{plural(m.finished, 'book')} finished">
							<div class="flex h-32 w-full items-end">
								<span class="w-full rounded-t-[3px]" style="height:{(m.seconds / monthMax) * 100}%;min-height:{m.seconds ? 2 : 0}px;background:{PAL.verdigris}"></span>
							</div>
							<span class="text-[0.65rem] text-subtle">{monthName(m.month)}</span>
							<span class="h-4 text-xs text-accent tabular-nums">{m.finished || ''}</span>
						</div>
					{/each}
				</div>
				<p class="mt-2 text-xs text-subtle">Columns are hours read, the number under each is books finished.</p>
			</section>
		</div>

		{#if s.books.length}
			<section aria-labelledby="books" class="mb-14">
				<h2 id="books" class="font-serif text-3xl">Where the hours went</h2>
				<ol class="mt-5 grid grid-cols-1 gap-x-12 gap-y-4 md:grid-cols-2">
					{#each s.books as b (b.id)}
						<li>
							<a href="{base}/book/{b.id}" class="group flex items-center gap-4">
								<span class="w-11 shrink-0"><Cover src={b.cover_url} srcset={b.cover_srcset} alt="" title={b.title} author={b.authors[0] ?? ''} seed={b.id} /></span>
								<span class="min-w-0 flex-1">
									<span class="block truncate font-serif text-xl leading-tight group-hover:text-accent">{b.title}</span>
									<span class="mt-1.5 block h-2 rounded-sm" style="width:{(b.seconds / bookMax) * 100}%;min-width:3px;background:{PAL.brass}"></span>
									<span class="mt-1.5 block text-xs text-muted">{duration(b.seconds)} in {plural(b.sittings, 'sitting')}, last on {shortDay(b.last)}</span>
								</span>
							</a>
						</li>
					{/each}
				</ol>
			</section>
		{/if}

		<div class="mb-12 grid grid-cols-1 gap-12 md:grid-cols-2">
			{#if s.tags.length}
				<section aria-labelledby="tags">
					<h2 id="tags" class="font-serif text-3xl">Hours by tag</h2>
					<ul class="mt-5 flex flex-col gap-2.5">
						{#each s.tags as t, i (t.name)}
							<li class="grid grid-cols-[minmax(0,9rem)_1fr_4.5rem] items-center gap-3 text-sm">
								<span class="truncate">{t.name}</span>
								<span class="h-2.5 rounded-sm" style="width:{(t.seconds / tagMax) * 100}%;min-width:2px;background:{SLOTS[i % SLOTS.length]}"></span>
								<span class="text-right text-muted tabular-nums">{duration(t.seconds)}</span>
							</li>
						{/each}
					</ul>
				</section>
			{/if}
			{#if sourceSum}
				<section aria-labelledby="sources">
					<h2 id="sources" class="font-serif text-3xl">Where you read</h2>
					<div class="mt-5 flex h-4 gap-[2px] overflow-hidden rounded-sm" aria-hidden="true">
						{#each s.sources as x (x.source)}<span style="flex:{x.seconds};min-width:3px;background:{sourceColor[x.source]}"></span>{/each}
					</div>
					<ul class="mt-4 flex flex-col gap-2 text-sm">
						{#each s.sources as x (x.source)}
							<li class="flex items-center gap-2">
								<span class="h-3 w-2.5 rounded-[2px]" style="background:{sourceColor[x.source]}"></span>
								<span class="flex-1">{SOURCE_NAMES[x.source]}</span>
								<span class="text-muted tabular-nums">{duration(x.seconds)}</span>
							</li>
						{/each}
					</ul>
				</section>
			{/if}
		</div>
	{/if}

	<footer class="mb-6 max-w-prose text-xs leading-relaxed text-subtle">
		{#if s.total_seconds > s.year_seconds}
			{duration(s.total_seconds)} in all.
			{#if s.undated_seconds}Your Kobo counted {duration(s.undated_seconds)} of that before CWA kept dates, so it is in the total only.{/if}
		{/if}
		The web reader counts while a book is in view and pages turn, and stops after 5 minutes without a sign of you. A
		Kobo reports minutes when it syncs, so its time has a day but no hour. Only you see this page.
		<a class="text-accent hover:underline" href="{base}/settings/koreader/manual#statistics">Bring KOReader's history <Icon name="chevron_right" size={12} class="inline" /></a>
	</footer>
</div>

<style>
	.shelf {
		display: flex;
		align-items: end;
		gap: 3px;
		height: 5.5rem;
		padding: 0 0.5rem;
	}
	.shelf span {
		flex: 1;
		max-width: 26px;
		border-radius: 2px 2px 0 0;
	}
	.shelf .gap {
		border: 1px dashed color-mix(in srgb, var(--color-subtle) 55%, transparent);
		border-bottom: 0;
	}
	.cal {
		display: grid;
		grid-template-columns: repeat(var(--weeks), minmax(0, 1fr));
		grid-template-rows: repeat(7, auto);
		gap: 3px;
	}
	.cal i {
		aspect-ratio: 1;
		border-radius: 2px;
	}
	.clock {
		display: grid;
		grid-template-columns: auto repeat(24, minmax(0, 1fr));
		align-items: center;
		gap: 3px;
	}
	.clock i {
		aspect-ratio: 1 / 1.5;
		border-radius: 2px;
	}
</style>
