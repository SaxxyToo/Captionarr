// C42: the first setup, signing in and signing out, as a person does it.

import type { Page } from '@playwright/test';
import { connected, fits, open, readable } from './helpers';
import { expect, test } from './library';

const GOOD = 'a made-up password'; // serve.py has the same
const heading = (page: Page, name: string) => page.getByRole('heading', { level: 1, name });
const password = (page: Page) => page.getByLabel('Password', { exact: true });

test.describe('the first setup', () => {
	test.use({ person: 'new' });

	test('a code and a password open the page that was asked for', async ({ page, library }) => {
		await page.goto('/library');
		await expect(heading(page, 'Choose a password')).toBeFocused();
		await expect(page).toHaveTitle('Set up · Captionarr');
		await page.keyboard.press('Tab');
		await page.keyboard.type(library.secret.toLowerCase());
		await page.keyboard.press('Tab');
		await expect(password(page)).toBeFocused();
		await page.keyboard.type('short');
		await page.keyboard.press('Enter');
		await expect(page.getByRole('alert')).toContainText('too short');
		await expect(password(page)).toBeFocused();
		await password(page).fill('another made-up password');
		await page.keyboard.press('Enter');
		await expect(heading(page, 'Library')).toBeVisible();
		await connected(page);
		await page.reload();
		await connected(page);
	});

	test('a wrong code is refused, and says where the right one is', async ({ page }) => {
		await page.goto('/');
		await page.getByLabel('Setup code').fill('AAAA-AAAA-AAAA-AAAA');
		await password(page).fill(GOOD);
		await page.getByRole('button').click();
		await expect(page.getByRole('alert')).toContainText('Take the last one from the log');
		await expect(page.getByLabel('Setup code')).toBeFocused();
	});

	test('somebody who was faster is noticed', async ({ page, context, library }) => {
		await page.goto('/');
		await expect(heading(page, 'Choose a password')).toBeVisible();
		const made = await page.request.post('/api/v1/access/setup', {
			headers: { origin: library.url },
			data: { code: library.secret, password: GOOD }
		});
		expect(made.ok()).toBe(true);
		await context.clearCookies();
		await page.getByLabel('Setup code').fill(library.secret);
		await password(page).fill(GOOD);
		await page.getByRole('button').click();
		await expect(heading(page, 'Sign in')).toBeFocused();
	});
});

test.describe('signing in', () => {
	test.use({ person: 'signed out' });

	test('nothing of the library is asked for or shown before', async ({ page, library }) => {
		const asked: string[] = [];
		page.on('request', (request) => asked.push(request.url().slice(library.url.length)));
		await page.goto('/library');
		await expect(heading(page, 'Sign in')).toBeFocused();
		await expect(page.locator('body')).not.toContainText('Lanterns');
		expect(asked.filter((path) => path.startsWith('/api/'))).toEqual(['/api/v1/access']);
	});

	test('the password opens it, and scripts cannot read the session', async ({ page, context }) => {
		await page.goto('/review');
		await password(page).fill(GOOD);
		await page.getByRole('button').click();
		await connected(page);
		await expect(heading(page, 'Review')).toBeVisible();
		expect(await page.evaluate(() => document.cookie)).toBe('');
		const [cookie] = await context.cookies();
		expect([cookie?.name, cookie?.httpOnly, cookie?.sameSite]).toEqual(['captionarr', true, 'Strict']);
		expect(page.url()).toMatch(/\/review$/);
		expect(await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]))).not.toContain('made-up');
	});

	test('wrong passwords have to wait, and then it goes on', async ({ page }) => {
		await page.goto('/');
		const button = page.getByRole('button', { name: 'Sign in' });
		for (let n = 0; n < 5; n++) {
			await password(page).fill(`wrong ${n}`);
			await button.click();
			await expect(page.getByRole('alert')).toHaveText('This is not the password.');
			await expect(password(page)).toHaveAttribute('aria-invalid', 'true');
		}
		await password(page).fill(GOOD);
		await button.click();
		await expect(page.getByRole('alert')).toHaveText('Too many tries. The next one is possible in 1 second.');
		await expect(button).toBeDisabled();
		await expect(button).toBeEnabled();
		await button.click();
		await connected(page);
	});

	test('a password manager finds what it needs, and the password can be shown', async ({ page }) => {
		await page.goto('/');
		await expect(password(page)).toHaveAttribute('autocomplete', 'current-password');
		await expect(page.locator('input[autocomplete=username]')).toHaveValue('administrator');
		await expect(password(page)).toHaveAttribute('type', 'password');
		await page.getByLabel('Show the password').check();
		await expect(password(page)).toHaveAttribute('type', 'text');
	});

	test('a server that does not answer is no sign-in page', async ({ page }) => {
		await page.route('**/api/v1/**', (route) => route.abort());
		await page.goto('/');
		await expect(page.getByRole('alert')).toContainText('does not answer');
		await expect(password(page)).toHaveCount(0);
		await page.unroute('**/api/v1/**');
		await expect(heading(page, 'Sign in')).toBeVisible({ timeout: 10_000 });
	});
});

