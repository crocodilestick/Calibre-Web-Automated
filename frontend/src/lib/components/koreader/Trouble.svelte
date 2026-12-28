<script lang="ts">
	import Section from '$lib/components/admin/Section.svelte';
</script>

<Section id="trouble" title="If it doesn't work" folded>
	<dl class="flex flex-col gap-3 text-sm">
		<div>
			<dt>The app can't sign in</dt>
			<dd class="text-muted">
				Use your sync password, not your CWA password, and check that the server address ends in
				<code>/kosync</code>.
			</dd>
		</div>
		<div>
			<dt>The app can't reach the server</dt>
			<dd class="text-muted">
				The address above is the one you're using now. If your device can't open it in a browser, use an address
				that it can, with <code>/kosync</code> on the end.
			</dd>
		</div>
		<div>
			<dt>Signed in, but a book doesn't sync</dt>
			<dd class="text-muted">Delete the book from the device and download it from CWA again.</dd>
		</div>
	</dl>
</Section>
