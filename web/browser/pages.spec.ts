// C40: what a person sees and does, in a real browser. The server has tests of its own in web/tests.

import type { Page } from '@playwright/test';
import { expect, test } from './library';

const PAGES = ['/', '/library', '/review', '/appearance'];
const rows = (page: Page, section: string) => page.locator(`section[aria-labelledby=${section}] li`);
const connected = (page: Page) => expect(page.getByRole('status')).toHaveText('Up to date');
const open = async (page: Page, path: string) => {
	await page.goto(path);
	await connected(page);
};
const background = (page: Page) => page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor);
const GRUVBOX = 'rgb(40, 40, 40)';
const LATTE = 'rgb(239, 241, 245)';

test.describe('changes', () => {
	test('a new piece of work appears by itself', async ({ page, library }) => {
		await open(page, '/');
		const before = await rows(page, 'waiting').count();
		await library.tell('add');
		await expect(rows(page, 'waiting')).toHaveCount(before + 1);
	});

	test('the library follows too', async ({ page, library }) => {
		await open(page, '/library');
		await expect(page.locator('svg.waiting')).toHaveCount(2);
		await library.tell('finish');
		await expect(page.locator('svg.waiting')).toHaveCount(1);
	});

	test('what finishes during a lost connection is there once', async ({ page, library }) => {
		await open(page, '/');
		const waiting = await rows(page, 'waiting').count();
		const done = await rows(page, 'done').count();
		await library.tell('add');
		await expect(rows(page, 'waiting')).toHaveCount(waiting + 1);
		await library.tell('stop');
		await expect(page.getByRole('status')).toContainText('Connection lost');
		await library.tell('finish', 'finish', 'add', 'finish', 'start');
		await expect(page.getByRole('status')).toHaveText('Up to date', { timeout: 20_000 });
		await expect(rows(page, 'done')).toHaveCount(done + 2);
		await expect(rows(page, 'waiting')).toHaveCount(waiting - 1);
		await page.reload();
		await expect(rows(page, 'done')).toHaveCount(done + 2);
	});

	test('an older library is read again, and its changes go on', async ({ page, library }) => {
		await open(page, '/');
		const waiting = await rows(page, 'waiting').count();
		await library.tell('add');
		await expect(rows(page, 'waiting')).toHaveCount(waiting + 1);
		await library.tell('restore');
		await expect(rows(page, 'waiting')).toHaveCount(waiting, { timeout: 20_000 });
		await expect(page.getByRole('status')).toHaveText('Up to date');
		await library.tell('add');
		await expect(rows(page, 'waiting')).toHaveCount(waiting + 1);
	});

	test('a page that finds no server says so and goes on by itself', async ({ page }) => {
		await page.route('**/api/v1/**', (route) => route.abort());
		await page.goto('/');
		await expect(page.getByText('Captionarr does not answer')).toBeVisible();
		await page.unroute('**/api/v1/**');
		await expect(page.getByRole('status')).toHaveText('Up to date', { timeout: 10_000 });
	});
});

test('an empty library says that it is empty', async ({ page }) => {
	const { last_event } = await (await page.request.get('/api/v1/jobs')).json(); // so that no change follows
	const empty = { last_event, more: false, items: [], jobs: [], held: [], places: [] };
	await page.route(/\/api\/v1\/(jobs|library|review)/, (route) => route.fulfill({ json: empty }));
	await open(page, '/');
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Nothing needs you');
	await expect(page.getByText('Nothing is finished yet.')).toBeVisible();
	await open(page, '/library');
	await expect(page.getByText('There are no episodes yet.')).toBeVisible();
	await open(page, '/review');
	await expect(page.getByText('Nothing is open.')).toBeVisible();
});

test('a long library is read to its end', async ({ page }) => {
	const item = (id: number) => ({ id, work: 'Long', season: 1, episode: `${id}`, state: 'idle', subtitle: true, open: 0 });
	await page.route(/\/api\/v1\/library/, (route) => {
		const after = Number(new URL(route.request().url()).searchParams.get('after'));
		const items = Array.from({ length: Math.min(200, 450 - after) }, (_, n) => item(after + n + 1));
		return route.fulfill({ json: { last_event: 0, more: after + 200 < 450, items } });
	});
	await page.goto('/library');
	await expect(page.locator('main li')).toHaveCount(450);
});

test('a title with HTML in it is shown as text', async ({ page }) => {
	await open(page, '/library');
	await expect(page.getByRole('heading', { name: 'Clockwork <b>Orchard</b> & Sons' })).toBeVisible();
	await expect(page.locator('main b')).toHaveCount(0);
});

test('the library can be searched and filtered', async ({ page }) => {
	await open(page, '/library');
	await page.getByRole('radio', { name: 'All' }).focus();
	await page.keyboard.press('ArrowRight');
	await expect(page.getByRole('radio', { name: 'Needs you' })).toBeChecked();
	await expect(page.locator('main li')).toHaveCount(2);
	await page.getByRole('searchbox').fill('nothing like it');
	await expect(page.getByText('No episode fits this search.')).toBeVisible();
});

