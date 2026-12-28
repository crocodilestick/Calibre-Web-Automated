<script lang="ts">
	// Announced books of series you own, each with "Add" and "Not interested". A press can be undone.
	import { base } from '$app/paths';
	import { ApiError, seriesNews, upcoming, type NextInSeries } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { colorsFor } from '$lib/spines';
	import { releaseLabel } from '$lib/upcoming';

	let {
		items,
		alone = false,
		waiting = false,
		fresh = [],
		label,
		onchanged
	}: {
		items: NextInSeries[];
		/** On the page of its own series: no link to it, and fuller button texts. */
		alone?: boolean;
		/** The book is on your Upcoming list already. */
		waiting?: boolean;
		/** Ids that get the "New" mark. */
		fresh?: number[];
		label: string;
		/** The list has to be loaded again. */
		onchanged: () => Promise<unknown>;
	} = $props();

	let busy = $state(0);
	let error = $state('');
	let said = $state<{ text: string; undo: () => Promise<unknown> } | null>(null);
	/** The book the server says the library has; adding again insists. */
	let owned = $state(0);

	async function act(n: NextInSeries, call: () => Promise<typeof said>) {
		if (busy) return;
		busy = n.id;
		error = '';
		said = null;
		try {
			said = await call();
			owned = 0;
			await onchanged();
		} catch (e) {
			if (e instanceof ApiError && e.code === 'already_in_library') {
				owned = n.id;
				error = `The library already seems to have “${n.title}”. Press the button again to add it anyway.`;
			} else error = e instanceof ApiError ? e.message : 'Could not reach the server.';
		} finally {
			busy = 0;
		}
	}

	const add = (n: NextInSeries) =>
		act(n, async () => {
			const { entry } = await upcoming.add({
				title: n.title,
				authors: n.authors,
				language: n.language ?? undefined,
				cover: n.cover,
				series: n.series.name,
				series_index: String(n.position),
				provider: n.provider,
				provider_id: n.provider_id,
				release_date: n.release_date ?? undefined,
				date_rough: n.date_rough,
				date_source: n.release_date ? (n.date_source ?? undefined) : undefined,
				force: owned === n.id
			});
			return {
				text:
					entry.state === 'waiting_approval'
						? `Added “${n.title}”. CWA looks for it once an admin approves it.`
						: n.release_date
							? `Added “${n.title}”. CWA looks for it from its release day.`
							: `Added “${n.title}”. CWA keeps checking for a date.`,
				undo: () => upcoming.cancel(entry.id)
			};
		});

	const hide = (n: NextInSeries) =>
		act(n, async () => {
			await seriesNews.hide(n.id);
			return { text: `“${n.title}” won’t be shown again.`, undo: () => seriesNews.unhide(n.id) };
		});

	async function undo() {
		const last = said;
		said = null;
		try {
			await last?.undo();
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'Could not reach the server.';
		}
		await onchanged();
	}
</script>

{#if said}
	<div class="mb-3">
		<Notice kind="success">
			<span class="[overflow-wrap:anywhere]">{said.text}</span>
			<button type="button" class="ml-2 underline underline-offset-2 hover:text-accent" onclick={undo}>Undo</button>
		</Notice>
	</div>
{/if}
{#if error}<div class="mb-3"><Notice kind="error"><span class="[overflow-wrap:anywhere]">{error}</span></Notice></div>{/if}

{#if items.length}
	<ul class="max-w-3xl divide-y divide-line border-y border-line" aria-label={label}>
		{#each items as n (n.id)}
			{@const [spine] = colorsFor(n.provider_id, n.title)}
			<li class="flex flex-wrap items-center gap-x-4 gap-y-3 py-4">
				{#if n.cover}
					<img src={n.cover} alt="" loading="lazy" referrerpolicy="no-referrer" class="h-20 w-14 shrink-0 rounded-[3px] object-cover ring-1 ring-edge" />
				{:else}
					<span class="h-20 w-14 shrink-0 rounded-[3px] ring-1 ring-edge" style="background:{spine}" aria-hidden="true"></span>
				{/if}
				<div class="min-w-0 flex-1 basis-48">
					<h3 class="font-serif text-xl leading-tight [overflow-wrap:anywhere]">
						{n.title}{#if fresh.includes(n.id)}<span class="ml-2 inline-block rounded-full border border-accent/40 px-2 align-middle font-sans text-[0.7rem] leading-5 font-medium text-accent">New</span>{/if}
					</h3>
					<p class="text-sm text-muted [overflow-wrap:anywhere]">
						{#if alone}
							{`Book ${n.position}`}
						{:else}
							<a class="underline decoration-line underline-offset-[3px] hover:text-accent" href="{base}/browse/series/{n.series.id}">{`${n.series.name} ${n.position}`}</a>
						{/if}
						{` · ${n.authors.join(', ')}`}
					</p>
					<p class="mt-1 text-sm tabular-nums {n.release_date ? 'text-accent' : 'text-subtle'}">{releaseLabel(n)}</p>
				</div>
				{#if waiting}
					<a class="text-sm text-muted underline decoration-line underline-offset-[3px] hover:text-accent" href="{base}/upcoming">On your Upcoming list</a>
				{:else}
					<div class="flex flex-wrap gap-2">
						<button type="button" class="btn-outline" disabled={!!busy} onclick={() => add(n)} aria-label={`Add ${n.title} to Upcoming`}>{alone ? 'Add to Upcoming' : 'Add'}</button>
						<button type="button" class="btn-ghost" disabled={!!busy} onclick={() => hide(n)} aria-label={`Not interested in ${n.title}`}>Not interested</button>
					</div>
				{/if}
			</li>
		{/each}
	</ul>
{/if}
