<script lang="ts">
	import { base } from '$app/paths';
	import { auth } from '$api';
	import Icon from '$lib/components/Icon.svelte';

	// A beginner's guide to Kobo sync: how shelves mirror, setup, pitfalls, where to get help.
	// Opened from the "Syncs to Kobo" pill on shelf pages and from Settings > Kobo.
	let { open = $bindable(false) }: { open?: boolean } = $props();

	let dialog = $state<HTMLDialogElement>();
	// Which sync mode this reader uses, so the guide can say which rules apply to them.
	let shelvesOnly = $state<boolean | null>(null);

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) dialog.showModal();
		else if (!open && dialog.open) dialog.close();
	});

	$effect(() => {
		if (!open || shelvesOnly !== null) return;
		auth.profile().then(
			(p) => (shelvesOnly = p.profile.kobo_only_shelves_sync),
			() => {}
		);
	});

	const DOCS = 'https://calibre-web-automated.org/docs/devices/kobo/';
	const TROUBLESHOOTING = 'https://calibre-web-automated.org/docs/running/troubleshooting/';
</script>

<dialog
	bind:this={dialog}
	onclose={() => (open = false)}
	onclick={(e) => e.target === dialog && (open = false)}
	aria-labelledby="kobo-guide-title"
	class="m-auto max-h-[calc(100dvh-2rem)] w-[min(40rem,calc(100vw-2rem))] overflow-y-auto rounded-card border border-line bg-surface p-0 text-fg shadow-card backdrop:bg-black/60"
