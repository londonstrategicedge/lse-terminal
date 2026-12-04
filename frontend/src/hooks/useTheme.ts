import { useEffect, useSyncExternalStore } from 'react';
import { useUserPref } from './useUserPref';

type Theme = 'dark' | 'light';

function readBaseTheme(): Theme {
  if (typeof document === 'undefined') return 'dark';
  return document.documentElement.classList.contains('dark') ? 'dark' : 'light';
}

function readThemeIdentity(): string {
  if (typeof document === 'undefined') return 'dark';
  return document.documentElement.dataset.terminalTheme || readBaseTheme();
}

function subscribeToTheme(notify: () => void) {
  const observer = new MutationObserver(notify);
  observer.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-terminal-theme', 'class'],
  });
  return () => observer.disconnect();
}

export function useThemeIdentity(): string {
  return useSyncExternalStore(subscribeToTheme, readThemeIdentity, () => 'dark');
}

export function useTheme(): [Theme, () => void, boolean] {
  const shell = typeof window === 'undefined' ? undefined : (
    window as Window & { LSETerminalTheme?: { openPicker(): void } }
  ).LSETerminalTheme;
  useThemeIdentity();
  const [theme, setTheme] = useUserPref<Theme>('preferences.theme', readBaseTheme());

  useEffect(() => {
    // The shell owns the palette in the terminal. A chart can mount while
    // a preview is active and must leave the saved choice alone.
    if (shell) return;
    const root = document.documentElement;
    root.setAttribute('data-theme', theme);
    try { localStorage.setItem('lset-theme', theme); } catch { /* storage off */ }
    root.classList.toggle('dark', theme === 'dark');
    root.classList.toggle('light', theme === 'light');
    window.dispatchEvent(new CustomEvent('theme-change', { detail: theme }));
  }, [shell, theme]);

  useEffect(() => {
    if (shell) return;
    const handle = (e: Event) => {
      const next = (e as CustomEvent).detail as Theme;
      if ((next === 'dark' || next === 'light') && next !== theme) {
        setTheme(next);
      }
    };
    window.addEventListener('theme-change', handle);
    return () => window.removeEventListener('theme-change', handle);
  }, [shell, theme, setTheme]);

  const toggle = () => {
    if (shell) shell.openPicker();
    else setTheme(prev => (prev === 'dark' ? 'light' : 'dark'));
  };
  return [shell ? readBaseTheme() : theme, toggle, !!shell];
}
