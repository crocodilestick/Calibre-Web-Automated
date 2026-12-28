<script lang="ts">
	import WikiHelp from '$lib/components/wiki/WikiHelp.svelte';
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { notifications, type NotificationSettings } from '$api';
	import NotificationsSection from '$lib/components/settings/NotificationsSection.svelte';
	import EventSwitches from '$lib/components/notifications/EventSwitches.svelte';
	import MessageTexts from '$lib/components/notifications/MessageTexts.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';
	import TestButton from '$lib/components/admin/TestButton.svelte';
	import { Task } from '$lib/task.svelte';

	let { data } = $props();
	let settings = $state<NotificationSettings>(untrack(() => data.settings));

	const telegram = new Task();
	let botToken = $state('');
	async function saveBot(token: string, message: string) {
		const next = await telegram.run(() => notifications.settings.save({ telegram_token: token }), message);
		if (next) {
			settings = next;
			botToken = '';
		}
	}

	const ntfy = new Task();
	let server = $state(untrack(() => data.settings.ntfy_server ?? ''));
	let accessToken = $state('');
	async function saveNtfy(changes: { ntfy_server?: string; ntfy_token?: string }, message: string) {
		const next = await ntfy.run(() => notifications.settings.save(changes), message);
		if (next) {
			settings = next;
			server = next.ntfy_server ?? '';
			accessToken = '';
		}
	}

	const links = new Task();
	let site = $state(untrack(() => data.settings.address));
	/** Where this admin is right now: most likely where everyone is. */
	const here = typeof location === 'undefined' ? '' : location.origin + base;
	async function saveAddress(e: SubmitEvent) {
		e.preventDefault();
		const next = await links.run(() => notifications.settings.save({ address: site.trim() }), 'Saved.');
		if (next) {
			settings = next;
			site = next.address;
		}
	}

	const alerts = new Task();
	let choosing = $state('');
	async function chooseAlert(id: string, changes: Parameters<typeof notifications.settings.chooseAlert>[1]) {
		settings = await notifications.settings.chooseAlert(id, changes);
		return settings.alerts.find((a) => a.id === id)!;
	}
	let address = $state('');
	async function addAlert(e: SubmitEvent) {
		e.preventDefault();
		const next = await alerts.run(() => notifications.settings.addAlert(address.trim()), 'Address added.');
		if (next) {
			settings = next;
			address = '';
		}
	}
	async function removeAlert(id: string) {
		const next = await alerts.run(() => notifications.settings.removeAlert(id), 'Address removed.');
		if (next) settings = next;
	}
</script>

<svelte:head><title>Notifications</title></svelte:head>

<p class="mb-4 text-sm text-muted">
	People choose what CWA messages them about: the books they request, or a list of what is new. Admins can also hear
	about requests, failed imports, books in Review and new versions. Once Telegram or ntfy is set up, you turn on your own messages here.
	Everyone else does it where they request books, or in <a class="text-accent underline" href="{base}/settings#notifications">their profile</a>.
</p>

