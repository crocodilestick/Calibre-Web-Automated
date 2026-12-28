<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { onMount } from 'svelte';
	import { base } from '$app/paths';
	import { notifications, type MyNotifications } from '$api';
	import { copyText } from '$lib/clipboard';
	import QrCode from '$lib/components/QrCode.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import TestButton from '$lib/components/admin/TestButton.svelte';
	import EventSwitches from '$lib/components/notifications/EventSwitches.svelte';
	import { Task } from '$lib/task.svelte';

	// Where your messages go and what they are about. Hidden from people who aren't admins
	// while the server has neither set up. Besides the profile, it sits under the bot in Settings
	// and, folded up until something is linked, where people request books.
	let { admin = false, place = 'profile' }: { admin?: boolean; place?: 'profile' | 'setup' | 'requests' } = $props();

	let mine = $state<MyNotifications | null>(null);
	let topic = $state('');
	let link = $state<{ url: string; minutes: number } | null>(null);
	const task = new Task();
	/** What Telegram sends for us when Start is pressed. */
	const startMessage = $derived(link ? `/start ${link.url.split('start=')[1]}` : '');
	let copied = $state(false);
	/** Nothing was linked when the page opened. Stays true, so linking doesn't make the offer vanish. */
	let offer = $state(false);
	/** Something is set up, so the ways to set it up fold away behind Change. */
	const reached = $derived(!!mine && (mine.telegram_linked || !!mine.ntfy_topic));
	let changing = $state(false);

	function took(next: MyNotifications | undefined) {
		if (!next) return;
		mine = next;
		topic = next.ntfy_topic;
	}
	onMount(() => {
		notifications.mine.get().then((now) => {
			took(now);
			offer = !now.telegram_linked && !now.ntfy_topic;
			changing = offer;
		}).catch(() => (mine = null));
	});

	async function startLink() {
		copied = false;
		link = (await task.run(() => notifications.mine.linkTelegram())) ?? null;
	}
	async function copyStart() {
		try {
			await copyText(startMessage);
			copied = true;
		} catch {
			task.error = 'Could not copy. Select the message and copy it by hand.';
		}
	}
	async function checkLink() {
		const next = await task.run(() => notifications.mine.checkTelegram());
		took(next);
		if (next?.telegram_linked) {
			link = null;
			task.done = 'Telegram linked.';
		} else if (next) {
			task.error = 'Nothing from you yet. Open the bot, press Start, then try again.';
		}
	}
	async function unlink() {
		took(await task.run(() => notifications.mine.unlinkTelegram(), 'Telegram unlinked.'));
	}
	async function saveTopic(e: SubmitEvent) {
		e.preventDefault();
		took(await task.run(() => notifications.mine.save(topic.trim()), 'Topic saved.'));
	}
	/** On a public ntfy server anyone who knows the topic reads along, so make one nobody guesses. */
	function suggest() {
		const bytes = crypto.getRandomValues(new Uint8Array(12));
		topic = 'cwa-' + Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
	}
</script>

