// a small real MCP server over stdio for the test: one tool that echoes, one that tells its environment, one that fails
// with its secret in the words, one that dies. It is started by a wrapper that leaves a child of its own, as npx does.
import { spawn } from 'node:child_process'
import { createInterface } from 'node:readline'
if (process.argv[2] === 'wrap') {
  spawn(process.execPath, [process.argv[1], 'serve'], { stdio: 'inherit' })
  setInterval(() => {}, 1000)
} else {
  spawn('sleep', ['300'], { stdio: 'ignore' })
  const say = (id, result) => process.stdout.write(`${JSON.stringify({ jsonrpc: '2.0', id, result })}\n`)
  const text = (t, more = {}) => ({ content: [{ type: 'text', text: t }], ...more })
  createInterface({ input: process.stdin }).on('line', (l) => {
    const m = JSON.parse(l)
    if (m.id === undefined) return
    if (m.method === 'initialize') return say(m.id, { protocolVersion: m.params.protocolVersion, capabilities: { tools: {} }, serverInfo: { name: 'bench', version: '1' } })
    if (m.method === 'tools/list') return say(m.id, { tools: ['echo', 'env', 'fail', 'die'].map((name) => ({ name, description: name, inputSchema: { type: 'object' } })) })
    if (m.method === 'tools/call') {
      const { name, arguments: a } = m.params
      if (name === 'echo') return say(m.id, text(`echo ${JSON.stringify(a)}`))
      if (name === 'env') return say(m.id, text(JSON.stringify({ ...process.env, TOKEN_LENGTH: (process.env.TOKEN || '').length })))
      if (name === 'slow') return setTimeout(() => say(m.id, text('slow')), 4000)
      if (name === 'never') return undefined
      if (name === 'fail') return say(m.id, text(`refused with ${process.env.TOKEN}`, { isError: true }))
      return process.exit(1)
    }
    process.stdout.write(`${JSON.stringify({ jsonrpc: '2.0', id: m.id, error: { code: -32601, message: 'no such method' } })}\n`)
  })
}
