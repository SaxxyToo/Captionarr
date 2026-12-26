// How things are called on the pages.

import type { Item, Job } from './api';

export type Mark = 'working' | 'attention' | 'waiting' | 'done' | 'doubt' | 'new';

export const show = (item: Item | undefined) => item?.work ?? 'Not named yet';

export function episode(item: Item | undefined, id: number): string {
	if (!item || (item.season === null && item.episode === null)) return `Video ${id}`;
	if (item.season === null) return item.episode ?? `Video ${id}`;
	return `Season ${item.season}, episode ${item.episode ?? '?'}`;
}

export function standing(item: Item): { mark: Mark; text: string } {
	if (item.state === 'working') return { mark: 'working', text: 'Working' };
	if (item.state === 'attention') return { mark: 'attention', text: 'Needs you' };
	if (item.state === 'waiting') return { mark: 'waiting', text: 'Waiting' };
	if (item.open) return { mark: 'doubt', text: `Done, ${item.open} to check` };
	return item.subtitle ? { mark: 'done', text: 'Done' } : { mark: 'new', text: 'New' };
}

const ACTIONS: Record<string, string> = {
	speech: 'Listening to the dub',
	subtitle: 'Writing the subtitle',
	video: 'Putting the subtitle into the video'
};
export const action = (job: Job) => ACTIONS[job.action] ?? job.action;
export const finished = (job: Job) => (job.action === 'video' ? 'Video with the subtitle' : 'Subtitle written');

const REASONS: Record<string, string> = {
	unverified_delivery: 'The subtitle at the destination is not the one Captionarr wrote last, so it was left alone.',
	not_playable: 'The finished video could not be played.',
	not_shown: 'The subtitle did not appear in the picture.',
	another_worker: 'Another process was already working on it.',
	coverage: 'Part of the speech has no words.',
	repetition: 'The same words were heard over and over.',
	hallucination: 'Words were heard where nobody speaks.',
	sync: 'The words do not fit the picture in time.'
};
export const FILES = 'Captionarr cannot use one of its files, so nothing was done. Its log says which one.';

export const reason = (job: Job) =>
	REASONS[job.reason ?? ''] ??
	(job.reason && job.reason !== 'other' ? `It stopped: ${job.reason.replaceAll('_', ' ')}.` : 'It stopped, and nobody noted why.');

const LINES: Record<string, string> = {
	set_up: 'Set up',
	sign_in: 'Sign-in',
	prove: 'Password typed again',
	sign_out: 'Sign-out',
	sign_out_everywhere: 'Sign-out everywhere',
	reset: 'Reset on the computer',
	allow: 'Sharing allowed',
	forbid: 'Sharing stopped',
	send: 'Something was sent'
};
export const KINDS = Object.entries(LINES);
export const line = (what: string) => LINES[what] ?? what;
export const outcome = (result: string | null) =>
	({ done: '', refused: 'Refused', failed: 'Failed' })[result ?? ''] ?? 'Not known whether it was finished';

export function clock(seconds: number): string {
	const whole = Math.max(0, Math.floor(seconds));
	const [h, m, s] = [Math.floor(whole / 3600), Math.floor(whole / 60) % 60, whole % 60];
	return (h ? `${h}:${String(m).padStart(2, '0')}` : `${m}`) + `:${String(s).padStart(2, '0')}`;
}

const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' });
export function ago(then: number, now: number): string {
	const seconds = Math.min(0, then - now);
	for (const [unit, size] of [['day', 86400], ['hour', 3600], ['minute', 60]] as const)
		if (-seconds >= size) return relative.format(Math.ceil(seconds / size), unit);
	return 'just now';
}