{#snippet channels(mine: MyNotifications)}
	{#if task.error}<Notice kind="error">{task.error}</Notice>{/if}
	{#if task.done}<Notice kind="success">{task.done}</Notice>{/if}

	{#if mine.telegram_bot}
		<h3 class="text-sm font-semibold">Telegram</h3>
		<div class="mt-2 mb-5 flex flex-wrap items-center gap-2">
			{#if mine.telegram_linked}
				<span class="chip">{mine.telegram_name ? `Linked to ${mine.telegram_name}` : 'Linked'}</span>
				<button class="btn-ghost text-danger" disabled={task.busy} onclick={unlink}>Unlink</button>
			{:else if link}
				<a class="btn-primary" href={link.url} target="_blank" rel="noreferrer">Open @{mine.telegram_bot}</a>
				<button class="btn-outline" disabled={task.busy} onclick={checkLink}>{task.busy ? 'Checking…' : 'I pressed Start'}</button>
				<p class="w-full text-xs text-subtle">Press Start in Telegram, then come back here. The link works for {link.minutes} minutes.</p>
				<div class="flex w-full flex-wrap items-center gap-4 border-t border-line pt-4 text-sm">
					<QrCode value={link.url} label="QR code that opens the bot" size={144} />
					<div class="min-w-0 flex-1 basis-56">
						<p>Nothing opens? Telegram isn't installed on this device. Scan the code with your phone, or send this message to
							@{mine.telegram_bot} from any Telegram app:</p>
						<p class="mt-2 font-mono text-xs break-all text-muted select-all">{startMessage}</p>
						<button class="btn-outline mt-2" onclick={copyStart}>
							{copied ? 'Copied' : 'Copy message'}
						</button>
					</div>
				</div>
			{:else}
				<button class="btn-outline" disabled={task.busy} onclick={startLink}>Link Telegram</button>
			{/if}
		</div>
	{/if}

	{#if mine.ntfy_server}
		<form class="mb-5" onsubmit={saveTopic}>
			<div class="flex flex-col gap-2 sm:flex-row sm:items-end">
				<label class="min-w-0 flex-1 text-sm">ntfy topic<WikiHelp label="ntfy topic" />
					<input class="input mt-1" bind:value={topic} maxlength="64" pattern="[A-Za-z0-9_\-]*" autocomplete="off" spellcheck="false" />
				</label>
				<div class="flex gap-2">
					<button type="button" class="btn-outline" onclick={suggest}>Suggest one</button>
					<button class="btn-primary" disabled={task.busy || topic.trim() === mine.ntfy_topic}>Save topic</button>
				</div>
			</div>
			<p class="mt-2 text-xs text-subtle">
				Subscribe to the same topic on {mine.ntfy_server.replace(/^https?:\/\//, '')} in the ntfy app. Anyone who knows a topic can usually read it, so choose one that is hard to guess.
			</p>
		</form>
	{/if}

{/snippet}

{#snippet everything(mine: MyNotifications)}
	{#if reached}
		<div class="mb-4 flex flex-wrap items-center gap-x-6 gap-y-3 border-b border-line pb-4 text-sm">
			{#if mine.telegram_bot && !changing}
				<span class="flex items-center gap-2"><strong class="font-semibold">Telegram</strong>
					{#if mine.telegram_linked}<span class="chip">{mine.telegram_name ? `Linked to ${mine.telegram_name}` : 'Linked'}</span>
					{:else}<span class="text-muted">Not set up</span>{/if}</span>
			{/if}
			{#if mine.ntfy_server && !changing}
				<span class="flex min-w-0 items-center gap-2"><strong class="font-semibold">ntfy</strong>
					{#if mine.ntfy_topic}<span class="chip min-w-0 [overflow-wrap:anywhere]">{mine.ntfy_topic}</span>
					{:else}<span class="text-muted">Not set up</span>{/if}</span>
			{/if}
			<div class="flex flex-wrap items-start gap-2 sm:ml-auto">
				<button class="btn-ghost" aria-expanded={changing} onclick={() => (changing = !changing)}>{changing ? 'Done' : 'Change'}</button>
				<TestButton label="Send me a test" run={notifications.mine.test} />
			</div>
		</div>
	{/if}
	{#if changing || !reached}{@render channels(mine)}{/if}
	{#if reached}
		{#if changing}<hr class="mb-4 border-line" />{/if}
		<EventSwitches chosen={mine} save={notifications.mine.choose}
			digestHint="One message that lists what was added since the last one. When nothing was added, nothing is sent." />
	{/if}
{/snippet}

{#if mine && (mine.telegram_bot || mine.ntfy_server)}
	{#if place === 'requests'}
		{#if offer}
			<details class="mb-6 max-w-3xl rounded-card border border-line bg-surface px-4 py-3">
				<summary class="cursor-pointer text-sm text-accent hover:underline">Get a message when your book is ready</summary>
				<div class="mt-4">{@render channels(mine)}</div>
			</details>
		{/if}
	{:else}
		<Section title={place === 'setup' ? 'Your own messages' : 'Notifications'} id={place === 'setup' ? 'your-messages' : 'notifications'}
			description="What CWA messages you about, and where">
			{@render everything(mine)}
		</Section>
	{/if}
{:else if mine && admin && place === 'profile'}
	<Section title="Notifications" id="notifications" description="Messages from CWA through Telegram or ntfy">
		<a class="btn-outline" href="{base}/admin/integrations/notifications">Set up notifications</a>
	</Section>
{/if}
