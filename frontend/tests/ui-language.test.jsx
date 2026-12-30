/** The application shell and dates are Ukrainian; source text has its own language. */
import { describe, expect, it } from 'vitest';
import shellHtml from '../index.html?raw';
import { formatDate } from '../src/ui.jsx';

describe('Ukrainian application language', () => {
  it('declares Ukrainian to the browser and formats a month and an unknown time in Ukrainian', () => {
    const shell = new DOMParser().parseFromString(shellHtml, 'text/html');
    expect(shell.documentElement.lang).toBe('uk');
    expect(shell.title).toBe('RuANAL · Перевірка тверджень');
    expect(formatDate('2026-03-16T12:00:00Z', { dateOnly: true })).toContain('березня 2026');
    expect(formatDate(null)).toBe('Час не встановлено');
  });
});
