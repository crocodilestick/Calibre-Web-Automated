<script lang="ts">
	import { lists } from '$api';
	import { goto, invalidate } from '$app/navigation';
	import { navigating, page } from '$app/state';
	import BookGrid from '$lib/components/BookGrid.svelte';
	import BookToolbar from '$lib/components/BookToolbar.svelte';
	import PageHeader from '$lib/components/PageHeader.svelte';
	import Pager from '$lib/components/Pager.svelte';
	import SortSelect from '$lib/components/SortSelect.svelte';
	import { withParams } from '$lib/paging';
	import { session } from '$lib/state/session.svelte';
	import { LISTS } from '../kinds';

	let { data } = $props();
	const info = $derived(LISTS[data.kind]);
	const list = $derived(data.list);
	const otherUser = $derived(
		data.kind === 'downloads' && list.user && list.user.id !== session.user?.id ? list.user : null
	);
	const count = $derived(`${list.total.toLocaleString()} ${list.total === 1 ? 'book' : 'books'}`);
	const subtitle = $derived(
		data.kind === 'discover'
			? 'A fresh handful from the stacks every visit'
			: otherUser
				? `Downloaded by ${otherUser.name} · ${count}`
				: count
	);
	const emptyText = $derived(otherUser ? `${otherUser.name} hasn't downloaded anything yet.` : info.empty);

	let shuffling = $state(false);
	async function shuffle() {
		shuffling = true;
		try {
			await invalidate('app:list');
		} finally {
			shuffling = false;
		}
	}

	function pickUser(event: Event) {
		const id = (event.currentTarget as HTMLSelectElement).value;
		goto(withParams(page.url, { user_id: id || null, page: null }), { keepFocus: true, noScroll: true });
	}

	const matching = $derived(
		data.kind === 'discover'
			? null
			: {
					total: list.total,
					fetch: (p: number, per_page: number) =>
						lists.get(data.kind, { page: p, per_page, sort: list.sort as never, user_id: list.user?.id })
				}
	);
</script>

<svelte:head><title>{info.label} · CWA</title></svelte:head>

<PageHeader heading={info.heading} {subtitle}>
	{#snippet actions()}
		{#if data.users.length}
			<label class="flex items-center gap-2 text-sm text-muted">
				<span class="hidden sm:inline">Reader</span>
				<select class="input w-auto max-w-48 py-1.5 pr-8" value={String(list.user?.id ?? '')} onchange={pickUser}>
					{#if session.user && !data.users.some((u) => u.id === session.user?.id)}
						<option value={String(session.user.id)}>{session.user.name} (0)</option>
					{/if}
					{#each data.users as user (user.id)}
						<option value={String(user.id)}>{user.name} ({user.count})</option>
					{/each}
				</select>
			</label>
		{/if}
		{#if info.sorts}
			<SortSelect value={list.sort} options={info.sorts} />
		{:else if data.kind === 'discover'}
			<label class="flex items-center gap-2 text-sm text-muted">
				<input
					type="checkbox"
					class="accent-[var(--color-accent)]"
					checked={page.url.searchParams.get('unread') === '1'}
					onchange={(e) => goto(withParams(page.url, { unread: e.currentTarget.checked ? '1' : null }), { keepFocus: true, noScroll: true })}
				/>
				Unread only
			</label>
			<button type="button" class="btn-outline" onclick={shuffle} disabled={shuffling || !!navigating.to}>
				{shuffling ? 'Shuffling…' : 'Shuffle again'}
			</button>
		{/if}
	{/snippet}
	{#snippet tools()}<BookToolbar items={list.items} {matching} part="switches" />{/snippet}
</PageHeader>

<div class:opacity-60={shuffling} class="transition-opacity" aria-busy={shuffling}>
	<BookGrid items={list.items} {matching} inHeader empty={emptyText} />
</div>
{#if data.kind !== 'discover'}
	<Pager page={list.page} pages={list.pages} />
{/if}
