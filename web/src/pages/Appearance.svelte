<script lang="ts">
	import { get, type Look } from '../lib/api';

	const MODES = { system: 'As the system', dark: 'Always dark', light: 'Always light' } as const;
	let chosen = $state(window.captionarrLook.read());
	let kept = $state(true);
	const themes = get<Look[]>('themes');

	function choose(change: Partial<typeof chosen>) {
		kept = window.captionarrLook.choose(change);
		chosen = window.captionarrLook.read();
	}
</script>

<h1 tabindex="-1">Appearance</h1>
<p class="lead">
	One theme for dark and one for light. This is kept in this browser{#if !kept}. <strong>The browser refused to keep it.</strong>{:else}.{/if}
</p>

<fieldset class="modes">
	<legend>Light or dark</legend>
	{#each Object.entries(MODES) as [mode, name] (mode)}
		<label><input type="radio" name="mode" checked={chosen.mode === mode} onchange={() => choose({ mode: mode as typeof chosen.mode })} />{name}</label>
	{/each}
</fieldset>

{#await themes}
	<p class="lead">Reading the themes</p>
{:then all}
	{#each ['dark', 'light'] as const as mode (mode)}
		<fieldset>
			<legend>{mode === 'dark' ? 'Dark theme' : 'Light theme'}</legend>
			<div class="themes">
				{#each all.filter((t) => t.mode === mode) as theme (theme.id)}
					<label class="theme" data-theme={theme.id}>
						<input type="radio" name={mode} checked={chosen[mode] === theme.id} onchange={() => choose({ [mode]: theme.id })} />
						<span class="title">{theme.name}</span>
						<span class="soft">by {theme.creator}</span>
						<span class="dots" aria-hidden="true"><i class="fill"></i><i class="good"></i><i class="warn"></i><i class="bad"></i></span>
					</label>
				{/each}
			</div>
		</fieldset>
	{/each}

	<section aria-labelledby="thanks">
		<h2 id="thanks">Who made these themes</h2>
		<p class="lead">
			The colours belong to their creators. Captionarr changes a shade only where text would be too hard to read. The
			format is the one of <a href="https://omarchy.org" target="_blank" rel="noreferrer">Omarchy</a>.
		</p>
		<ul class="rows panel">
			{#each all as theme (theme.id)}
				<li>
					<span class="who">{theme.name}, {theme.creator}</span>
					<a href={theme.project} target="_blank" rel="noreferrer" aria-label="Project of {theme.name}">Project</a>
					<span class="soft">{theme.licence}</span>
				</li>
			{/each}
		</ul>
	</section>
{:catch}
	<p class="lead">The themes could not be read. Open this page again once Captionarr answers.</p>
{/await}

<style>
	fieldset {
		margin-top: 2rem;
		border: 0;
		min-width: 0;
	}
	legend,
	h2 {
		margin-bottom: 0.6rem;
		font-size: 1.05rem;
		font-weight: 650;
	}
	.modes label {
		display: inline-flex;
		align-items: center;
		gap: 0.5rem;
		min-height: 2.75rem;
		margin-right: 1.5rem;
	}
	.themes {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(11.5rem, 1fr));
		gap: 0.8rem;
	}
	/* Each card wears its own theme. */
	.theme {
		position: relative;
		display: grid;
		gap: 0.1rem;
		padding: 0.9rem 1rem;
		border: 1px solid var(--edge);
		border-radius: 12px;
		background: var(--back);
		color: var(--text);
		cursor: pointer;
	}
	.theme input {
		position: absolute;
		top: 1rem;
		right: 1rem;
		width: 1.1rem;
		height: 1.1rem;
		margin: 0;
	}
	.theme:has(:checked) {
		border-color: var(--accent);
		box-shadow: inset 0 0 0 1px var(--accent);
	}
	.theme .title {
		padding-right: 1.6rem;
		font-weight: 620;
	}
	.theme .soft {
		font-size: 0.85rem;
	}
	.dots {
		display: flex;
		gap: 0.35rem;
		margin-top: 0.7rem;
	}
	.dots i {
		width: 1.6rem;
		height: 0.5rem;
		border-radius: 99px;
	}
	.fill {
		background: var(--fill);
	}
	.good {
		background: var(--good);
	}
	.warn {
		background: var(--warn);
	}
	.bad {
		background: var(--bad);
	}
	section {
		margin-top: 2.5rem;
	}
	section .rows {
		margin-top: 1rem;
	}
	.who {
		flex: 1;
	}
</style>
