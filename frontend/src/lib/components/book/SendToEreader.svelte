<script lang="ts">
	// Send this book to the user's eReader email(s): format, recipients, send.
	import { actions, type BookDetail, type EreaderOptions } from '$api';
	import Icon from '$lib/components/Icon.svelte';
	import { Task } from '$lib/task.svelte';
	import EreaderRecipients from './EreaderRecipients.svelte';
	import InlineNote from './InlineNote.svelte';

	let { book, autoload = false }: { book: BookDetail; autoload?: boolean } = $props();

	let ereaders = $state<EreaderOptions | null>(null);
	let ereadersError = $state('');
	let ereadersLoading = $state(false);
	let sendChoice = $state(0);
	let chosenEmails = $state<string[]>([]);
	let extraEmails = $state('');
	const sendTask = new Task();

	/** Fetches the addresses and formats; the panel calls it when it opens. */
	export async function load() {
		if (ereaders || ereadersLoading) return;
		ereadersLoading = true;
		ereadersError = '';
		try {
			ereaders = await actions.ereaders(book.id);
			chosenEmails = [...ereaders.emails];
		} catch (e) {
			ereadersError = e instanceof Error ? e.message : String(e);
		} finally {
			ereadersLoading = false;
		}
	}

	async function send(e: SubmitEvent) {
		e.preventDefault();
		const opt = ereaders?.formats?.[sendChoice];
		if (!opt || !ereaders) return;
		const extra = extraEmails.split(/[,\s]+/).map((x) => x.trim()).filter(Boolean);
		const recipients = [...chosenEmails, ...extra];
		const usingDefault = extra.length === 0 && chosenEmails.length === ereaders.emails.length;
		if (!recipients.length) {
			sendTask.error = 'Choose at least one address';
			return;
		}
		const r = await sendTask.run(() =>
			actions.send(book.id, { format: opt.format, convert: opt.convert, email: usingDefault ? undefined : recipients.join(',') })
		);
		if (r) {
			sendTask.done = `${r.format.toUpperCase()} queued for ${r.recipients.join(', ')}` + (r.tasks.length ? ` · ${r.tasks[r.tasks.length - 1].status}` : '');
			extraEmails = '';
		}
	}

	$effect(() => {
		if (autoload) load();
	});
</script>

		{#if ereadersLoading}
			<p class="text-sm text-subtle">Looking up your eReaders…</p>
		{:else if ereadersError}
			<p class="text-sm text-danger" role="alert">{ereadersError}</p>
			<button type="button" class="btn-ghost mt-1 px-3 text-xs" onclick={load}>Try again</button>
		{:else if ereaders}
			{#if !ereaders.mail_configured}
				<p class="text-sm text-subtle">Email sending isn't set up on this server yet. An admin can configure SMTP in settings.</p>
			{:else if !ereaders.formats?.length}
				<p class="text-sm text-subtle">None of this book's formats can be sent to an eReader.</p>
			{:else if !ereaders.emails.length && !ereaders.allow_additional_emails}
				<p class="text-sm text-subtle">Add your eReader email in your profile first.</p>
			{:else}
				<form class="flex min-w-0 flex-col gap-3" onsubmit={send}>
					<label class="flex flex-col gap-1 text-xs text-subtle">
						Format
						<select class="input" bind:value={sendChoice}>
							{#each ereaders.formats as f, i (f.format + f.convert)}<option value={i}>{f.text}</option>{/each}
						</select>
					</label>
					<EreaderRecipients {ereaders} bind:chosen={chosenEmails} bind:extra={extraEmails} />
					<button class="btn-primary" disabled={sendTask.busy}>
						<Icon name="external" size={15} />{sendTask.busy ? 'Queuing…' : 'Send'}
					</button>
				</form>
			{/if}
		{/if}
		<InlineNote task={sendTask} />
