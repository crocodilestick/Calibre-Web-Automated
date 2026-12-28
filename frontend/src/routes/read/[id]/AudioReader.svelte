<script lang="ts">
	// The audiobook player: the browser's own audio element behind large buttons, with speed,
	// a sleep timer and the phone's lock screen controls. The place is kept like a page is.
	import { onMount, untrack } from 'svelte';
	import { base } from '$app/paths';
	import type { ReaderBook } from '$api';
	import Cover from '$lib/components/Cover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { clock, SPEEDS } from '$lib/reader/audio';
	import { PlaceKeeper, placeNumber } from '$lib/reader/keeper.svelte';
	import { timeReading } from '$lib/reader/reading-time';

	let { book }: { book: ReaderBook } = $props();

	const SPEED_KEY = 'cwa.reader.speed';
	const keeper = untrack(() => new PlaceKeeper(book, 10_000));
	let audio = $state<HTMLAudioElement>();
	let time = $state(0);
	let duration = $state(0);
	let playing = $state(false);
	let waiting = $state(false);
	let failed = $state(false);
	let speed = $state(savedSpeed());
	/** Minutes until it stops, 0 for never. */
	let sleep = $state(0);
	let sleepTimer: ReturnType<typeof setTimeout> | undefined;
	const left = $derived(duration ? (duration - time) / speed : 0);

	function savedSpeed() {
		try {
			const v = Number(localStorage.getItem(SPEED_KEY));
			return SPEEDS.includes(v) ? v : 1;
		} catch {
			return 1;
		}
	}

	function onLoaded() {
		if (!audio) return;
		duration = Number.isFinite(audio.duration) ? audio.duration : 0;
		audio.playbackRate = speed;
		const { place, fraction } = keeper.start();
		const at = placeNumber(place, 'time') ?? (fraction ?? 0) * duration;
		// A finished book starts over.
		if (at > 0 && (!duration || at < duration - 5)) audio.currentTime = at;
	}

	function onTime() {
		if (!audio) return;
		time = audio.currentTime;
		if (time > 1) keeper.note(`time:${time.toFixed(1)}`, duration ? time / duration : 0);
	}

	function toggle() {
		if (!audio) return;
		if (audio.paused) audio.play().catch((e) => console.warn('Playback did not start', e));
		else audio.pause();
	}

	function skip(seconds: number) {
		if (audio) audio.currentTime = Math.min(Math.max(audio.currentTime + seconds, 0), duration || Infinity);
	}

	function setSpeed(value: number) {
		speed = value;
		if (audio) audio.playbackRate = value;
		try {
			localStorage.setItem(SPEED_KEY, String(value));
		} catch {
			// Private mode: the speed holds for this visit.
		}
	}

	function setSleep(minutes: number) {
		sleep = minutes;
		clearTimeout(sleepTimer);
		if (minutes)
			sleepTimer = setTimeout(() => {
				audio?.pause();
				sleep = 0;
			}, minutes * 60_000);
	}

	function onKey(e: KeyboardEvent) {
		if ((e.target as Element | null)?.closest?.('input, select, button, a') || e.ctrlKey || e.metaKey || e.altKey) return;
		if (e.key === ' ' || e.key === 'k') toggle();
		else if (e.key === 'ArrowLeft') skip(-15);
		else if (e.key === 'ArrowRight') skip(30);
		else return;
		e.preventDefault();
	}

	onMount(() => {
		const onVis = () => document.visibilityState === 'hidden' && keeper.flush();
		document.addEventListener('visibilitychange', onVis);
		window.addEventListener('pagehide', keeper.flush);
		const media = navigator.mediaSession;
		if (media) {
			media.metadata = new MediaMetadata({
				title: book.title,
				artist: book.authors.join(', '),
				artwork: book.cover_url ? [{ src: new URL(book.cover_url, location.href).href }] : []
			});
			media.setActionHandler('seekbackward', () => skip(-15));
			media.setActionHandler('seekforward', () => skip(30));
			media.setActionHandler('previoustrack', () => skip(-15));
			media.setActionHandler('nexttrack', () => skip(30));
		}
		return () => {
			keeper.flush();
			clearTimeout(sleepTimer);
			document.removeEventListener('visibilitychange', onVis);
			window.removeEventListener('pagehide', keeper.flush);
			if (media) {
				media.metadata = null;
				for (const a of ['seekbackward', 'seekforward', 'previoustrack', 'nexttrack'] as const) media.setActionHandler(a, null);
			}
		};
	});

	$effect(() => untrack(() => timeReading(book, () => keeper.fraction, () => playing)));
