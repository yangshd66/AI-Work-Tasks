/* Minimal typing for the ``jsdom`` package (untyped; already a devDependency for the vitest
 * environment). Only the surface the legacy-shell regression test uses is declared. */
declare module 'jsdom' {
  export class JSDOM {
    constructor(html?: string, options?: { url?: string; runScripts?: 'outside-only' | 'dangerously'; pretendToBeVisual?: boolean })
    window: Window & typeof globalThis & { close: () => void; eval: (code: string) => unknown }
  }
}
