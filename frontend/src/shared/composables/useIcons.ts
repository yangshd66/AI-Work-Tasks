import { inject, type InjectionKey } from 'vue'

/** Icon path table handed over by the legacy shell (same symbols the old markup used). */
export type IconTable = Record<string, string>
export const ICONS_KEY: InjectionKey<IconTable> = Symbol('aiw.icons')

/** Icons are provided once per Vue root (``app.provide(ICONS_KEY, icons)``); components inject them
 * instead of threading an ``icons`` prop through every level. */
export function useIcons(): IconTable {
  return inject(ICONS_KEY, {})
}
