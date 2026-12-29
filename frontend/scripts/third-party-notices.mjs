import { readFile, readdir, writeFile } from 'node:fs/promises'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
// This release bundles Vue/Pinia runtime dependencies. Include their license
// notices offline with the generated script, without copying proprietary UI code.
const lock = JSON.parse(await readFile(resolve(root, 'package-lock.json'), 'utf8'))
const sections = []
for (const [path, pkg] of Object.entries(lock.packages)) {
  if (!path.startsWith('node_modules/') || pkg.dev === true || pkg.link === true) continue
  const dir = resolve(root, path)
  let names
  try { names = (await readdir(dir)).filter(x => /^(LICENSE|COPYING|NOTICE)(\.|$)/i.test(x)).sort() } catch { continue }
  for (const filename of names) {
    sections.push(`${path} @ ${pkg.version || ''} — ${filename}\n${await readFile(resolve(dir, filename), 'utf8')}`)
  }
}
await writeFile(resolve(root, '../ai_work_tasks/web/aiw-frontend-licenses.txt'),
  'AI Work frontend runtime third-party notices\n\n' + sections.join('\n\n---\n\n'))
