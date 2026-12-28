<script lang="ts">
	import { untrack } from 'svelte';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Toggle from '$lib/components/admin/Toggle.svelte';
	import { HOURS, WEEKDAYS } from '$lib/cwa-settings';
	import { Task } from '$lib/task.svelte';
	import type { Digest, NotificationChoice } from '$api';

	// Which messages one person, or one alert address, gets. Shows the events the server lists for
	// them and saves each change at once.
	let {
		chosen,
		save,
		digestHint
	}: {
		chosen: NotificationChoice;
		save: (changes: Partial<NotificationChoice>) => Promise<NotificationChoice>;
		digestHint: string;
	} = $props();

	let events = $state(untrack(() => ({ ...chosen.events })));
	let digest = $state<Digest>(untrack(() => ({ ...chosen.digest })));
	const uid = $props.id();
	const task = new Task();
	const requests = $derived('approved' in events);
	const answers = $derived('asked' in events);
	const admin = $derived('update' in events);

	// One after the other, so that the last click is also the last one saved.
	let last: Promise<unknown> = Promise.resolve();
	function put(changes: Partial<NotificationChoice>, undo: () => void) {
		last = last.then(async () => {
			if (!(await task.run(() => save(changes)))) undo();
		});
	}
	function flip(key: string, on: boolean) {
		events[key] = on;
		put({ events: { [key]: on } }, () => (events[key] = !on));
	}
	function change(changes: Partial<Digest>) {
		const before = digest;
		digest = { ...digest, ...changes };
		put({ digest }, () => (digest = before));
	}

	const EVERY = [
		{ value: 'off', label: 'Off' },
		{ value: 'day', label: 'Every day' },
		{ value: 'week', label: 'Every week' }
	] as const;
</script>

{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
<div class="grid grid-cols-1 gap-x-12 gap-y-5 {requests && answers ? 'sm:grid-cols-2' : ''}">
	{#if requests}
		<div>
			<h3 class="mb-1 text-sm font-semibold">Books you request</h3>
			<Toggle label="Request approved" bind:checked={() => events.approved, (on) => flip('approved', on)} />
			<Toggle label="Request declined or failed" hint="With the reason" bind:checked={() => events.declined, (on) => flip('declined', on)} />
			<Toggle label="Requested book is in the library" bind:checked={() => events.arrived, (on) => flip('arrived', on)} />
		</div>
	{/if}
	{#if 'series' in events}
		<div class="sm:order-last">
			<h3 class="mb-1 text-sm font-semibold">Your series</h3>
			<Toggle label="The next book is announced" hint="At most one message a week" bind:checked={() => events.series, (on) => flip('series', on)} />
		</div>
	{/if}
	{#if answers}
		<div>
			<h3 class="mb-1 text-sm font-semibold">{admin ? 'Running the server' : 'Requests you answer'}</h3>
			<Toggle label="Someone requests a book" bind:checked={() => events.asked, (on) => flip('asked', on)} />
			<Toggle label="A requested book failed" bind:checked={() => events.request_failed, (on) => flip('request_failed', on)} />
			{#if admin}
				<Toggle label="A file could not be imported" bind:checked={() => events.import_failed, (on) => flip('import_failed', on)} />
				<Toggle label="Books wait in Review" hint="At most one message an hour" bind:checked={() => events.review, (on) => flip('review', on)} />
				<Toggle label="A new version of CWA is out" bind:checked={() => events.update, (on) => flip('update', on)} />
			{/if}
		</div>
	{/if}
</div>

<fieldset class="mt-5 border-t border-line pt-4">
	<legend class="sr-only">New books in the library</legend>
	<p class="text-sm font-semibold"><span aria-hidden="true">New books in the library</span><WikiHelp label="New books in the library" /></p>
	<div class="mt-2 flex flex-wrap items-center gap-3 text-sm text-muted">
		<div class="inline-flex rounded-card border border-line p-0.5">
			{#each EVERY as every (every.value)}
				{@const on = digest.every === every.value}
				<label data-search="skip" class="cursor-pointer rounded-[calc(var(--radius-card)-2px)] px-3 py-1.5 has-focus-visible:outline-2 has-focus-visible:outline-accent {on ? 'bg-accent text-accent-fg' : 'hover:text-fg'}">
					<input type="radio" class="sr-only" name="{uid}-every" value={every.value} checked={on} onchange={() => change({ every: every.value })} />
					{every.label}
				</label>
			{/each}
		</div>
		{#if digest.every === 'week'}
			<select class="input w-auto" aria-label="Day of the week" value={digest.day} onchange={(e) => change({ day: Number(e.currentTarget.value) })}>
				{#each WEEKDAYS as day, n (day.value)}<option value={n}>{day.label}</option>{/each}
			</select>
		{/if}
		{#if digest.every !== 'off'}
			<select class="input w-auto" aria-label="Time of day" value={digest.hour} onchange={(e) => change({ hour: Number(e.currentTarget.value) })}>
				{#each HOURS as hour, n (hour.value)}<option value={n}>{hour.label}</option>{/each}
			</select>
		{/if}
	</div>
	<p class="mt-2 text-xs text-subtle">{digestHint}</p>
</fieldset>
