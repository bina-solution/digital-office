import { strict as assert } from 'node:assert'
import { test } from 'node:test'

import { changeOf, fenceProposals } from '../lib/propose.js'

const CHANGES = [
  'git commit -m "x"', 'cd /workspace/office && git -C /workspace/office push', 'git --no-pager checkout -- a.py',
  './scripts/dc up -d azaria', './scripts/dc --profile x restart n8n', './dgo update azaria', 'dgo run', 'docker restart n8n',
  'docker compose up -d', 'docker volume rm x', 'rm -rf data/x', 'mv a b', 'cp /tmp/a apps/x/a', 'sed -i s/a/b/ f', "sed -Ei 's/a/b/' f",
  'perl -pi -e s/a/b/ f', 'echo hi > apps/x/app.json', 'echo hi >> .env', 'cat <<EOF > apps/a.md\nhello\nEOF', 'ls | tee out.txt',
  'chmod +x a.sh', 'FOO=1 timeout 60 git push origin x', 'bash -c "git push"', 'find . -name x | xargs rm', 'npm install left-pad',
  'kill 12', 'systemctl restart docker', 'dd if=/dev/zero of=disk.img', 'touch a', 'if true; then rm a; fi', 'echo $(git push)',
  // what the second reader got past the first version
  '/bin/rm -rf x', '! rm x', 'if rm x; then :; fi', 'sudo -u root rm x', 'sudo -E git push', 'nice rm x', 'nice -n 5 rm x', 'find . -delete',
  'find . -exec rm {} +', 'docker exec x rm -rf /data', 'ssh h "rm -rf x"', 'bash <<EOF\nrm -rf x\nEOF', 'echo "$(git push)"', 'git stash',
  'git branch -D x', 'git tag v1', 'docker-compose up -d', './scripts/dc pull', 'rm /tmp/../etc/x', 'cp -t /etc /tmp/a', 'sed --in-place=.bak s/a/b/ f',
  'ls >& f', 'ls &> f', './dgo n8n push', './dgo project-pln tasks delete DGO-1', 'echo `git push`', 'cat a.md <<EOF && rm b\nx\nEOF', '(cd apps && rm x)',
  'cat <<A > /tmp/x\nhi\nA\ngit push',
]
const READS = [
  'git log --oneline -5', 'git -C /x status --short', 'git diff HEAD~1', 'git stash list', 'git show HEAD:rm', './dgo status', './dgo run-gates',
  './dgo project-pln tasks new DGO "להריץ git push ואז rm -rf x"', "./dgo project-pln tasks comment DGO-1 'a > b && git commit'",
  './scripts/dc ps', './scripts/dc logs --tail 5 azaria', 'docker ps -a', 'docker logs n8n 2>&1 | tail -5', 'docker inspect a --format "{{.State}}"',
  'python3 scripts/refactor/run-gates.py > /tmp/gates.txt 2>&1', 'curl -s http://machine:8080/ 2>/dev/null', 'grep -rn "rm " apps', 'sed -n 1,5p f',
  'cp apps/a.json /tmp/a.json', 'mkdir -p /tmp/x && rm -rf /tmp/x', 'cat f | sort > "$TMPDIR/f"', "awk '$1 > 5' f", 'cat <<EOF\nrm -rf /\nEOF',
  './dgo raphael start', 'npm ls', 'systemctl status docker', 'test 1 -gt 0', 'node -e "const f = () => 1"',
  // what the second reader saw refused for nothing
  'docker compose ps', 'docker compose logs x', 'grep -n ">" x', '[[ $a > b ]] && echo yes', 'echo a \\> b', 'ls # a > b', 'ls # then; rm x',
  './scripts/dc logs up', 'git apply --check p', 'git clean -n', 'npm run ci', 'npm view x install', 'd=$(mktemp -d); ls > $d/x; rm -rf "$d"',
  'cd /tmp && rm -rf x', 'ls > "/tmp/a b"', 'docker exec x ls /data', 'ssh h uptime', 'git tag -l', 'git branch -a', 'find . -name x -exec grep y {} +',
  'ls 2>&1 >/dev/null', 'ls 2>&- | wc -l', 'cat <<< "rm x"', 'diff <(ls a) <(ls b)', 'echo $((1 > 0))', 'for f in a b; do cat $f; done', '',
]
const LONG = ['git' + ' --aa'.repeat(8000) + ' x', 'git -C'.repeat(1) + ' -C'.repeat(12000), 'docker' + ' --a'.repeat(10000), 'cat <<EOF\n' + '\n'.repeat(40000), 'service' + ' '.repeat(40000) + 'x',
  '<<EOF '.repeat(8000), 'dc' + ' '.repeat(40000), '"\\'.repeat(20000), '$('.repeat(20000), '`'.repeat(40001), '"$('.repeat(13000), '('.repeat(40000), '$(a '.repeat(5000) + ')'.repeat(5000)]

