<script lang="ts">
	import type { Job } from '../lib/api';
	import { live } from '../lib/live.svelte';
	import Mark from '../lib/Mark.svelte';
	import { action, ago, episode, finished, reason, show, type Mark as Shape } from '../lib/words';

	let now = $state(Date.now() / 1000);
	$effect(() => {
		const timer = setInterval(() => (now = Date.now() / 1000), 20_000);
		return () => clearInterval(timer);
	});
	$effect(() => {
		void live.jobs.size;
		now = Date.now() / 1000;
	});

	const all = $derived([...live.jobs.values()].sort((a, b) => b.updated - a.updated));
	const working = $derived(all.filter((j) => j.state === 'claimed'));
	const waiting = $derived(all.filter((j) => j.state === 'queued' || j.state === 'paused'));
	const done = $derived(all.filter((j) => j.state === 'done' && j.action !== 'speech').slice(0, 6));
	const doubtful = $derived(new Set(live.places.map((p) => p.item)).size);
	const headline = $derived(
		live.held.length
			? `${live.held.length} ${live.held.length === 1 ? 'episode needs' : 'episodes need'} you`
			: working.length
				? `Working on ${working.length} ${working.length === 1 ? 'episode' : 'episodes'}`
				: 'Nothing needs you'
	);
</script>

{#snippet rows(jobs: Job[], shape: (job: Job) => Shape, text: (job: Job) => string)}
	<ul class="rows panel">
		{#each jobs as job (job.id)}
			{const item = $derived(live.items.get(job.item))}
			<li>
				<Mark mark={shape(job)} />
				<div>
					<p class="title">{show(item)}</p>
					<p class="soft">{episode(item, job.item)} · {text(job)}</p>
				</div>
				<time class="soft" datetime={new Date(job.updated * 1000).toISOString()}>{ago(job.updated, now)}</time>
			</li>
		{/each}
	</ul>
{/snippet}

{#if !live.loaded}
	<h1 tabindex="-1">Dashboard</h1>
	<p class="lead">{live.link === 'lost' ? 'Captionarr does not answer. This page tries again by itself.' : 'Reading the library'}</p>
{:else}
	<h1 tabindex="-1">{headline}</h1>
	<p class="lead">
		{#if doubtful}
			{doubtful} finished {doubtful === 1 ? 'episode has' : 'episodes have'} words <a href="/review">you may want to check</a>.
		{:else}
			No finished episode has words to check.
		{/if}
	</p>

	{#if live.held.length}
		<section aria-labelledby="held">
			<h2 id="held">Needs you</h2>
			{@render rows(live.held, () => 'attention', reason)}
		</section>
	{/if}
	<div class="two">
		<section aria-labelledby="working">
			<h2 id="working">Working now</h2>
			{#if working.length}{@render rows(working, () => 'working', action)}
			{:else}<p class="panel empty">Nothing at the moment.</p>{/if}
		</section>
		<section aria-labelledby="waiting">
			<h2 id="waiting">Waiting</h2>
			{#if waiting.length}
				{@render rows(waiting, () => 'waiting', (job) => (job.state === 'paused' ? 'Paused' : 'Next in line'))}
			{:else}<p class="panel empty">Nothing is waiting.</p>{/if}
		</section>
	</div>
	<section aria-labelledby="done">
		<h2 id="done">Recently finished</h2>
		{#if done.length}{@render rows(done, () => 'done', finished)}
		{:else}<p class="panel empty">Nothing is finished yet.</p>{/if}
	</section>
{/if}

<style>
	section {
		margin-top: 2rem;
		min-width: 0;
	}
	h2 {
		margin-bottom: 0.6rem;
	}
	.two {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(100%, 20rem), 1fr));
		column-gap: 1.25rem;
	}
	li div {
		min-width: 0;
		flex: 1;
	}
	.title {
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	li .soft {
		font-size: 0.9rem;
	}
	time {
		flex: none;
		font-variant-numeric: tabular-nums;
	}
</style>
