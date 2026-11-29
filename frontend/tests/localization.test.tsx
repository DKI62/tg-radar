import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import { App } from '@/app/App';
import { initialState, StoreProvider } from '@/app/store';
import { translate } from '@/i18n/locale';
import english from '@/i18n/en.json';
import { batchMarkdown, contextMarkdown, makeBatch } from '@/features/digest/export';

beforeAll(() => { window.HTMLElement.prototype.scrollIntoView = vi.fn(); });
afterEach(cleanup);

it('provides non-empty English text for the declared translations', () => {
  for (const [source, target] of Object.entries(english)) {
    expect(source.trim()).not.toBe('');
    expect(target.trim()).not.toBe('');
    expect(target).not.toMatch(/\p{Script=Cyrillic}/u);
    expect(translate('ru', source)).toBe(source);
    expect(translate('en', source)).toBe(target);
    expect(target.match(/\{\w+\}/g)?.sort()).toEqual(source.match(/\{\w+\}/g)?.sort());
  }
});

it('switches language from Settings and keeps the open screen and original post', async () => {
  const base = initialState();
  const post = { ...base.items[0], title: 'Оригинальный заголовок', isDemo: false };
  const snapshot = { contractVersion: 1 as const, ...base.data, items: [post], preferences: base.preferences };
  const execute = vi.fn(async () => ({ ...snapshot, preferences: { ...base.preferences, language: 'en' as const } }));
  render(<StoreProvider adapter={{ snapshot: async () => snapshot, execute }}><App/></StoreProvider>);
  const navigation = await screen.findByRole('navigation', { name: 'Главная навигация' }, { timeout: 10000 });
  fireEvent.click(within(navigation).getByRole('button', { name: 'Настройки' }));
  const language = screen.getByRole('combobox', { name: 'Язык интерфейса' });
  fireEvent.keyDown(language, { key: 'ArrowDown' });
  fireEvent.click(await screen.findByRole('option', { name: 'English' }));
  expect(await screen.findByRole('combobox', { name: 'Interface language' })).toHaveTextContent('English');
  expect(document.documentElement.lang).toBe('en');
  expect(execute).toHaveBeenCalledWith(expect.objectContaining({
    action: { type: 'prefs', patch: { language: 'en' } },
  }));
  fireEvent.click(within(screen.getByRole('navigation', { name: 'Main navigation' })).getByRole('button', { name: 'Overview' }));
  expect(await screen.findAllByText(post.title)).not.toHaveLength(0);
}, 20000);

it('formats translated templates without rewriting the source title', () => {
  expect(translate('en', 'Выбрать {title}', {title:'Новая {неподставляемая} новость'}))
    .toBe('Select Новая {неподставляемая} новость');
  expect(translate('en', 'Страница {page}', {page:1000})).toBe('Page 1,000');
  expect(translate('en', 'Telegram просит подождать 12 с. Повторите позже.'))
    .toBe('Telegram has asked you to wait 12 seconds. Try again later.');
  expect(translate('en', 'Ответ модели не соответствует схеме AI Analyst 5.'))
    .toBe('The model’s response did not match AI Analyst schema 5.');
});

it('localizes exported Markdown while keeping the exact original text and note', () => {
  const post = {
    ...initialState().items[0],
    isDemo: false,
    title: 'Полное название',
    summary: 'Первая строка\nВторая строка — оригинал',
    notes: 'Моя исходная заметка',
    digestSelected: true,
  };
  const batch = makeBatch([post], 1, '2026-11-27T12:00:00Z', 'Дневной обзор');
  expect(batchMarkdown(batch, 'full', 'en')).toContain('# TG Radar — Daytime review');
  const review = contextMarkdown([post], 'На проверку', 0, true, 'en');
  for (const markdown of [batchMarkdown(batch, 'full', 'en'), review]) {
    expect(markdown).toContain('Полное название');
    expect(markdown).toContain(`Start of original text\n\n${post.summary}\n\nEnd of original text`);
    expect(markdown).toContain(`My note: ${post.notes}`);
  }
});
