/** The local shell owns request transport and CSRF token. Feature clients own
 *  typed endpoint contracts; no feature reads global credentials or fetches
 *  directly from ZenTao. This boundary remains when the shell is migrated. */
export type WorkspaceTransport = (action: string, body?: Record<string, unknown>) => Promise<unknown>

export async function workspaceRequest<T>(
  transport: WorkspaceTransport,
  action: string,
  body: Record<string, unknown>,
  decode: (value: unknown) => T
): Promise<T> {
  return decode(await transport(action, body))
}