test('a long command is read in a moment', () => {
  // its own work, not the clock on the wall: on a machine at load 40 the first one waited 1.6 s for a processor (DGO-3360)
  for (const c of LONG) { const t = process.cpuUsage(); changeOf(c); const u = process.cpuUsage(t), ms = (u.user + u.system) / 1000; assert.ok(ms < 400, `${ms.toFixed()} ms: ${c.slice(0, 24)}`) }
})

test('a command that changes the office is seen as one', () => { for (const c of CHANGES) assert.notEqual(changeOf(c), '', c) })
test('reading, checking and writing a proposal down are not', () => { for (const c of READS) assert.equal(changeOf(c), '', c) })

function fence(values) {
  let pre
  const said = []
  fenceProposals({ on: (event, fn) => { assert.equal(event, 'tools/pre-execute'); pre = fn }, sessionProjections: { snapshot: () => { if (values instanceof Error) throw values; return { values } } } }, { warn: (m) => said.push(m) })
  const call = (name, args) => pre({ name, arguments: args, agent: { session: { id: 's' } } }, async () => ({ kind: 'allow' }))
  return { call, said }
}

test('in plan mode a write is refused and told to go into the plan', async () => {
  const { call } = fence({ plan: { active: true, pending: false }, agentPreset: 'azaria' })
  for (const [name, args] of [['edit', { file_path: '/workspace/office/a' }], ['write', { file_path: 'a' }], ['bash', { command: 'git push' }]]) {
    const got = await call(name, args)
    assert.equal(got.kind, 'deny')
    assert.match(got.reason, /exit_plan_mode/)
  }
  for (const [name, args] of [['read', { file_path: 'a' }], ['write', { file_path: '/tmp/a' }], ['bash', { command: 'git log' }], ['exit_plan_mode', { plan: '# x' }]]) assert.equal((await call(name, args)).kind, 'allow', name)
})

test('Raphael proposes, whatever the mode', async () => {
  const { call, said } = fence({ plan: { active: false, pending: false }, agentPreset: 'raphael' })
  assert.match((await call('bash', { command: './dgo update azaria' })).reason, /Azaria carries it out/)
  assert.equal(said.length, 1)
  assert.equal((await call('bash', { command: './dgo status' })).kind, 'allow')
  assert.equal((await call('mcp', { action: 'call', server: 's', tool: 't' })).kind, 'deny')
  for (const action of ['list', 'tools']) assert.equal((await call('mcp', { action, server: 's' })).kind, 'allow')
})

test('a helper is held as the one who opened it', async () => {
  let pre
  const parent = { id: 'p' }, child = { id: 'c', header: { origin: 'subagent', parentSession: 'p' } }
  fenceProposals({
    on: (_, fn) => { pre = fn },
    agents: { get: (id) => (id === 'p' ? { session: parent } : undefined) },
    sessionProjections: { snapshot: (s) => ({ values: { plan: { active: s === parent }, agentPreset: 'azaria' } }) },
  })
  const got = await pre({ name: 'bash', arguments: { command: 'git push' }, agent: { session: child } }, async () => ({ kind: 'allow' }))
  assert.equal(got.kind, 'deny')
  assert.doesNotMatch(got.reason, /exit_plan_mode/, 'the plan is presented by the one in plan mode')
})

test('Azaria out of plan mode is held by nothing, and a mode that cannot be read stops no work', async () => {
  assert.equal((await fence({ plan: { active: false }, agentPreset: 'azaria' }).call('bash', { command: 'git push' })).kind, 'allow')
  const { call, said } = fence(new Error('gone'))
  assert.equal((await call('edit', { file_path: 'a' })).kind, 'allow')
  assert.match(said[0], /gone/)
})