test('everything can be reached with the keyboard, and the focus is seen', async ({ page }) => {
	await open(page, '/');
	const skip = page.getByRole('link', { name: 'Skip to the content' });
	await skip.focus();
	await expect(skip).toBeInViewport();
	await page.keyboard.press('Enter');
	await expect(page.locator('main')).toBeFocused();
	const review = page.getByRole('navigation').getByRole('link', { name: 'Review' });
	await page.keyboard.press('Shift'); // the last thing used is the keyboard
	await review.focus();
	await expect(review).toHaveCSS('outline-style', 'solid');
	await page.keyboard.press('Enter');
	await expect(page.getByRole('heading', { level: 1, name: 'Review' })).toBeFocused();
	await expect(page).toHaveTitle('Review · Captionarr');
	await page.goBack();
	await expect(page).toHaveTitle('Dashboard · Captionarr');
});

for (const path of PAGES)
	test(`${path} fits on a phone and names everything that can be used`, async ({ page }) => {
		await page.setViewportSize({ width: 360, height: 740 });
		await open(page, path);
		await expect(page.locator('main h1')).toBeVisible();
		expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
		const nameless = await page.locator('a, button, input').evaluateAll(
			(all) =>
				all.filter((e) => !(e.getAttribute('aria-label') || e.textContent?.trim() || (e as HTMLInputElement).labels?.length))
					.length
		);
		expect(nameless).toBe(0);
	});

test('nothing moves for a person who asked for that', async ({ page }) => {
	const animation = () => page.locator('svg.working path').first().evaluate((e) => getComputedStyle(e).animationName);
	await page.emulateMedia({ reducedMotion: 'reduce' });
	await open(page, '/library');
	expect(await animation()).toBe('none');
	await page.emulateMedia({ reducedMotion: 'no-preference' });
	expect(await animation()).not.toBe('none');
});

test.describe('themes', () => {
	test('a choice stays, and is there before the program runs', async ({ page }) => {
		await page.emulateMedia({ colorScheme: 'dark' });
		await open(page, '/appearance');
		await page.getByRole('radio', { name: /^Gruvbox by/ }).check();
		await expect.poll(() => background(page)).toBe(GRUVBOX);
		await page.route('**/assets/*.js', (route) => route.abort());
		await page.goto('/');
		await expect(page.locator('h1')).toHaveCount(0);
		expect(await background(page)).toBe(GRUVBOX);
	});

	test('light and dark follow the system unless a person decides', async ({ page }) => {
		await page.emulateMedia({ colorScheme: 'dark' });
		await open(page, '/appearance');
		const dark = await background(page);
		await page.emulateMedia({ colorScheme: 'light' });
		await expect.poll(() => background(page)).toBe(LATTE);
		await page.getByRole('radio', { name: 'Always dark' }).check();
		await expect.poll(() => background(page)).toBe(dark);
	});

	test('a broken choice falls back', async ({ page }) => {
		await page.emulateMedia({ colorScheme: 'light' });
		await open(page, '/');
		for (const broken of ['{broken', 'null', '5', '{"light":"gone","mode":7}']) {
			await page.evaluate((text) => localStorage.setItem('look', text), broken);
			await page.reload();
			expect(await background(page), broken).toBe(LATTE);
			await connected(page); // the page works, and is not left while it still connects
		}
	});

	for (const path of PAGES)
		test(`every text on ${path} can be read in every theme`, async ({ page }) => {
			await open(page, '/appearance');
			const names = await page.locator('.theme').evaluateAll((all) => all.map((e) => (e as HTMLElement).dataset.theme!));
			expect(names.length).toBeGreaterThan(10);
			await open(page, path);
			await expect(page.locator('main li, main .theme').first()).toBeVisible();
			const found = await page.evaluate((names) => {
				const light = (color: string) => {
					const [r, g, b] = color.match(/[\d.]+/g)!.map((v) => {
						const c = Number(v) / 255;
						return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
					}) as [number, number, number];
					return 0.2126 * r + 0.7152 * g + 0.0722 * b;
				};
				const behind = (e: Element | null): string => {
					const color = e ? getComputedStyle(e).backgroundColor : 'rgb(255, 255, 255)';
					return /, 0\)$/.test(color) ? behind(e!.parentElement) : color;
				};
				const texts = [...document.querySelectorAll('#app *')].filter(
					(e) => e.getClientRects().length && [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim())
				);
				const low: string[] = [];
				for (const name of names) {
					document.documentElement.dataset.theme = name;
					for (const e of texts) {
						const [a, b] = [light(getComputedStyle(e).color), light(behind(e))];
						const contrast = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
						if (contrast < 4.5) low.push(`${name}: ${contrast.toFixed(2)} ${e.textContent!.slice(0, 30)}`);
					}
				}
				return { texts: texts.length, low };
			}, names);
			expect(found.texts).toBeGreaterThan(10);
			expect(found.low).toEqual([]);
		});
});
