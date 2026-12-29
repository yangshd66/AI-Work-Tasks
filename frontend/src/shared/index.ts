/* Shared building blocks for every Vue feature. Features import from here (or from the specific file
 * when they need a type) so the dependency direction stays: features → shared → api. */
export { useRequest } from './composables/useRequest'
export type { RequestOptions } from './composables/useRequest'
export { useConfirm } from './composables/useConfirm'
export type { ConfirmOptions, ConfirmStore } from './composables/useConfirm'
export { useIcons, ICONS_KEY } from './composables/useIcons'
export type { IconTable } from './composables/useIcons'
