// THE SAME FILE as apps/azaria/plugins/turn-undo/lib/store.js, below this line: an app carries its own copy, and test_changes.mjs holds the two together.
/**
 * What each turn of a conversation changed in files, kept on the disk: `$DSH_HOME/turn-undo/<conversation>/index.json`
 * and beside it, by their content, the copies of each file as it was before the turn and as the turn left it.
 *
 * One rule holds the undo: a file goes back only while it is exactly as the conversation left it. Whatever wrote to it
 * since — a person, another conversation on the same folder, a later turn of this one — is never written over.
 */
import { createHash, randomUUID } from 'node:crypto'
import { existsSync, readdirSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { chmod, mkdir, readFile, rename, rm, stat, writeFile } from 'node:fs/promises'
import path from 'node:path'

const ID = /^(?:session-)?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/
const BIG = 'big'                                                  // in a hash's place: too large to keep, so not known to be anything
const missing = (e) => e.code === 'ENOENT' || e.code === 'ENOTDIR'
/** Which writing of a file this is, at once and without reading it: another one, also of the same words, has another. */
export function markOf(file) { const s = statSync(file, { bigint: true, throwIfNoEntry: false }); return s ? `${s.ino}.${s.size}.${s.mtimeNs}.${s.ctimeNs}` : '' }

export class Changes {
  constructor({ home, maxFile = 2 << 20, maxTalk = 50 << 20, maxAll = 1 << 30, maxTurns = 100, days = 30, log = () => {} }) {
    Object.assign(this, { root: path.join(home, 'turn-undo'), maxFile, maxTalk, maxAll, maxTurns, days, log })
    this.queues = new Map()
    this.held = new Map()                                         // conversation → the bytes its copies take, since the last trim
  }

  dir(id) { if (!ID.test(id)) throw new Error(`not a conversation's id: ${id}`); return path.join(this.root, id) }
  read(id) {
    if (!ID.test(id)) return { v: 1, turns: [] }                    // another engine's conversation: nothing is kept of it
    try { const v = JSON.parse(readFileSync(path.join(this.dir(id), 'index.json'), 'utf8')); return Array.isArray(v?.turns) ? v : { v: 1, turns: [] } } catch (e) { if (!missing(e)) this.log(`${id}: ${e.message}`); return { v: 1, turns: [] } }
  }
  write(id, index) {
    const file = path.join(this.dir(id), 'index.json'), now = `${file}.new`
    writeFileSync(now, JSON.stringify(index), { mode: 0o600 }); renameSync(now, file)
  }

  /** One conversation's work, one step after another: helpers at work side by side write to the same record. */
  queue(id, step) {
    const run = (this.queues.get(id) ?? Promise.resolve()).then(step), quiet = run.catch(() => {})
    this.queues.set(id, quiet)
    quiet.then(() => { if (this.queues.get(id) === quiet) this.queues.delete(id) })
    return run
  }

  /** What is at this path now → {hash, mode}, hash null for nothing; `id`: keep a copy too. */
  async look(file, id) {
    let info
    try { info = await stat(file) } catch (e) { if (missing(e)) return { hash: null }; throw e }
    if (!info.isFile()) throw new Error(`not a file: ${file}`)
    const mode = info.mode & 0o7777
    if (info.size > this.maxFile) return { hash: BIG, mode }
    const bytes = await readFile(file), hash = createHash('sha256').update(bytes).digest('hex')
    if (id) {
      const blob = path.join(this.dir(id), hash)
      if (!existsSync(blob)) {
        // the oldest turns go when a turn ends (trim); inside one long turn this is what stops the copies
        const held = this.holds(id)
        if (held + bytes.length > 2 * this.maxTalk) return { hash: BIG, mode }
        this.held.set(id, held + bytes.length)
        const part = `${blob}.${randomUUID()}.new`
        await mkdir(this.dir(id), { recursive: true, mode: 0o700 }); await writeFile(part, bytes, { mode: 0o600 }); await rename(part, blob)
      }
    }
    return { hash, mode }
  }

  sizes(id) { return (existsSync(this.dir(id)) ? readdirSync(this.dir(id)) : []).filter((n) => n !== 'index.json').map((n) => [n, statSync(path.join(this.dir(id), n)).size]) }

  holds(id) { if (!this.held.has(id)) this.held.set(id, this.sizes(id).reduce((sum, [, size]) => sum + size, 0)); return this.held.get(id) }

  /** Just before a turn writes to a file. The first time in a turn is what an undo brings back. */
  before(id, turn, file) {
    return this.queue(id, async () => {
      let index = this.read(id), at = index.turns.find((t) => t.turn === turn)
      if (!at) index.turns.push(at = { turn, at: new Date().toISOString(), files: {} })
      if (this.holds(id) > this.maxTalk) {                         // the older turns make room for the one at work
        this.write(id, index); this.cut(id); index = this.read(id); at = index.turns.find((t) => t.turn === turn)
      }
      const now = await this.look(file, id)
      const had = Object.hasOwn(at.files, file) ? at.files[file] : null
      if (had && had.after === undefined && !had.undone) {         // a write that did not go through, or a helper's still going
        if (had.before === now.hash) return
        had.mixed = true
      } else if (!had || had.undone) at.files[file] = { before: now.hash, ...(now.mode === undefined ? {} : { mode: now.mode }) }
      else if (had.after !== now.hash) had.mixed = true            // something else wrote to it inside the turn: going back would lose that
      else return
      await mkdir(this.dir(id), { recursive: true, mode: 0o700 }); this.write(id, index)
    })
  }
  /** Just after the write went through; `mark`: the file as it was at that moment. Written again before its copy was
   *  taken: what is there is not known to be the conversation's. */
  after(id, turn, file, mark = markOf(file)) {
    return this.queue(id, async () => {
      const now = await this.look(file, id), index = this.read(id), entry = index.turns.find((t) => t.turn === turn)?.files[file]
      if (!entry) return
      if (markOf(file) !== mark) entry.mixed = true
      entry.after = now.hash
      if (now.mode !== undefined) entry.afterMode = now.mode
      this.write(id, index)
    })
  }

  /** What each turn changed, the newest first. `state`: done, undone, or why it cannot go back. */
  turns(id) {
    return this.read(id).turns.map((t) => ({ turn: t.turn, at: t.at, files: Object.entries(t.files).filter(([, f]) => f.after !== undefined && (f.after !== f.before || f.after === BIG)).map(([file, f]) => ({
      file, change: f.before === null ? 'added' : f.after === null ? 'deleted' : 'changed',
      state: f.undone ? 'undone' : f.before === BIG || f.after === BIG ? 'too-big' : f.mixed ? 'mixed' : 'done',
    })) })).filter((t) => t.files.length).reverse()
  }
  /** Both sides of one file in one turn, as paths of the copies (null: there was no file). */
  sides(id, turn, file) {
    const t = this.read(id).turns.find((x) => x.turn === turn), f = t && Object.hasOwn(t.files, file) ? t.files[file] : null
    if (!f || f.after === undefined) return null
    if (f.before === BIG || f.after === BIG) return { big: true }
    const at = (hash) => (hash === null ? null : path.join(this.dir(id), hash))
    return { before: at(f.before), after: at(f.after) }
  }

  /**
   * Take a turn's changes back (`redo`: bring them again). All of the files asked for, or none: one that cannot go
   * back stops the rest, so a change is never left half there. → {turn, files} or {turn, blocked: [{file, why}]}
   */
  back(id, { turn, files, redo = false } = {}) {
    return this.queue(id, async () => {
      const index = this.read(id), can = (f) => f.after !== undefined && (f.after !== f.before || f.after === BIG) && !!f.undone === redo
      // back from the last turn, and forward again from the one that was taken last
      const taken = (t) => Math.max(...Object.values(t.files).filter(can).map((f) => f.undone))
      const open = index.turns.filter((t) => Object.values(t.files).some(can))
      const at = turn === undefined ? (redo ? open.sort((a, b) => taken(b) - taken(a))[0] : open.at(-1)) : index.turns.find((t) => t.turn === turn)
      if (!at) return { turn: turn ?? null, files: [] }
      const asked = files ?? Object.keys(at.files).filter((file) => can(at.files[file])), blocked = [], plan = []
      for (const file of asked) {
        const f = Object.hasOwn(at.files, file) ? at.files[file] : null
        const [from, to, mode] = f ? (redo ? [f.before, f.after, f.afterMode] : [f.after, f.before, f.mode]) : []
        const why = !f || !can(f) ? 'not-changed' : from === BIG || to === BIG ? 'too-big' : f.mixed ? 'mixed'
          : (await this.look(file).catch(() => ({ hash: BIG }))).hash !== from ? 'changed-since' : to !== null && !existsSync(path.join(this.dir(id), to)) ? 'no-copy' : ''
        if (why) blocked.push({ file, why }); else plan.push({ file, f, from, to, mode })
      }
      if (blocked.length) return { turn: at.turn, files: [], blocked }
      const done = []
      try {
        for (const one of plan) {
          // asked again at the last moment: the check of a long list takes a while
          if ((await this.look(one.file).catch((e) => { throw Object.assign(e, { file: one.file }) })).hash !== one.from) throw Object.assign(new Error('changed'), { why: 'changed-since', file: one.file })
          done.push(one)
          try { await this.put(id, one.file, one.to, one.mode) } catch (e) { throw Object.assign(e, { file: one.file, fell: one }) }
        }
      } catch (e) {
        // what was already done returns, but not over somebody who wrote in the meantime; the one that fell may be half written
        for (const one of done.reverse()) {
          try {
            if (one !== e.fell && (await this.look(one.file)).hash !== one.to) this.log(`${one.file}: written by somebody else during an undo that stopped; left as it is`)
            else await this.put(id, one.file, one.from, redo ? one.f.mode : one.f.afterMode)
          } catch (x) { this.log(`${one.file}: ${x.message}`) }
        }
        return { turn: at.turn, files: [], blocked: [{ file: e.file ?? '', why: e.why ?? e.message }] }
      }
      const next = 1 + Math.max(0, ...index.turns.flatMap((t) => Object.values(t.files).map((f) => f.undone || 0)))
      for (const { f } of plan) if (redo) delete f.undone; else f.undone = next
      if (plan.length) this.write(id, index)
      return { turn: at.turn, files: plan.map((p) => p.file) }
    })
  }
  /** In place, so the file keeps its owner and its links. */
  async put(id, file, hash, mode) {
    if (hash === null) { await rm(file, { force: true }); return }
    const bytes = await readFile(path.join(this.dir(id), hash))
    await mkdir(path.dirname(file), { recursive: true }); await writeFile(file, bytes)
    if (mode !== undefined) await chmod(file, mode)
  }

  /** The oldest turns go when a conversation holds too much, and every copy no turn names. */
  trim(id) { return this.queue(id, () => this.cut(id)) }
  cut(id) {
      if (!existsSync(this.dir(id))) return
      const index = this.read(id), size = new Map(this.sizes(id))
      const named = () => new Set(index.turns.flatMap((t) => Object.values(t.files).flatMap((f) => [f.before, f.after])))
      const held = () => [...named()].reduce((sum, h) => sum + (size.get(h) ?? 0), 0)
      let cut = false
      while (index.turns.length > 1 && (index.turns.length > this.maxTurns || held() > this.maxTalk)) { index.turns.shift(); cut = true }
      if (cut) this.write(id, index)
      const kept = named()
      for (const n of size.keys()) if (!kept.has(n)) rmSync(path.join(this.dir(id), n), { force: true })
      this.held.delete(id)
  }
  /** What no one came back to: conversations past `days`, and the oldest while all of them hold too much. */
  sweep(now = Date.now()) {
    const all = (existsSync(this.root) ? readdirSync(this.root) : []).filter((id) => ID.test(id)).map((id) => {
      let at = 0, size = 0
      for (const n of readdirSync(this.dir(id))) { const s = statSync(path.join(this.dir(id), n)); size += s.size; at = Math.max(at, s.mtimeMs) }
      return { id, at, size }
    }).sort((a, b) => a.at - b.at)
    let held = all.reduce((sum, t) => sum + t.size, 0)
    for (const t of all) {
      if (this.queues.has(t.id) || (now - t.at < this.days * 86_400_000 && held <= this.maxAll)) continue
      rmSync(this.dir(t.id), { recursive: true, force: true }); this.held.delete(t.id); held -= t.size
    }
  }
}
