import { describe, expect, it } from 'vitest'
import { blocksOf, effectiveRepos, productRows, repoLabel, subRows, taskRepo, type RepoProfile } from './repos'

/* Product → sub project → task repository resolution. Products own the blocks; sub projects only pick
 * branches (plus repositories only they ship); tasks pick repo_index / branch. Matching is by id /
 * GitLab path / position, never by name. */

const product: RepoProfile = {
  id: 'p1', project: 'Gridview',
  repositories: [
    { id: 'fe', name: 'gridview-web', side: 'frontend', path: 'group/gridview-web', local_path: '/code/gridview-web', branch: 'main' },
    { id: 'be1', name: 'gridview-api', side: 'backend', path: 'group/gridview-api', local_path: '/code/gridview-api', branch: 'master' },
    { id: 'be2', name: 'gridview-job', side: 'backend', path: 'group/gridview-job', local_path: '/code/gridview-job', branch: 'master' },
    { id: 'ph', name: '占位', side: 'backend' }               // placeholder: skipped
  ]
}
const sub: RepoProfile = {
  id: 'n1', parent_id: 'p1', project: '节点 A',
  repositories: [
    { path: 'group/gridview-job', side: 'backend', branch: 'release/2.1' },   // branch override, matched by path
    { name: 'node-only-svc', side: 'backend', path: 'group/node-only', local_path: '/code/node-only' }  // extra repo only this node ships
  ]
}
const otherSub: RepoProfile = { id: 'n2', parent_id: 'p1', project: '节点 B' }
const profiles: RepoProfile[] = [product, sub, otherSub]
const legacy: RepoProfile = { id: 'l1', project: 'Legacy', local_path: '/code/legacy', gitlab: 'https://git/x/legacy', backend: { repos: [{ name: 'legacy-api', local_path: '/code/legacy-api', branch: 'dev' }] } }
const legacySub: RepoProfile = { id: 'l2', parent_id: 'l1', project: 'Legacy node', backend: { repos: [{ branch: 'feature/x' }] } }

describe('repository blocks per side', () => {
  it('reads blocks of one side and skips placeholders; falls back to the legacy flat shapes', () => {
    expect(blocksOf(product, 'frontend').map(r => r.id)).toEqual(['fe'])
    expect(blocksOf(product, 'backend').map(r => r.id)).toEqual(['be1', 'be2'])
    expect(blocksOf(legacy, 'frontend').map(r => r.local_path)).toEqual(['/code/legacy'])
    expect(blocksOf(legacy, 'backend').map(r => r.name)).toEqual(['legacy-api'])
    expect(blocksOf(null, 'frontend')).toEqual([])
  })
})

describe('product → sub project', () => {
  it('a product lists its own blocks for each side', () => {
    expect(productRows(product, profiles, 'backend').map(r => r.id)).toEqual(['be1', 'be2'])
  })
  it('a sub project inherits the product rows and overrides branches by GitLab path, not by name or position', () => {
    const rows = subRows(sub, profiles, 'backend')
    expect(rows.map(r => r.base.id)).toEqual(['be1', 'be2'])
    expect(rows.map(r => r.branch)).toEqual(['master', 'release/2.1'])   // be2 overridden through path match
  })
  it('a sub project without overrides keeps the product branches', () => {
    expect(subRows(otherSub, profiles, 'backend').map(r => r.branch)).toEqual(['master', 'master'])
  })
  it('the legacy shape pairs a sub project row by position', () => {
    expect(subRows(legacySub, [legacy, legacySub], 'backend').map(r => r.branch)).toEqual(['feature/x'])
  })
})

