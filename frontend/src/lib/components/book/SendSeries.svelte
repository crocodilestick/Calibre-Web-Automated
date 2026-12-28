<script lang="ts">
	// #722: send every book of the series to eReader email in one go, through the bulk send
	// (one email per book and address). Same choices as the one-book dialog: which of the
	// user's addresses, extra addresses, and a preferred format.
	import { actions, bulk, type BookListItem, type EreaderOptions } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { session } from '$lib/state/session.svelte';
	import { Task } from '$lib/task.svelte';
	import EreaderRecipients from './EreaderRecipients.svelte';
	import InlineNote from './InlineNote.svelte';

	let { books, name }: { books: BookListItem[]; name: string } = $props();

	const task = new Task();
	const canSend = $derived(session.loggedIn && session.can('download'));
	let open = $state(false);
	let box = $state<HTMLElement>();
	let ereaders = $state<EreaderOptions | null>(null);
	let loadError = $state('');
	let chosen = $state<string[]>([]);
	let extra = $state('');
	let format = $state('');
	const formats = $derived([...new Set(books.flatMap((b) => (b.formats ?? []).map((f) => f.toUpperCase())))].sort());

	async function toggle() {
		open = !open;
		if (!open || ereaders) return;
		loadError = '';
		try {
			ereaders = await actions.ereaders();
			chosen = [...ereaders.emails];
		} catch (e) {
			loadError = e instanceof Error ? e.message : String(e);
		}
	}

	async function send(e: SubmitEvent) {
		e.preventDefault();
		if (!ereaders) return;
		const added = extra.split(/[,\s]+/).map((x) => x.trim()).filter(Boolean);
		const recipients = [...chosen, ...added];
		if (!recipients.length) {
			task.error = 'Choose at least one address';
			return;
		}
		const usingDefault = added.length === 0 && chosen.length === ereaders.emails.length;
		const r = await task.run(() =>
			bulk.run('send', books.map((b) => b.id), {
				...(format ? { format } : {}),
				...(usingDefault ? {} : { email: recipients.join(',') })
			})
		);
		if (!r) return;
		open = false;
		extra = '';
		const failed = r.failed.length ? ` · ${r.failed.length} could not be sent (${r.failed[0].message})` : '';
		const to = recipients.length === 1 ? recipients[0] : `${recipients.length} addresses`;
		task.done = `${r.ok.length} of ${books.length} queued for ${to}${failed}`;
	}

	// Close on Escape or a click outside, like the one-book send panel.
	$effect(() => {
		if (!open) return;
		const onKey = (e: KeyboardEvent) => e.key === 'Escape' && (open = false);
		const onClick = (e: MouseEvent) => box && !box.contains(e.target as Node) && (open = false);
		window.addEventListener('keydown', onKey);
		window.addEventListener('click', onClick, true);
		return () => {
			window.removeEventListener('keydown', onKey);
			window.removeEventListener('click', onClick, true);
		};
	});
</script>

{#if canSend}
	<div class="relative mt-3 px-2" bind:this={box}>
		<button type="button" class="btn-ghost min-h-9 px-3 text-sm" aria-expanded={open} disabled={task.busy} onclick={toggle}>
			<Icon name="monitor" size={15} />{task.busy ? 'Queuing…' : 'Send series to eReader'}
		</button>
		{#if open}
			<div class="absolute top-full left-2 z-30 mt-2 w-80 max-w-[calc(100vw-2rem)] rounded-xl border border-line bg-surface p-4 shadow-card" role="dialog" aria-label="Send series to eReader">
				{#if loadError}
					<p class="text-sm text-danger" role="alert">{loadError}</p>
				{:else if !ereaders}
					<p class="text-sm text-subtle">Looking up your eReaders…</p>
				{:else if !ereaders.mail_configured}
					<p class="text-sm text-subtle">Email sending isn't set up on this server yet. An admin can configure SMTP in settings.</p>
				{:else if !ereaders.emails.length && !ereaders.allow_additional_emails}
					<p class="text-sm text-subtle">Add your eReader email in your profile first.</p>
				{:else}
					<form class="flex min-w-0 flex-col gap-3" onsubmit={send}>
						<p class="text-sm">Send all {books.length} books of {name}, one email per book.</p>
						<label class="flex flex-col gap-1 text-xs text-subtle">
							Format
							<select class="input" bind:value={format}>
								<option value="">Best format for each book</option>
								{#each formats as f (f)}<option value={f}>{f} where the book has it</option>{/each}
							</select>
						</label>
						<EreaderRecipients {ereaders} bind:chosen bind:extra />
						<button class="btn-primary" disabled={task.busy}>
							<Icon name="external" size={15} />{task.busy ? 'Queuing…' : `Send ${books.length}`}
						</button>
					</form>
				{/if}
			</div>
		{/if}
	</div>
	<div class="px-2"><InlineNote {task} /></div>
{/if}