>
	<div class="p-6 text-sm leading-relaxed sm:p-7">
		<header class="mb-5 flex items-start justify-between gap-4">
			<div>
				<p class="ns-eyebrow">Kobo sync</p>
				<h2 id="kobo-guide-title" class="mt-1 font-serif text-2xl tracking-tight">How it works and how to set it up</h2>
			</div>
			<button class="btn-ghost -mt-1 -mr-2 p-2" aria-label="Close" onclick={() => (open = false)}><Icon name="x" size={18} /></button>
		</header>

		<p class="text-muted">
			Your Kobo can talk to CWA instead of the Kobo store. It downloads your books from CWA, shows your shelves as collections, and sends
			reading progress and highlights back, so the web reader opens where you stopped.
		</p>

		<section class="mt-6">
			<h3 class="mb-2 flex items-center gap-2 font-serif text-lg"><Icon name="shelf" size={18} class="text-accent" />One shelf, the same everywhere</h3>
			<ul class="list-disc space-y-1.5 pl-5 text-muted">
				<li>A shelf marked <strong class="text-fg">Sync to Kobo</strong> appears on your Kobo as a collection with the same name.</li>
				<li>
					It is one list. Add or remove a book in the web app, on your Kobo, or on a second Kobo, and after the next sync every device shows
					the same shelf.
				</li>
				<li>
					So removing a book on the Kobo (<strong class="text-fg">Remove from My Books</strong> too) takes it off the shelf in CWA. The book stays
					in your library; add it to the shelf again to send it back.
				</li>
			</ul>
			<div class="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
				<div class="rounded-lg border p-3 {shelvesOnly === true ? 'border-accent bg-accent-soft' : 'border-line'}">
					<p class="font-medium text-fg">Only selected shelves{#if shelvesOnly === true}<span class="ml-1 text-xs text-accent">(yours)</span>{/if}</p>
					<p class="mt-1 text-muted">Only books on synced shelves go to the Kobo. A book on no synced shelf leaves the Kobo at the next sync.</p>
				</div>
				<div class="rounded-lg border p-3 {shelvesOnly === false ? 'border-accent bg-accent-soft' : 'border-line'}">
					<p class="font-medium text-fg">Whole library{#if shelvesOnly === false}<span class="ml-1 text-xs text-accent">(yours)</span>{/if}</p>
					<p class="mt-1 text-muted">Every book you can see goes to the Kobo; shelves only sort them into collections. Removing a book on the Kobo hides it for you in CWA.</p>
				</div>
			</div>
		</section>

		<section class="mt-7">
			<h3 class="mb-2 flex items-center gap-2 font-serif text-lg"><Icon name="list_checks" size={18} class="text-accent" />Set it up (about 5 minutes)</h3>
			<ol class="list-decimal space-y-2 pl-5 text-muted">
				<li>Open CWA at the address your Kobo will use, such as <code>http://192.168.1.10:8083</code> or your own domain. Not <code>localhost</code>: the setup URL is built from it.</li>
				<li>
					Go to <a class="text-accent underline underline-offset-4" href="{base}/settings#kobo" onclick={() => (open = false)}>Settings → Kobo</a>, press
					<strong class="text-fg">Create Kobo setup URL</strong> and copy the line.
				</li>
				<li>
					Plug the Kobo into a computer by USB. Open <code>.kobo/Kobo/Kobo eReader.conf</code> in a plain text editor. The <code>.kobo</code> folder is hidden: on
					a Mac press <kbd>Cmd</kbd>+<kbd>Shift</kbd>+<kbd>.</kbd> in Finder; on Windows turn on <em>Hidden items</em> in Explorer's View menu.
				</li>
				<li>Find <code>[OneStoreServices]</code> and replace the <code>api_endpoint=</code> line with yours. Paste the old line into a note first, so you can switch back.</li>
				<li>Save, eject the Kobo safely, connect it to Wi-Fi and tap <strong class="text-fg">Sync</strong>.</li>
				<li>Mark the shelves you want with <strong class="text-fg">Sync to Kobo</strong>. To send only those, turn on <strong class="text-fg">Sync only books in selected shelves</strong> in Settings → Kobo.</li>
			</ol>
		</section>

		<section class="mt-7">
			<h3 class="mb-2 flex items-center gap-2 font-serif text-lg"><Icon name="alert" size={18} class="text-accent" />Watch out for</h3>
			<ul class="list-disc space-y-1.5 pl-5 text-muted">
				<li><strong class="text-fg">The setup URL is a password.</strong> Anyone who has it syncs as you. If it leaks, press <em>Delete token</em> and make a new one.</li>
				<li>
					<strong class="text-fg">Books don't download or covers are blank?</strong> Without a reverse proxy, an admin sets <em>Port for download links</em> in
					Settings → Kobo to the port in your CWA address. Behind a reverse proxy, allow large responses, or syncs stop partway.
				</li>
				<li><strong class="text-fg">Covers missing right after setup:</strong> restart the Kobo once. It learns where covers live when it starts up.</li>
				<li><strong class="text-fg">Big libraries arrive in batches.</strong> Sync again until nothing new comes in.</li>
				<li><strong class="text-fg">Switching to "only selected shelves"</strong> removes every other book from the Kobo at the next sync. Your reading progress stays in CWA.</li>
				<li><strong class="text-fg">Firmware updates and factory resets</strong> can reset the file. If syncing stops after an update, check the <code>api_endpoint</code> line again.</li>
				<li><strong class="text-fg">Don't also copy the same books over USB.</strong> The Kobo treats them as different books and you get duplicates.</li>
				<li><strong class="text-fg">Stay on stable firmware.</strong> Beta releases can change how sync behaves.</li>
			</ul>
		</section>

		<section class="mt-7">
			<h3 class="mb-2 flex items-center gap-2 font-serif text-lg"><Icon name="compass" size={18} class="text-accent" />More help</h3>
			<ul class="space-y-1.5">
				<li><a class="inline-flex items-center gap-1 text-accent underline underline-offset-4" href={DOCS} target="_blank" rel="noopener">Kobo guide in the docs <Icon name="external" size={12} /></a></li>
				<li><a class="inline-flex items-center gap-1 text-accent underline underline-offset-4" href={TROUBLESHOOTING} target="_blank" rel="noopener">Troubleshooting <Icon name="external" size={12} /></a></li>
				<li>
					<a class="inline-flex items-center gap-1 text-accent underline underline-offset-4" href="https://github.com/crocodilestick/Calibre-Web-Automated/discussions" target="_blank" rel="noopener"
						>Ask the community on GitHub <Icon name="external" size={12} /></a
					>
				</li>
				<li>
					<a class="inline-flex items-center gap-1 text-accent underline underline-offset-4" href="https://pgaskin.net/KoboStuff/kobofirmware.html" target="_blank" rel="noopener"
						>Kobo firmware archive, to check or reinstall a version <Icon name="external" size={12} /></a
					>
				</li>
			</ul>
		</section>

		<div class="mt-7 flex justify-end">
			<button class="btn-primary" onclick={() => (open = false)}>Got it</button>
		</div>
	</div>
</dialog>
