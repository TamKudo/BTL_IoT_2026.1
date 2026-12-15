import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const css = readFileSync(new URL('./design-system.css', import.meta.url), 'utf8');
const palettes = [...css.matchAll(/:root(?:\[data-theme='dark'\])?\s*\{([^}]+)\}/g)]
  .map((match) => Object.fromEntries([...match[1].matchAll(/--([\w-]+):\s*(#[\da-f]{6})/gi)].map((entry) => [entry[1], entry[2]])));
function luminance(hex) {
  const [r, g, b] = hex.slice(1).match(/../g).map((part) => {
    const v = parseInt(part, 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
describe.each(palettes.map((palette, index) => [index === 0 ? 'light' : 'dark', palette]))('%s contrast', (_, palette) => {
  it.each([
    ['text', 'background'], ['text', 'surface'], ['muted', 'surface'], ['muted', 'surface-muted'],
    ['primary', 'primary-bg'], ['on-primary', 'primary'], ['success', 'success-bg'],
    ['warning', 'warning-bg'], ['danger', 'danger-bg'],
  ])('%s on %s has readable normal text', (fg, bg) => {
    const a = luminance(palette[fg]);
    const b = luminance(palette[bg]);
    expect((Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)).toBeGreaterThanOrEqual(4.5);
  });
});