describe('effective repositories for a task', () => {
  it('lists inherited rows first, then repositories only the sub project ships', () => {
    const rows = effectiveRepos(sub, profiles, 'backend')
    expect(rows.map(r => r.name)).toEqual(['gridview-api', 'gridview-job', 'node-only-svc'])
    // Origin says who owns the row: the product for inherited ones (a branch override on be2 does not
    // make it the sub project's own), the sub project only for what it registered itself.
    expect(rows.map(r => r.origin)).toEqual(['product', 'product', 'sub'])
    expect(rows[1]!.branch).toBe('release/2.1')
    expect(rows[2]!.local_path).toBe('/code/node-only')
  })
  it('a product task sees product rows with their own branches', () => {
    const rows = effectiveRepos(product, profiles, 'frontend')
    expect(rows).toEqual([{ id: 'fe', name: 'gridview-web', side: 'frontend', path: 'group/gridview-web', local_path: '/code/gridview-web', branch: 'main', origin: 'product' }])
  })
  it('a task picks by repo_index and may override the branch without touching the project', () => {
    expect(taskRepo(sub, profiles, 'backend')!.name).toBe('gridview-api')
    expect(taskRepo(sub, profiles, 'backend', { repo_index: 1 })!.branch).toBe('release/2.1')
    const own = taskRepo(sub, profiles, 'backend', { repo_index: 1, branch: 'hotfix/login' })!
    expect(own.branch).toBe('hotfix/login')
    expect(own.origin).toBe('task')
    expect(subRows(sub, profiles, 'backend')[1]!.branch).toBe('release/2.1')   // unchanged
    expect(taskRepo(sub, profiles, 'backend', { repo_index: 99 })!.name).toBe('gridview-api')   // out of range → first row
    const backendOnly: RepoProfile = { id: 'b1', project: 'API only', repositories: [{ name: 'api', side: 'backend', local_path: '/code/api' }] }
    expect(taskRepo(backendOnly, [backendOnly], 'frontend', {})).toBeNull()                     // nothing to pick on that side
  })
  it('a product with several frontend repositories: repo_index picks that row on the frontend side, inherited by sub projects', () => {
    const multi: RepoProfile = {
      id: 'm1', project: 'Multi',
      repositories: [
        { id: 'web', name: '主站', side: 'frontend', path: 'group/web', local_path: '/code/web', branch: 'main' },
        { id: 'screen', name: '大屏', side: 'frontend', path: 'group/screen', local_path: '/code/screen', branch: 'develop' },
        { id: 'ph', name: '占位', side: 'frontend' },                   // placeholder: skipped, does not shift the index
        { id: 'api', name: 'api', side: 'backend', path: 'group/api', local_path: '/code/api', branch: 'master' }
      ]
    }
    const node: RepoProfile = { id: 'm2', parent_id: 'm1', project: 'Multi node' }   // no configuration of its own
    const list = [multi, node]
    expect(effectiveRepos(multi, list, 'frontend').map(r => r.id)).toEqual(['web', 'screen'])
    expect(taskRepo(node, list, 'frontend')!.id).toBe('web')                        // default: first frontend row
    expect(taskRepo(node, list, 'frontend', { repo_index: 1 })!.id).toBe('screen')   // second frontend row, never the backend one
    expect(taskRepo(node, list, 'frontend', { repo_index: '1' })!.local_path).toBe('/code/screen')
    expect(taskRepo(node, list, 'frontend', { repo_index: 7 })!.id).toBe('web')      // out of range → first, not another side
    expect(taskRepo(node, list, 'backend', { repo_index: 1 })!.id).toBe('api')       // backend index out of range → first backend row, same rule
    // Branch on the task row overrides only that row; the product blocks stay untouched.
    expect(taskRepo(node, list, 'frontend', { repo_index: 1, branch: 'hotfix/screen' })).toMatchObject({ id: 'screen', branch: 'hotfix/screen', origin: 'task' })
    expect(multi.repositories![1]!.branch).toBe('develop')
  })
  it('labels a row by name, else checkout folder, else 仓库 N', () => {
    expect(repoLabel({ name: 'a' }, 2)).toBe('a')
    expect(repoLabel({ local_path: '/code/x/foo' }, 0)).toBe('foo')
    expect(repoLabel({}, 1)).toBe('仓库 2')
  })
})