</script>

<svelte:head><title>{book.title} · Player</title></svelte:head>
<svelte:window onkeydown={onKey} />

<div class="flex min-h-dvh flex-col bg-bg text-fg">
	<header class="flex h-13 items-center px-2 sm:px-3">
		<a href="{base}/book/{book.book_id}" class="grid size-10 place-items-center rounded-full hover:bg-surface-2 hover:text-accent" aria-label="Back to the book" title="Back to the book"><Icon name="chevron_left" size={20} /></a>
	</header>
	<main class="mx-auto flex w-full max-w-lg flex-1 flex-col items-center justify-center gap-6 px-6 pb-10">
		<div class="w-48 max-w-[55vw] sm:w-60">
			<Cover src={book.cover_url} alt="Cover of {book.title}" title={book.title} author={book.authors[0] ?? ''} seed={book.book_id} eager />
		</div>
		<div class="text-center">
			<h1 class="font-serif text-3xl leading-tight italic">{book.title}</h1>
			{#if book.authors.length}<p class="mt-1 text-sm text-muted">{book.authors.join(', ')}</p>{/if}
		</div>

		<audio
			bind:this={audio}
			src={book.file_url}
			preload="metadata"
			onloadedmetadata={onLoaded}
			ondurationchange={() => (duration = audio && Number.isFinite(audio.duration) ? audio.duration : duration)}
			ontimeupdate={onTime}
			onplay={() => (playing = true)}
			onpause={() => {
				playing = false;
				keeper.flush();
			}}
			onwaiting={() => (waiting = true)}
			onplaying={() => (waiting = false)}
			onerror={() => (failed = true)}
		></audio>

		{#if failed}
			<p class="rounded-xl bg-danger/10 px-4 py-3 text-center text-sm" role="alert">Your browser can't play this {book.format} file.</p>
		{:else}
			<div class="w-full">
				<input
					class="w-full accent-accent"
					type="range"
					min="0"
					max={duration || 1}
					step="1"
					value={time}
					disabled={!duration}
					aria-label="Position in the audiobook"
					aria-valuetext={clock(time)}
					oninput={(e) => audio && (audio.currentTime = Number(e.currentTarget.value))}
				/>
				<div class="flex justify-between text-xs text-subtle tabular-nums">
					<span>{clock(time)}</span>
					{#if keeper.offline}<span class="text-danger">Place saved in this browser only</span>{/if}
					<span>{#if duration}{clock(left)} left{/if}</span>
				</div>
			</div>
			<div class="flex items-center gap-5">
				<button type="button" class="btn-outline size-14 rounded-full p-0 tabular-nums" aria-label="Back 15 seconds" onclick={() => skip(-15)}>−15</button>
				<button type="button" class="btn-primary size-20 rounded-full p-0" aria-label={playing ? 'Pause' : 'Play'} onclick={toggle}>
					<svg viewBox="0 0 24 24" width="30" height="30" fill="currentColor" aria-hidden="true" class:opacity-50={waiting}>
						{#if playing}<path d="M6 4h4v16H6zM14 4h4v16h-4z" />{:else}<path d="M7 4v16l13-8z" />{/if}
					</svg>
				</button>
				<button type="button" class="btn-outline size-14 rounded-full p-0 tabular-nums" aria-label="Forward 30 seconds" onclick={() => skip(30)}>+30</button>
			</div>
			<div class="flex flex-wrap justify-center gap-4 text-sm">
				<label class="flex items-center gap-2 text-muted">Speed
					<select class="input" value={speed} onchange={(e) => setSpeed(Number(e.currentTarget.value))}>
						{#each SPEEDS as s (s)}<option value={s}>{s}×</option>{/each}
					</select>
				</label>
				<label class="flex items-center gap-2 text-muted">Sleep timer
					<select class="input" value={sleep} onchange={(e) => setSleep(Number(e.currentTarget.value))}>
						<option value={0}>Off</option>
						{#each [15, 30, 45, 60] as m (m)}<option value={m}>{m} minutes</option>{/each}
					</select>
				</label>
			</div>
		{/if}
	</main>
</div>
