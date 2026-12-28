<script lang="ts">
	import { untrack } from 'svelte';
	import { base } from '$app/paths';
	import { koreader, type SendToDevice } from '$api';
	import { savedAgo } from '$lib/reader/position';
	import AddDevice from '$lib/components/koreader/AddDevice.svelte';
	import CopyRow from '$lib/components/koreader/CopyRow.svelte';
	import Trouble from '$lib/components/koreader/Trouble.svelte';
	import Notice from '$lib/components/admin/Notice.svelte';
	import Section from '$lib/components/admin/Section.svelte';

	let { data } = $props();
	const setup = $derived(data.setup);
	const passwords = $derived(data.devices?.passwords ?? []);
	const highlightSync = $derived(data.highlights);
	const uploads = $derived(
		(data.statistics?.uploads ?? []).map((u) => ({
			name: passwords.find((p) => p.id === u.password_id)?.name ?? 'KOReader with your CWA password',
			at: u.at
		}))
	);

	// Send to device: a shelf KOReader downloads from by itself.
	let send = $state<SendToDevice | null>(untrack(() => data.send ?? null));
	let busy = $state(false);
	let error = $state<string | null>(null);
	async function makeSendShelf() {
		busy = true;
		error = null;
		try {
			send = await koreader.createSendShelf();
		} catch (e) {
			error = e instanceof Error ? e.message : 'Something went wrong. Try again.';
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>KOReader without the plugin · CWA</title></svelte:head>

<p class="mb-6 text-sm text-muted">
	KOReader can sync with CWA on its own. It takes more typing than
	<a class="text-accent hover:underline" href="{base}/settings/koreader">the plugin</a>, and nothing to install.
</p>

<Section id="devices" title="1. Create a sync password"
	description="Your e-reader signs in with it instead of your CWA password">
	<div class="flex flex-col gap-4"><AddDevice enabled={setup.enabled} more={passwords.length > 0} /></div>
</Section>

<Section id="app" title="2. Enter it in KOReader">
	<div class="flex flex-col gap-4">
		<CopyRow label="Server address" value={setup.sync_url} />
		<CopyRow label="Username" value={setup.username} />
		<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm">
			<li>Open a book, tap the top of the screen, then choose <strong>Tools → Progress sync</strong>.</li>
			<li>Tap <strong>Custom sync server</strong> and enter the server address.</li>
			<li>
				Tap <strong>Register / Login</strong>, enter your username and sync password, then tap
				<strong>Login</strong> (not Register).
			</li>
			<li>
				Under <strong>Document matching method</strong>, choose <strong>Binary</strong>. <strong>Filename</strong> works
				too, as long as you keep the names files had when they reached the device.
			</li>
			<li>Turn on <strong>Automatically keep documents in sync</strong>.</li>
			<li>If the menu has <strong>Send document metadata</strong> (KOReader 2026.07 and later), turn it on.</li>
		</ol>
		<p class="text-xs text-subtle">
			Books downloaded from CWA always sync. A copy from somewhere else syncs too when KOReader sends the book's title
			and author and they match one book in your library.
		</p>
	</div>
</Section>

<h2 class="mt-10 mb-4 font-serif text-2xl">Extras</h2>
{#if send}
	<Section id="send" title="Send books to KOReader by themselves" folded>
		<div class="flex flex-col gap-4">
			<p class="text-sm text-muted">
				Put a book on your <strong>Send to device</strong> shelf in CWA and KOReader downloads it the next time it
				syncs its catalogs. No plugin needed; KOReader 2025.08 or newer.
			</p>
			{#if send.shelf}
				<p class="text-sm">
					<a class="text-accent hover:underline" href="{base}/shelves/{send.shelf.id}"><strong>{send.shelf.name}</strong></a>
					<span class="text-muted">· {send.shelf.books === 1 ? '1 book' : `${send.shelf.books} books`}. Add books with
						<strong>Add to shelf</strong> anywhere in CWA.</span>
				</p>
				<CopyRow label="Catalog address" value={send.catalog_url} />
				<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm">
					<li>
						In KOReader's file browser, tap the top of the screen, open the search menu (the magnifying glass)
						and choose <strong>OPDS catalog</strong>.
					</li>
					<li>
						Tap the menu in the top left corner, then <strong>Add catalog</strong>. Enter the catalog
						address, your username and this device's <strong>sync password</strong> (step 1), and tick <strong>Sync catalog</strong>.
					</li>
					<li>
						Open the same menu and tap <strong>Set sync folder</strong> (<strong>Set default sync folder</strong> in KOReader
						versions after 2026.07).
					</li>
					<li>Open the menu again and tap <strong>Sync all catalogs</strong> to fetch books now.</li>
					<li>
						KOReader versions after 2026.07 can do this by themselves: <strong>Tools → Profiles</strong>, make a
						profile, add the action <strong>Sync all OPDS catalogs</strong> (under File browser) and set it to auto-execute
						<strong>on wake-up</strong>.
					</li>
				</ol>
				<p class="text-subtle text-xs">
					Taking a book off the shelf doesn't delete it from the device. Your CWA password works here too, but a sync
					password keeps each device separate.
				</p>
			{:else}
				{#if error}<Notice kind="error">{error}</Notice>{/if}
				<button class="btn-primary self-start" disabled={busy} onclick={makeSendShelf}>
					Make my Send to device shelf
				</button>
			{/if}
		</div>
	</Section>
{/if}

{#if highlightSync}
	<Section id="highlights" title="Bring your highlights to CWA" folded>
		<div class="flex flex-col gap-4">
			<p class="text-sm text-muted">
				KOReader's own exporter sends your highlights and notes here, and they show on each book's page in CWA.
				KOReader calls the target <strong>Nextcloud Notes</strong>, but CWA answers it; you don't need Nextcloud.
			</p>
			<CopyRow label="Nextcloud URL" value={highlightSync.server_url} />
			<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm">
				<li>
					Open a book, tap the top of the screen, then choose
					<strong>Tools → Export highlights → Choose formats and services → Nextcloud Notes</strong>.
				</li>
				<li>
					Tap <strong>Setup Nextcloud Notes plugin</strong>. Enter the URL above, your username and a
					<strong>sync password</strong> (step 1) as the app password. Leave the category as it is.
				</li>
				<li>Tick <strong>Export to Nextcloud Notes</strong>.</li>
				<li>
					Go back and tap <strong>Export all notes in current book</strong>, or
					<strong>Export all notes in all books in history</strong>.
				</li>
				<li>
					To send them by themselves: <strong>Tools → Profiles</strong>, make a profile, add the action
					<strong>Export all notes in current book</strong> and set it to auto-execute <strong>on book closing</strong>.
				</li>
			</ol>
			<p class="text-subtle text-xs">
				KOReader versions after 2026.07 call the menu <strong>Export highlights and notes</strong> and its entries
				<strong>Export from current book</strong> and <strong>Export from all books in history</strong>.
			</p>
			{#if highlightSync.books.length}
				<div>
					<p class="mb-1 text-sm">Received</p>
					<ul class="flex flex-col gap-1 text-sm" aria-label="Books with highlights">
						{#each highlightSync.books as b (b.title)}
							<li>
								{#if b.book_id}
									<a class="text-accent hover:underline" href="{base}/book/{b.book_id}">{b.book_title}</a>
								{:else}
									<span>{b.title}</span> <span class="text-subtle">· no matching book in your library</span>
								{/if}
								<span class="text-muted">· {b.highlights === 1 ? '1 highlight' : `${b.highlights} highlights`}</span>
							</li>
						{/each}
					</ul>
				</div>
			{/if}
			<p class="text-subtle text-xs">
				Highlights go one way, from KOReader to CWA. Each export replaces that book's highlights with the ones on the device.
			</p>
		</div>
	</Section>
{/if}

{#if data.statistics}
	<Section id="statistics" title="Bring your reading history" folded>
		<div class="flex flex-col gap-4">
			<p class="text-sm text-muted">
				KOReader keeps the time you spend on every page, years back if it has been on. Its own cloud sync can hand
				that history to CWA, where it fills <a class="text-accent hover:underline" href="{base}/reading">My reading</a>.
				No plugin needed.
			</p>
			<CopyRow label="WebDAV address" value={data.statistics.server_url} />
			<ol class="flex list-decimal flex-col gap-2 pl-5 text-sm">
				<li>
					Open a book, tap the top of the screen, then choose
					<strong>Tools → Reading statistics → Settings → Cloud sync</strong> and tap <strong>Edit</strong>.
				</li>
				<li>
					Tap <strong>+</strong> and choose <strong>WebDAV</strong>. Enter any name, the address above, your username
					and this device's <strong>sync password</strong> (step 1). Leave the start folder empty and save.
				</li>
				<li>Tap the new entry, long-press the <strong>KOReader</strong> folder and tap <strong>Choose</strong>.</li>
				<li>Go back to <strong>Reading statistics</strong> and tap <strong>Sync now</strong>.</li>
				<li>
					To send it by itself: <strong>Tools → Profiles</strong>, make a profile, add the action
					<strong>Reading statistics: synchronize</strong> and set it to auto-execute <strong>on book closing</strong>.
				</li>
			</ol>
			{#if uploads.length}
				<div>
					<p class="mb-1 text-sm">Received</p>
					<ul class="flex flex-col gap-1 text-sm" aria-label="Devices with reading history">
						{#each uploads as u, i (i)}
							<li class="[overflow-wrap:anywhere]">{u.name} <span class="text-muted">· last sent {savedAgo(u.at)}</span></li>
						{/each}
					</ul>
				</div>
			{/if}
			<p class="text-subtle text-xs">
				Give every device its own sync password: CWA then keeps one history per device and adds them up. Only books
				in your library get a name in My reading; time in other books still counts.
			</p>
		</div>
	</Section>
{/if}

<Trouble />
