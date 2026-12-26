// What the pages show, kept up to date by the changes that the server sends.

import { SvelteMap } from 'svelte/reactivity';
import { get, sayOut, type Change, type Item, type Job, type Jobs, type Library, type Place, type Review } from './api';

const SOON = 250; // milliseconds. Several changes at once are one reason to read the lists again
const AGAIN = 3000;

class Live {
	link: 'starting' | 'live' | 'lost' = $state('starting');
	loaded = $state(false);
	jobs = new SvelteMap<number, Job>(); // by number, so a job that changes twice is still one
	items = new SvelteMap<number, Item>();
	held: Job[] = $state([]);
	places: Place[] = $state([]);
	moreToReview = $state(false);

	#seen = 0; // the last change that is in these lists
	#asked = 0;
	#timer: ReturnType<typeof setTimeout> | undefined;
	#feed: EventSource | undefined;
	#life = 0; // rises when a person signs out, and whatever began before then is dropped

	async start() {
		const life = this.#life;
		try {
			await this.#read(true);
			if (life === this.#life) this.#listen();
		} catch {
			if (life === this.#life) this.#later(() => this.start());
		}
	}

	/** Forgets everything. Nothing of the library may stay on the page of a person who signed out. */
	stop() {
		this.#life++;
		this.#asked++;
		clearTimeout(this.#timer);
		this.#feed?.close();
		this.#feed = undefined;
		this.items.clear();
		this.jobs.clear();
		this.held = [];
		this.places = [];
		this.moreToReview = this.loaded = false;
		this.link = 'starting';
		this.#seen = 0;
	}

	#later(then: () => void) {
		const life = this.#life;
		this.link = 'lost';
		setTimeout(() => {
			if (life === this.#life) then();
		}, AGAIN);
	}

	/** Reads the lists. An answer that a later question has overtaken is dropped. */
	async #read(everything: boolean) {
		const turn = ++this.#asked;
		const items: Item[] = [];
		let oldest = Infinity;
		for (let more = true; more; ) {
			const page: Library = await get(`library?after=${items.at(-1)?.id ?? 0}`);
			items.push(...page.items);
			oldest = Math.min(oldest, page.last_event);
			more = page.more;
		}
		const [review, jobs] = await Promise.all([
			get<Review>('review'),
			everything ? get<Jobs>('jobs') : undefined
		]);
		if (turn !== this.#asked) return;
		this.items.clear();
		for (const item of items) this.items.set(item.id, item);
		this.held = review.held;
		this.places = review.places;
		this.moreToReview = review.more;
		if (jobs) {
			this.jobs.clear();
			for (const job of jobs.jobs) this.jobs.set(job.id, job);
			this.#seen = Math.min(oldest, review.last_event, jobs.last_event);
		}
		this.loaded = true;
	}

	#soon() {
		const life = this.#life;
		clearTimeout(this.#timer);
		this.#timer = setTimeout(() => {
			this.#read(false).catch(() => {
				if (life === this.#life) this.#soon();
			});
		}, SOON);
	}

	#listen() {
		this.#feed?.close();
		const feed = new EventSource(`/api/v1/events?after=${this.#seen}`);
		this.#feed = feed;
		feed.addEventListener('open', () => (this.link = 'live'));
		feed.addEventListener('change', (event) => {
			const change: Change = JSON.parse(event.data);
			if (change.id <= this.#seen) return;
			this.#seen = change.id;
			this.jobs.set(change.job.id, change.job);
			this.#soon();
		});
		feed.addEventListener('reset', () => {
			// A change that came while the lists are read would be lost with the old ones. So listen again afterwards.
			feed.close();
			clearTimeout(this.#timer);
			this.start();
		});
		feed.addEventListener('signed_out', () => {
			feed.close();
			sayOut();
		});
		feed.addEventListener('error', () => {
			if (feed !== this.#feed) return;
			this.link = 'lost';
			// The browser tries again by itself, unless the server answered with something else. Then the session may
			// have ended.
			if (feed.readyState !== EventSource.CLOSED) return;
			sayOut();
			this.#later(() => this.#listen());
		});
	}
}

export const live = new Live();