<Section title="Telegram" id="telegram" description="One bot for this server. Everyone links their own chat to it.">
	{#if telegram.error}<Notice kind="error">{telegram.error}</Notice>{/if}
	{#if telegram.done}<Notice kind="success">{telegram.done}</Notice>{/if}
	{#if settings.telegram_bot}
		<div class="flex flex-wrap items-center gap-2">
			<span class="chip">@{settings.telegram_bot}</span>
			<button class="btn-ghost text-danger" disabled={telegram.busy} onclick={() => saveBot('', 'Bot removed.')}>Remove bot</button>
		</div>
	{:else}
		<form class="flex flex-col gap-2 sm:flex-row sm:items-end"
			onsubmit={(e) => { e.preventDefault(); saveBot(botToken.trim(), 'Bot connected.'); }}>
			<label class="min-w-0 flex-1 text-sm">Bot token<WikiHelp label="Bot token" />
				<input class="input mt-1" type="password" bind:value={botToken} autocomplete="off" spellcheck="false" />
			</label>
			<button class="btn-primary" disabled={telegram.busy || !botToken.trim()}>{telegram.busy ? 'Connecting…' : 'Connect bot'}</button>
		</form>
		<p class="mt-2 text-xs text-subtle">
			In Telegram, send /newbot to <a class="underline" href="https://t.me/BotFather" target="_blank" rel="noreferrer">@BotFather</a>
			and paste the token it gives you. Use a bot that no other program reads.
		</p>
	{/if}
</Section>

{#key `${settings.telegram_bot} ${settings.ntfy_server}`}
	<NotificationsSection admin place="setup" />
{/key}

<Section title="ntfy" id="ntfy" description="The ntfy server that messages go through. Everyone picks their own topic.">
	{#if ntfy.error}<Notice kind="error">{ntfy.error}</Notice>{/if}
	{#if ntfy.done}<Notice kind="success">{ntfy.done}</Notice>{/if}
	<form onsubmit={(e) => {
		e.preventDefault();
		saveNtfy({ ntfy_server: server.trim(), ...(accessToken.trim() ? { ntfy_token: accessToken.trim() } : {}) }, 'Saved.');
	}}>
		<div class="grid grid-cols-1 gap-4 sm:grid-cols-2">
			<label class="text-sm">ntfy server<WikiHelp label="ntfy server" />
				<input class="input mt-1" bind:value={server} placeholder="https://ntfy.sh" inputmode="url" autocomplete="off" spellcheck="false" />
				<span class="mt-1 block text-xs text-subtle">https://ntfy.sh or your own. Leave empty to turn ntfy off.</span>
			</label>
			<label class="text-sm">ntfy access token<WikiHelp label="ntfy access token" />
				<input class="input mt-1" type="password" bind:value={accessToken} autocomplete="off" spellcheck="false"
					placeholder={settings.ntfy_token_set ? 'Saved. Type to replace' : ''} />
				<span class="mt-1 block text-xs text-subtle">Only for servers that ask for one. Everyone's messages use it.</span>
			</label>
		</div>
		<div class="mt-4 flex flex-wrap justify-end gap-2">
			{#if settings.ntfy_token_set}
				<button type="button" class="btn-ghost text-danger" disabled={ntfy.busy}
					onclick={() => saveNtfy({ ntfy_token: '' }, 'Access token removed.')}>Remove token</button>
			{/if}
			<button class="btn-primary" disabled={ntfy.busy || (server.trim() === (settings.ntfy_server ?? '') && !accessToken.trim())}>
				{ntfy.busy ? 'Saving…' : 'Save'}
			</button>
		</div>
	</form>
</Section>

<Section title="Admin alerts elsewhere" id="alerts"
	description="Discord, Gotify, Pushover, Matrix or any other service Apprise supports. Each address gets only what you pick.">
	{#if alerts.error}<Notice kind="error">{alerts.error}</Notice>{/if}
	{#if alerts.done}<Notice kind="success">{alerts.done}</Notice>{/if}
	{#if settings.alerts.length}
		<ul class="mb-4 divide-y divide-line" aria-label="Alert addresses">
			{#each settings.alerts as alert (alert.id)}
				<li class="py-3">
					<div class="flex flex-wrap items-start justify-between gap-3">
					<div class="min-w-0">
						<p class="text-sm">{alert.service}</p>
						<p class="font-mono text-xs break-all text-subtle">{alert.address}</p>
					</div>
					<div class="flex flex-wrap items-start gap-2">
						<button class="btn-ghost text-sm" aria-expanded={choosing === alert.id}
							onclick={() => (choosing = choosing === alert.id ? '' : alert.id)}>{choosing === alert.id ? 'Done' : 'Choose what it gets'}</button>
						<TestButton label="Send a test" run={() => notifications.settings.testAlert(alert.id)} />
						<button class="btn-ghost text-sm text-danger" disabled={alerts.busy} onclick={() => removeAlert(alert.id)}
							aria-label="Remove {alert.service}">Remove</button>
					</div>
					</div>
					{#if choosing === alert.id}
						<div class="mt-3 rounded-card bg-surface-2 p-4">
							<EventSwitches chosen={alert} save={(changes) => chooseAlert(alert.id, changes)}
								digestHint="Lists books everyone may see. Books people keep to themselves and books held for review stay out." />
						</div>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
	<form class="flex flex-col gap-2 sm:flex-row sm:items-end" onsubmit={addAlert}>
		<label class="min-w-0 flex-1 text-sm">Apprise address<WikiHelp label="Apprise address" />
			<input class="input mt-1" bind:value={address} placeholder="discord://…" autocomplete="off" spellcheck="false" />
		</label>
		<button class="btn-primary" disabled={alerts.busy || !address.trim()}>Add address</button>
	</form>
	<p class="mt-2 text-xs text-subtle">
		<a class="underline" href="https://github.com/caronc/apprise/wiki" target="_blank" rel="noreferrer">Apprise's list</a>
		shows how each service's address is written.
	</p>
</Section>

<Section title="Message texts" id="texts"
	description="Write what CWA says. Leave a message alone and people get CWA’s own text, in their language.">
	<MessageTexts texts={settings.texts} address={settings.address} onsaved={(next) => (settings = next)} />
</Section>

<Section title="Links in messages" id="links" description="Lets a message open the book in CWA">
	{#if links.error}<Notice kind="error">{links.error}</Notice>{/if}
	{#if links.done}<Notice kind="success">{links.done}</Notice>{/if}
	<form class="flex flex-col gap-2 sm:flex-row sm:items-end" onsubmit={saveAddress}>
		<label class="min-w-0 flex-1 text-sm">Address people open CWA at<WikiHelp label="Address people open CWA at" />
			<input class="input mt-1" bind:value={site} placeholder="https://books.example.com" inputmode="url" autocomplete="off" spellcheck="false" />
		</label>
		<button class="btn-primary" disabled={links.busy || site.trim() === settings.address}>{links.busy ? 'Saving…' : 'Save'}</button>
	</form>
	<p class="mt-2 text-xs text-subtle">
		Leave it empty to send messages without links.
		{#if site.trim() !== here}<button type="button" class="text-accent underline" onclick={() => (site = here)}>Use {here}</button>{/if}
	</p>
</Section>
