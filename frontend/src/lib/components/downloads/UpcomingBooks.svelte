<script lang="ts">
	import { invalidate } from '$app/navigation';
	import { base } from '$app/paths';
	import { upcoming, type AdminUpcomingBook } from '$api';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import { reviewQueue } from '$lib/state/review.svelte';
	import { Task } from '$lib/task.svelte';
	import { nextStep, releaseLabel } from '$lib/upcoming';

	// The admin's view of everyone's Upcoming list, finds that need an answer first.
	let { items }: { items: AdminUpcomingBook[] } = $props();

	const task = new Task();
	async function act(call: () => Promise<unknown>, done: string) {
		await task.run(call, done);
		await invalidate('admin:requests');
		reviewQueue.refresh();
	}
	const busyStates = ['queued', 'downloading', 'transferring', 'importing'];
	const downloading = (b: AdminUpcomingBook) => b.people.some((p) => busyStates.includes(p.state));
	const names = (b: AdminUpcomingBook) => b.people.map((p) => p.user.name).join(', ');
</script>

<Section title="Upcoming" description="Books people wait for. CWA searches your download sources from release day: daily for two weeks, then weekly">
	{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if items.length}
		<ul class="divide-y divide-line border-y border-line" aria-label="Upcoming books">
			{#each items as b (b.id)}
				<li class="py-4">
					<div class="flex flex-wrap items-center gap-x-4 gap-y-3">
						<div class="min-w-0 flex-1 basis-56">
							<p class="break-words"><span class="font-serif text-lg leading-tight">{b.title}</span><span class="text-sm text-muted">{' · '}{b.authors.join(', ')}</span></p>
							<p class="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-subtle tabular-nums">
								<span class={b.out ? '' : 'text-accent'}>{releaseLabel(b)}</span>
								<span>{downloading(b) ? 'Downloading' : nextStep(b)}</span>
								{#if b.tries}<span>{b.tries} {b.tries === 1 ? 'search' : 'searches'} so far</span>{/if}
								<span>for {names(b)}</span>
								{#if b.out && !b.searchable}<a class="text-accent hover:underline" href="{base}/upload">Upload it</a>{/if}
							</p>
							{#if b.last_error}<p class="mt-1 text-sm break-words text-muted">{b.last_error}</p>{/if}
						</div>
						{#if b.searchable && !downloading(b)}
							<button class="btn-ghost" disabled={task.busy} aria-label="Search now for {b.title}" onclick={() => act(() => upcoming.searchNow(b.id), `Searching for “${b.title}” within half a minute.`)}>Search now</button>
						{/if}
					</div>
					{#if b.candidate}
						{@const c = b.candidate}
						<div class="mt-3 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl bg-surface-2 px-4 py-3">
							<div class="min-w-0 flex-1 basis-56 text-sm">
								<p class="font-semibold">Is this it?</p>
								<p class="break-words">{c.title}{c.authors.length ? ` · ${c.authors.join(', ')}` : ''}</p>
								<p class="text-xs text-subtle">On {c.source}{c.format ? ` · ${c.format.toUpperCase()}` : ''}{c.size ? ` · ${c.size}` : ''} · Not sure because {c.reason}</p>
							</div>
							<div class="flex gap-2">
								<button class="btn-ghost" disabled={task.busy} aria-label="No, not {b.title}" onclick={() => act(() => upcoming.answer(b.id, false), 'CWA won’t offer that one again.')}>No</button>
								<button class="btn-primary" disabled={task.busy} aria-label="Yes, download {b.title}" onclick={() => act(() => upcoming.answer(b.id, true), `Downloading “${b.title}”.`)}>Yes, download</button>
							</div>
						</div>
					{/if}
				</li>
			{/each}
		</ul>
	{:else}
		<p class="text-sm text-muted">Nobody waits for a book. Add one on the <a class="text-accent hover:underline" href="{base}/upcoming">Upcoming page</a>.</p>
	{/if}
</Section>
