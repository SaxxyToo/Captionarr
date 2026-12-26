<script lang="ts">
	import { live } from '../lib/live.svelte';
	import Mark from '../lib/Mark.svelte';
	import { clock, episode, reason, show } from '../lib/words';

	const shows = $derived([...Map.groupBy(live.places, (place) => place.item)]);
</script>

<h1 tabindex="-1">Review</h1>
<p class="lead">
	{#if !live.loaded}Reading what is open
	{:else if !live.held.length && !live.places.length}Nothing is open. Every finished subtitle is as sure as Captionarr can make it.
	{:else}Until a doubtful word is settled, the subtitle shows what was heard. Settling it on this page comes later.{/if}
</p>

{#if live.held.length}
	<section aria-labelledby="held">
		<h2 id="held">Stopped</h2>
		<ul class="rows panel">
			{#each live.held as job (job.id)}
				{const item = $derived(live.items.get(job.item))}
				<li>
					<Mark mark="attention" />
					<div>
						<p class="title">{show(item)}, {episode(item, job.item)}</p>
						<p class="soft">{reason(job)}</p>
					</div>
				</li>
			{/each}
		</ul>
	</section>
{/if}

{#each shows as [id, places] (id)}
	{const item = $derived(live.items.get(id))}
	<section aria-labelledby="item-{id}">
		<h2 id="item-{id}">{show(item)}, {episode(item, id)}</h2>
		<ul class="places">
			{#each places as place (`${place.recording} ${place.first}`)}
				<li class="panel">
					<p class="line"><span>{place.before} <mark>{place.heard}</mark> {place.after}</span></p>
					<dl>
						{#if place.start !== null}
							<div><dt>At</dt><dd class="time">{clock(place.start)}</dd></div>
						{/if}
						{#if place.kind === 'long_word' && place.start !== null && place.end !== null}
							<div><dt>Problem</dt><dd>One word lasts {(place.end - place.start).toFixed(1)} seconds</dd></div>
						{:else}
							<div>
								<dt>Could also be</dt>
								<dd>{#each place.candidates as candidate, n (n)}<b>{candidate}</b>{/each}</dd>
							</div>
						{/if}
					</dl>
				</li>
			{/each}
		</ul>
	</section>
{/each}
{#if live.moreToReview}<p class="lead">There is more than fits on this page. The rest follows when these are settled.</p>{/if}

<style>
	section {
		margin-top: 2rem;
	}
	h2 {
		margin-bottom: 0.6rem;
		overflow-wrap: anywhere;
	}
	.title {
		font-weight: 600;
		overflow-wrap: anywhere;
	}
	.places {
		display: grid;
		gap: 1rem;
	}
	.places li {
		overflow: hidden;
	}
	/* The words as they look on the screen: white on black, at the bottom of a picture, whatever the theme. */
	.line {
		display: flex;
		align-items: end;
		justify-content: center;
		min-height: 7.5rem;
		padding: 1.25rem;
		background: #0b0b0d;
		color: #fff;
		font-size: clamp(1.1rem, 0.9rem + 1vw, 1.45rem);
		font-weight: 600;
		line-height: 1.35;
		text-align: center;
		text-wrap: balance;
		overflow-wrap: anywhere;
	}
	mark {
		background: none;
		color: inherit;
		text-decoration: underline wavy #ffd166 2px;
		text-underline-offset: 0.3em;
	}
	dl {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem 2rem;
		padding: 0.9rem 1rem;
	}
	dl div {
		display: flex;
		align-items: baseline;
		gap: 0.6rem;
	}
	dt {
		color: var(--soft);
		font-size: 0.9rem;
	}
	dd b + b {
		margin-left: 0.8rem;
	}
	.time {
		font-variant-numeric: tabular-nums;
	}
</style>