test.describe('signing out', () => {
	test('leaves nothing of the library behind, also not for the back button', async ({ page }) => {
		await open(page, '/library');
		await expect(page.locator('main')).toContainText('Lanterns');
		await page.getByRole('link', { name: 'Access' }).click();
		await expect(heading(page, 'Access')).toBeFocused();
		await page.getByRole('button', { name: 'Sign out', exact: true }).click();
		await expect(heading(page, 'Sign in')).toBeFocused();
		await page.goBack();
		await expect(heading(page, 'Sign in')).toBeVisible();
		await expect(page.locator('body')).not.toContainText('Lanterns');
		await password(page).fill(GOOD);
		await page.getByRole('button').click();
		await connected(page);
		await expect(page.locator('main')).toContainText('Lanterns');
	});

	test('on another device closes this page by itself', async ({ page, library }) => {
		await open(page, '/library');
		await library.tell('leave');
		await expect(heading(page, 'Sign in')).toBeVisible();
		await expect(page.locator('body')).not.toContainText('Lanterns');
	});

	test('everywhere, by the button, closes the other page too', async ({ page, context }) => {
		await open(page, '/access');
		const other = await context.newPage();
		await open(other, '/library');
		await page.getByRole('button', { name: 'Sign out everywhere' }).click();
		await expect(heading(page, 'Sign in')).toBeVisible();
		await expect(heading(other, 'Sign in')).toBeVisible();
	});

	test('while the connection is lost is noticed afterwards', async ({ page, library }) => {
		await open(page, '/');
		await library.tell('stop', 'leave', 'start');
		await expect(heading(page, 'Sign in')).toBeVisible({ timeout: 20_000 });
	});
});

for (const person of ['new', 'signed out'] as const)
	test.describe(`the page of a person who is ${person}`, () => {
		test.use({ person });
		test('fits on a phone, has names and can be read in every theme', async ({ page }) => {
			await page.setViewportSize({ width: 360, height: 740 });
			await page.goto('/');
			await page.getByRole('button').click(); // the browser asks for what is missing
			if (person === 'new') await page.getByLabel('Setup code').fill('wrong');
			else await page.getByText('Forgotten the password?').click();
			await password(page).fill('wrong');
			await page.getByRole('button').click();
			await expect(page.getByRole('alert')).not.toBeEmpty();
			await fits(page);
			const css = await (await page.request.get('/themes.css')).text();
			const names = [...new Set([...css.matchAll(/data-theme="([\w-]+)"/g)].map((m) => m[1]!))];
			expect(names.length).toBeGreaterThan(10);
			await readable(page, names);
		});
	});

test.describe('sharing and the record', () => {
	const allow = (page: Page) => page.getByRole('button', { name: 'Allow Made-up Speech: speech' });

	test('sharing is off, and allowing it asks for the password again', async ({ page, library }) => {
		await library.tell('later');
		await open(page, '/access');
		await expect(page.getByText('Off', { exact: true })).toHaveCount(2);
		await allow(page).click();
		const again = page.getByLabel('Your password, to allow this');
		await expect(again).toBeFocused();
		await page.keyboard.type('not the password');
		await page.keyboard.press('Enter');
		await expect(page.getByText('This is not the password. Nothing was changed.')).toBeVisible();
		await expect(page.getByText('Off', { exact: true })).toHaveCount(2);
		await again.fill(GOOD);
		await page.keyboard.press('Enter');
		await expect(page.getByText('Allowed', { exact: true })).toHaveCount(1);
		await page.getByRole('button', { name: 'Stop Made-up Speech: speech' }).click();
		await expect(page.getByText('Off', { exact: true })).toHaveCount(2);
	});

	test('the record says what was done, and can show one kind only', async ({ page }) => {
		await open(page, '/access');
		await allow(page).click();
		const lines = page.getByRole('region', { name: 'What was done here' }).getByRole('listitem');
		await expect(lines).toHaveCount(2);
		await expect(lines.first()).toContainText('Sharing allowed · Made-up Speech: speech');
		await page.getByLabel('Show', { exact: true }).selectOption({ label: 'Set up' });
		await expect(lines).toHaveCount(1);
		await expect(lines).toContainText('Set up');
		await page.getByLabel('Show', { exact: true }).selectOption({ label: 'Reset on the computer' });
		await expect(lines).toHaveText('Nothing of this kind yet.');
	});
});
