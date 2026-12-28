<script lang="ts">
	import { base } from '$app/paths';
	import type { Snippet } from 'svelte';
	import { requestLabel, requestName } from '$lib/downloads';
	import { ApiError, sources, type BookDownload } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { colorsFor } from '$lib/spines';

	// Book requests sent to download sources, with live state. Polls every 5 s while any is under way.
	let {
		items = $bindable([]),
		everyone = false,
		limit = 20,
		compact = false,
		waiting,
		shown,
		action
	}: {
		items?: BookDownload[];
		everyone?: boolean;
		limit?: number;
		compact?: boolean;
		/** false leaves out requests an admin still has to approve. */
		waiting?: boolean;
		/** The ones to list, when that isn't all of ``items`` (which are what gets refreshed). */
		shown?: BookDownload[];
		/** A control at the end of each row. */
		action?: Snippet<[BookDownload]>;
	} = $props();

	let error = $state('');
	let busy = false;
	const running = $derived(items.some(sources.isActive));

	export async function refresh() {
		if (busy) return;
		busy = true;
		try {
			items = (await sources.downloads({ all: everyone, limit, waiting })).items;
			error = '';
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'Could not reach the server.';
		} finally {
			busy = false;
		}
	}

	$effect(() => {
		if (!running) return;
		const timer = setInterval(refresh, error ? 15_000 : 5_000);
		return () => clearInterval(timer);
	});

	let cancelling = $state<number | null>(null);
	let refused = $state<{ id: number; why: string } | null>(null);
	async function cancel(d: BookDownload) {
		cancelling = d.id;
		refused = null;
		try {
			const now = await sources.cancel(d.id);
			items = items.map((i) => (i.id === d.id ? now : i));
		} catch (e) {
			refused = { id: d.id, why: e instanceof ApiError ? e.message : 'Could not reach the server' };
			await refresh();
		} finally {
			cancelling = null;
		}
	}

	function eta(s: number | null) {
		if (s === null || s <= 0) return '';
		if (s < 90) return `${s} s left`;
		if (s < 5400) return `${Math.round(s / 60)} min left`;
		return `${Math.round(s / 3600)} h left`;
	}

	function pct(d: BookDownload) {
		if (d.state === 'in_library' || d.state === 'in_review' || d.state === 'importing' || d.state === 'transferring') return 100;
		return Math.round((d.progress ?? 0) * 100);
	}

	const when = (iso: string) =>
		new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
</script>

{#if error}
	<p class="mb-3 flex items-start gap-2 rounded-xl bg-danger/10 px-3 py-2.5 text-sm text-danger" role="alert">
		<Icon name="alert" size={16} class="mt-0.5 shrink-0" />
		<span>Couldn't refresh downloads: {error}</span>
	</p>
{/if}

<ul class="flex flex-col divide-y divide-line border-y border-line" aria-live="polite">
	{#each shown ?? items as d (d.id)}
		{@const [spine] = colorsFor(d.item_id || String(d.id), d.title)}
		{@const active = sources.isActive(d)}
		<li class="flex gap-3 {compact ? 'py-3' : 'py-4'}">
			<span class="h-12 w-2 shrink-0 rounded-[2px] {compact ? '' : 'sm:h-14 sm:w-2.5'}" style="background:{spine}" aria-hidden="true"></span>
			<div class="flex min-w-0 flex-1 flex-col gap-1.5">
				<div class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
					<p class="min-w-0 break-words">
						{#if d.book_id}
							<a class="font-serif text-lg leading-tight hover:text-accent" href="{base}/book/{d.book_id}">{requestName(d)}</a>
						{:else}
							<span class="font-serif text-lg leading-tight">{requestName(d)}</span>
						{/if}
						{#if d.authors.length}<span class="text-sm text-muted"> · {d.authors.join(', ')}</span>{/if}
					</p>
					<span
						class="inline-flex shrink-0 items-center gap-2.5 text-sm leading-none font-semibold tabular-nums {d.state === 'failed'
							? 'text-danger'
							: d.state === 'in_library'
								? 'text-accent'
								: 'text-fg'}"
					>
						{#if active}<span class="size-2 shrink-0 animate-pulse rounded-full bg-accent" aria-hidden="true"></span>{/if}<span>{requestLabel(d)}</span>
					</span>
				</div>
				{#if active}
					<div
						class="h-1.5 overflow-hidden rounded-full bg-surface-2"
						role="progressbar"
						aria-valuemin="0"
						aria-valuemax="100"
						aria-valuenow={pct(d)}
						aria-label="{d.title} progress"
					>
						<div
							class="h-full rounded-full bg-accent transition-[width] duration-500 {d.state !== 'downloading' ? 'animate-pulse' : ''}"
							style="width:{Math.max(pct(d), 4)}%"
						></div>
					</div>
				{/if}
				<div class="flex flex-wrap gap-x-4 gap-y-1 text-xs text-subtle tabular-nums">
					<span>Asked {when(d.created_at)}</span>
					{#if d.state === 'downloading' && eta(d.eta_seconds)}<span>{eta(d.eta_seconds)}</span>{/if}
					{#if d.kind === 'audiobooks'}<span>Audiobook</span>{/if}
					{#if d.source}<span>from {d.source.name}</span>{/if}
					{#if everyone}<span>by {d.user.name}</span>{/if}
					{#if d.book_id}<a class="text-accent hover:underline" href="{base}/book/{d.book_id}">Open the book</a>{/if}
				</div>
				{#if d.state === 'declined' && d.error}
					<p class="text-sm break-words text-muted">Reason: {d.error}</p>
				{:else if d.error}<p class="text-sm break-words {d.state === 'failed' ? 'text-danger' : 'text-muted'}">{d.error}</p>{/if}
				{#if refused?.id === d.id}<p class="text-sm break-words text-danger" role="alert">Not cancelled: {refused.why}.</p>{/if}
				{#if d.can_cancel}
					<button class="self-start text-sm text-accent hover:underline disabled:opacity-60" disabled={cancelling === d.id}
						aria-label="Cancel {requestName(d)}" onclick={() => cancel(d)}>{cancelling === d.id ? 'Cancelling…' : 'Cancel'}</button>
				{/if}
			</div>
			{@render action?.(d)}
		</li>
	{/each}
</ul>
