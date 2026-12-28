<script lang="ts">
	import { untrack } from 'svelte';
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import { Task } from '$lib/task.svelte';
	import { notifications, type NotificationSettings, type NotificationText } from '$api';
	import { fillText } from './preview';

	// The admin's own words for each message, with a preview of what arrives.
	let { texts, address, onsaved }: { texts: NotificationText[]; address: string; onsaved: (s: NotificationSettings) => void } = $props();

	const NAMES: Record<string, string> = {
		approved: 'Request approved',
		declined: 'Request declined',
		failed: 'Request failed',
		arrived: 'Book is in the library',
		series: 'News about your series',
		new_books: 'New books digest',
		asked: 'Someone requests a book',
		request_failed: 'A requested book failed',
		import_failed: 'A file could not be imported',
		review: 'Books wait in Review',
		update: 'A new version of CWA is out'
	};
	const FIELDS: Record<string, string> = {
		title: 'Title',
		author: 'Author',
		person: 'Who asked',
		reason: 'Reason',
		note: 'Their note',
		count: 'How many',
		list: 'The list',
		version: 'New version',
		installed: 'Installed version',
		link: 'Link'
	};

	let picked = $state(untrack(() => texts[0].event));
	const text = $derived(texts.find((t) => t.event === picked) ?? texts[0]);
	let title = $state(untrack(() => texts[0].title));
	let body = $state(untrack(() => texts[0].body));
	const dirty = $derived(title.trim() !== text.title || body.trim() !== text.body);
	const task = new Task();
	let area = $state<HTMLTextAreaElement>();

	const sample = $derived<Record<string, string>>({
		title: 'Piranesi',
		author: 'Susanna Clarke',
		person: 'Emily',
		reason: 'We already have the audiobook.',
		note: 'For the book club',
		count: '12',
		list: picked === 'import_failed' ? 'scan.pdf\nbroken.epub' : picked === 'series' ? 'Rivers of London 11: In High Places, out July 6, 2027' : 'Piranesi, Susanna Clarke\nDissolution, C. J. Sansom',
		version: 'v5.1.0',
		installed: 'v5.0.0',
		link: address ? `${address}/book/412` : ''
	});

	function pick(event: string) {
		picked = event;
		task.done = task.error = '';
		({ title, body } = texts.find((t) => t.event === event)!);
	}
	/** Puts a field where the cursor is. */
	function add(field: string) {
		const at = area?.selectionStart ?? body.length;
		const end = area?.selectionEnd ?? at;
		body = `${body.slice(0, at)}{${field}}${body.slice(end)}`;
		const next = at + field.length + 2;
		requestAnimationFrame(() => {
			area?.focus();
			area?.setSelectionRange(next, next);
		});
	}
	async function put(call: () => Promise<NotificationSettings>, message: string) {
		const next = await task.run(call, message);
		if (!next) return;
		onsaved(next);
		({ title, body } = next.texts.find((t) => t.event === picked)!);
	}
</script>

{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
{#if task.done && !dirty}<Notice kind="success">{task.done}</Notice>{/if}
<div class="grid grid-cols-1 gap-6 md:grid-cols-[13rem_minmax(0,1fr)] lg:grid-cols-[13rem_minmax(0,1fr)_minmax(0,16rem)]">
	<div class="flex max-h-60 flex-col gap-0.5 overflow-y-auto md:max-h-none" role="group" aria-label="Messages">
		{#each texts as t (t.event)}
			<button type="button" aria-pressed={t.event === picked} onclick={() => pick(t.event)}
				class="shrink-0 rounded-md px-3 py-2 text-left text-sm {t.event === picked ? 'bg-surface-3 text-fg' : 'text-muted hover:text-fg'}">
				{NAMES[t.event] ?? t.event}
				<span class="block text-xs {t.own ? 'text-accent' : 'text-subtle'}">{t.own ? 'Your text' : 'CWA’s text'}</span>
			</button>
		{/each}
	</div>
	<form class="flex min-w-0 flex-col gap-4" onsubmit={(e) => {
		e.preventDefault();
		put(() => notifications.settings.saveText(picked, { title: title.trim(), body: body.trim() }), 'Text saved.');
	}}>
		<label class="text-sm">Message title<WikiHelp label="Message title" />
			<input class="input mt-1" bind:value={title} maxlength="200" required />
		</label>
		<label class="text-sm">Message text<WikiHelp label="Message text" />
			<textarea class="input mt-1 leading-relaxed" rows="5" bind:this={area} bind:value={body} maxlength="1500" required></textarea>
		</label>
		<div>
			<p class="mb-1.5 text-xs text-subtle">Click to add</p>
			<div class="flex flex-wrap gap-1.5">
				{#each text.fields as field (field)}
					<button type="button" class="chip hover:text-accent" onclick={() => add(field)}>{FIELDS[field] ?? field}</button>
				{/each}
			</div>
		</div>
		<div class="flex flex-wrap justify-end gap-2">
			{#if text.own}
				<button type="button" class="btn-ghost" disabled={task.busy}
					onclick={() => put(() => notifications.settings.resetText(picked), 'Back to CWA’s text.')}>Back to CWA’s text</button>
			{/if}
			<button class="btn-primary" disabled={task.busy || !dirty || !title.trim() || !body.trim()}>{task.busy ? 'Saving…' : 'Save'}</button>
		</div>
	</form>
	<div class="md:col-start-2 lg:col-start-3">
		<p class="mb-1 text-sm">Preview</p>
		<div class="rounded-2xl bg-surface-3 px-4 py-3 text-sm [overflow-wrap:anywhere]" data-testid="preview">
			<p class="font-semibold">{fillText(title, text.fields, sample)}</p>
			<p class="mt-1 whitespace-pre-line">{fillText(body, text.fields, sample)}</p>
		</div>
		<p class="mt-2 text-xs text-subtle">Your own text goes to everyone as you wrote it. It isn’t translated.</p>
	</div>
</div>
