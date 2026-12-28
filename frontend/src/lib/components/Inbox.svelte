<script lang="ts">
	// Top-bar inbox: books other people put forward for your library, and what children asked for
	// or uploaded.
	// Only there while something waits for an answer.
	import { invalidateAll } from '$app/navigation';
	import { base } from '$app/paths';
	import { ApiError, libraries, type BookDownload, type LibraryOffer } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import KidsWaiting from '$lib/components/KidsWaiting.svelte';
	import { session } from '$lib/state/session.svelte';

	let open = $state(false);
	let loading = $state(false);
	let busy = $state(false);
	let error = $state('');
	let done = $state('');
	let root: HTMLElement | undefined = $state();
	let offers = $state<LibraryOffer[]>([]);
	/** A request whose book is being picked: the inbox stays open behind that dialog. */
	let linking = $state<BookDownload | null>(null);

	const kids = $derived((session.user?.child_requests ?? 0) + (session.user?.child_uploads ?? 0));
	const count = $derived((session.user?.library_offers ?? 0) + kids);
	/** The kids' part stays until the inbox closes: it says what the last answer did. */
	let kidsShown = $state(false);
	$effect(() => {
		if (open && kids) kidsShown = true;
	});
	const say = (e: unknown) => (e instanceof ApiError ? e.message : 'Could not reach the server.');
	/** The people with offers here, in the order they appear. */
	const givers = $derived([...new Map(offers.filter((o) => o.from).map((o) => [o.from!.id, o.from!])).values()]);

	async function load() {
		loading = true;
		error = '';
		try {
			offers = session.user?.library_offers ? (await libraries.offers()).items : [];
		} catch (e) {
			error = say(e);
		} finally {
			loading = false;
		}
	}

	function toggle() {
		open = !open;
		done = '';
		kidsShown = false;
		if (open) load();
	}

	async function act(call: () => Promise<unknown>, message: string) {
		if (busy) return;
		busy = true;
		error = done = '';
		try {
			await call();
			done = message;
			await load();
			await invalidateAll();
		} catch (e) {
			error = say(e);
		} finally {
			busy = false;
		}
	}

	const answer = (list: LibraryOffer[], accept: boolean) =>
		act(
			() => libraries.answer(list.map((o) => o.book.id), accept),
			accept ? (list.length === 1 ? `“${list[0].book.title}” is in your library.` : `${list.length} books are in your library.`) : ''
		);
	const alwaysFrom = (person: { id: number; name: string }) =>
		act(() => libraries.trust(person.id, true), `Books from ${person.name} now go straight into your library. You can change that in your settings.`);

	function onpointerdown(e: PointerEvent) {
		if (open && !linking && root && !root.contains(e.target as Node)) open = false;
	}
	function onkeydown(e: KeyboardEvent) {
		if (open && !linking && e.key === 'Escape') {
			open = false;
			root?.querySelector<HTMLButtonElement>('button')?.focus();
		}
	}
</script>

<svelte:window {onpointerdown} {onkeydown} />

{#if count || open}
	<div class="relative" bind:this={root}>
		<button
			class="btn-ghost relative px-2.5 text-accent"
			title="Waiting for you"
			aria-haspopup="true"
			aria-expanded={open}
			aria-label="{count} waiting for your answer"
			onclick={toggle}
		>
			<Icon name="inbox" />
			{#if count}
				<span class="absolute top-0.5 right-0.5 min-w-4 rounded-full bg-accent px-1 text-center text-[0.65rem] leading-4 font-semibold text-accent-fg tabular-nums" aria-hidden="true">{count > 99 ? '99+' : count}</span>
			{/if}
		</button>

		{#if open}
			<section
				aria-label="Waiting for you"
				class="absolute right-0 z-40 mt-2 max-h-[75dvh] w-96 overflow-y-auto rounded-card border border-line bg-surface p-4 shadow-card max-sm:fixed max-sm:inset-x-4 max-sm:top-14 max-sm:w-auto"
			>
				{#if error}<p class="mb-3 text-sm text-danger" role="alert">{error}</p>{/if}
				{#if done}<p class="mb-3 text-sm text-success" role="status">{done}</p>{/if}
				{#if loading && !offers.length && !kidsShown}
					<p class="text-sm text-muted">Looking…</p>
				{:else if !offers.length && !kidsShown}
					<p class="text-sm text-muted">Nothing is waiting for you.</p>
				{/if}

				{#if offers.length}
					<h2 class="eyebrow">For your library</h2>
					<ul class="divide-y divide-line">
						{#each offers as o (o.book.id)}
							<li class="flex gap-3 py-3">
								<a class="w-11 shrink-0" href="{base}/book/{o.book.id}" onclick={() => (open = false)} tabindex="-1" aria-hidden="true">
									<Cover src={o.book.cover_url} srcset={o.book.cover_srcset} alt="" title={o.book.title} author={o.book.authors[0] ?? ''} seed={o.book.id} />
								</a>
								<div class="min-w-0 flex-1">
									<p class="text-sm break-words">
										{o.from?.name ?? 'Someone'} added <a class="font-serif text-base hover:text-accent" href="{base}/book/{o.book.id}" onclick={() => (open = false)}>{o.book.title}</a> for you.
									</p>
									<div class="mt-2 flex flex-wrap gap-2">
										<button type="button" class="btn-brass min-h-8 px-3 text-sm" disabled={busy} aria-label="Add {o.book.title}" onclick={() => answer([o], true)}>Add</button>
										<button type="button" class="btn-ghost min-h-8 px-3 text-sm" disabled={busy} aria-label="No thanks to {o.book.title}" onclick={() => answer([o], false)}>No thanks</button>
									</div>
								</div>
							</li>
						{/each}
					</ul>
					<div class="flex flex-col items-start gap-1.5 border-t border-line pt-3">
						{#if offers.length > 1}
							<button type="button" class="text-sm text-accent hover:underline" disabled={busy} onclick={() => answer(offers, true)}>Add all {offers.length}</button>
						{/if}
						{#each givers as person (person.id)}
							<button type="button" class="text-left text-sm text-accent hover:underline" disabled={busy} onclick={() => alwaysFrom(person)}>Always accept from {person.name}</button>
						{/each}
					</div>
				{/if}

				{#if kidsShown}
					<div class={offers.length ? 'mt-6' : ''}><KidsWaiting bind:linking onleave={() => (open = false)} /></div>
				{/if}
			</section>
		{/if}
	</div>
{/if}
