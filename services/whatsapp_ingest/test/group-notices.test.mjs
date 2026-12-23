import assert from 'node:assert/strict'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { test } from 'node:test'

import { GroupNotices, groupDirectory } from '../src/group-notices.mjs'
import { guardSocket } from '../src/never-reply.mjs'

const BRUNO = '5491100000001@s.whatsapp.net', GROUP = '120363000000000001@g.us'
const groups = [
  { id: 'c@g.us', subject: 'Nienfos', status: 'community', active: true },
  { id: GROUP, subject: 'Nienfos · Vivero', status: 'matched', project: 'vivero', active: true },
]
const projects = [{ slug: 'vivero', name: 'Vivero Las Acacias', identifiers: ['vivero', 'vivero las acacias'] }]
const post = (extra = {}) => ({ id: 'aviso:m1', group_id: GROUP, subject: 'Nienfos · Vivero', text: 'Hola! Queda confirmada la reunión', expires_at: Date.now() + 600e3, ...extra })

async function world(fn, { posts = [], metadata, send, ...options } = {}) {
  const dataDir = await mkdtemp(path.join(os.tmpdir(), 'group-notices-'))
  const w = { dataDir, inGroup: [], told: [], bodies: [], queue: [...posts], relay: [], down: false, connected: true, open: [] }
  const make = () => {
    const socket = { user: { id: '5491155550000:3@s.whatsapp.net', lid: '99:3@lid' },
      groupMetadata: metadata || (async () => ({ participants: [{ id: '99@lid' }, { id: '5491100000001@s.whatsapp.net' }] })),
      sendMessage: send ? (...args) => send(w, ...args) : async (jid, content) => { w.inGroup.push([jid, content.text]); return { key: { id: `id${w.inGroup.length}` } } } }
    let notices
    guardSocket(socket, { isAllowedGroup: () => false, permit: (method, jid, args) => notices.consumePermit(method, jid, args) })
    notices = new GroupNotices({ url: 'https://wa.test/', token: 'secreto', dataDir, registryFile: path.join(dataDir, 'registry.json'), rejectWaitMs: 5,
      getSocket: () => (w.connected ? socket : null), getState: () => ({ groups: w.groups || groups, projects }), coreJids: () => [BRUNO],
      notify: async (_s, jid, text) => { w.told.push([jid, text]) }, onOpenQuestions: (ids) => { w.open = ids },
      fetchImpl: async (url, init) => { if (w.down) throw new Error('offline'); assert.equal(init.headers.authorization, 'Bearer secreto'); const body = JSON.parse(init.body); w.bodies.push(body); const out = body.connected ? w.queue.splice(0) : []; const relay = w.relay.splice(0); return { ok: true, json: async () => ({ posts: out, open_questions: ['q1'], relay }) } }, ...options })
    return Object.assign(w, { notices, socket })
  }
  w.restart = make; make()
  try { await fn(w) } finally { await rm(dataDir, { recursive: true, force: true }) }
}
const results = (w) => w.bodies.flatMap((b) => b.results || [])

test('publishes the approved text once in its group, reports it at once and leaves the guard closed', async () => {
  await world(async (w) => {
    assert.deepEqual(await w.notices.sync(), { published: 1, reported: 0 })
    assert.deepEqual(w.inGroup, [[GROUP, 'Hola! Queda confirmada la reunión']])
    assert.deepEqual(results(w), [{ id: 'aviso:m1', status: 'enviado' }])
    await assert.rejects(w.socket.sendMessage(GROUP, { text: 'otra cosa' }), /never replies/)
    w.queue = [post()]; await w.notices.sync(); w.restart(); w.queue = [post()]; await w.notices.sync()
    assert.equal(w.inGroup.length, 1, 'the same notice never goes out twice, not even after a restart')
    assert.deepEqual(w.notices.messageFor('id1'), { extendedTextMessage: { text: 'Hola! Queda confirmada la reunión' } })
    assert.equal(w.notices.messageFor('otro'), undefined)
    assert.deepEqual(w.open, ['q1'])
  }, { posts: [post()] })
})

test('tells the groups it is in, never the members; an unread list is not reported as empty', async () => {
  await world(async (w) => {
    await writeFile(path.join(w.dataDir, 'registry.json'), JSON.stringify({ groups: { 'x@g.us': { group_id: 'x@g.us', subject: 'Viejo', active: false }, [GROUP]: { group_id: GROUP, active: false } } }))
    await w.notices.sync()
    assert.deepEqual(w.bodies[0], { v: 1, connected: true, phone: '5491155550000', results: [], groups: [
      { id: GROUP, subject: 'Nienfos · Vivero', active: true, keys: ['vivero', 'Vivero Las Acacias', 'vivero las acacias'] },
      { id: 'x@g.us', subject: 'Viejo', active: false, keys: [] }] })
    w.groups = []; await w.notices.sync(); assert.deepEqual([w.bodies.at(-1).connected, w.bodies.at(-1).groups], [false, undefined])
    w.connected = false; await w.notices.sync(); assert.equal(w.bodies.at(-1).connected, false)
  })
  assert.deepEqual(groupDirectory({ groups: [groups[0]] }), [])
})

test('late, out of the group or impossible to check: nothing is written and it says why', async () => {
  for (const [options, expected] of [
    [{ posts: [post({ expires_at: Date.now() - 1 })] }, { status: 'vencido', error: 'listener_late' }],
    [{ posts: [post()], metadata: async () => { throw Object.assign(new Error('forbidden'), { data: 403 }) } }, { status: 'fallido', error: 'not_in_group' }],
    [{ posts: [post()], metadata: async () => ({ participants: [{ id: '1@lid' }] }) }, { status: 'fallido', error: 'not_in_group' }],
    [{ posts: [post()], metadata: async () => { throw new Error('timeout') } }, { status: 'fallido', error: 'group_unavailable' }],
  ]) await world(async (w) => { await w.notices.sync(); assert.deepEqual(w.inGroup, []); assert.deepEqual(results(w), [{ id: 'aviso:m1', ...expected }]) }, options)
})

test('a send without a clear answer is uncertain and never repeated; one WhatsApp rejects is a failure', async () => {
  await world(async (w) => {
    await w.notices.sync(); assert.deepEqual(results(w), [{ id: 'aviso:m1', status: 'incierto', error: 'send_error' }])
    w.queue = [post()]; await w.notices.sync(); assert.equal(w.inGroup.length, 1)
  }, { posts: [post()], send: async (w, jid, content) => { w.inGroup.push([jid, content.text]); throw new Error('Connection Closed') } })
  await world(async (w) => { await w.notices.sync(); assert.equal(results(w)[0].error, 'send_error') }, { posts: [post()], sendTimeoutMs: 5, send: () => new Promise(() => {}) })
  await world(async (w) => { await w.notices.sync(); assert.deepEqual(results(w), [{ id: 'aviso:m1', status: 'fallido', error: 'send_rejected' }]) },
    { posts: [post()], rejectWaitMs: 200, send: async (w) => { setTimeout(() => w.notices.noteUpdates([{ key: { fromMe: true, id: 'z' }, update: { status: 0 } }]), 20); return { key: { id: 'z' } } } })
})

test('turned off in the middle of a send: it comes back as uncertain, without sending again', async () => {
  await world(async (w) => {
    await writeFile(path.join(w.dataDir, 'group-notices.json'), JSON.stringify({ 'aviso:m1': { status: 'enviando', at: Date.now(), group_id: GROUP, text: 'x', reported: false } }))
    await w.notices.sync()
    assert.deepEqual(results(w), [{ id: 'aviso:m1', status: 'incierto', error: 'restarted' }]); assert.deepEqual(w.inGroup, [])
  }, { posts: [post()] })
})

test('without internet the result waits and is reported later, once', async () => {
  await world(async (w) => {
    const original = w.notices.fetch; let n = 0
    w.notices.fetch = (...args) => { n += 1; if (n === 2) throw new Error('offline'); return original(...args) }
    await w.notices.sync(); assert.deepEqual(results(w), [])
    assert.equal(JSON.parse(await readFile(path.join(w.dataDir, 'group-notices.json'), 'utf8'))['aviso:m1'].reported, false)
    await w.notices.sync(); await w.notices.sync()
    assert.deepEqual(results(w), [{ id: 'aviso:m1', status: 'enviado' }])
    w.down = true; await assert.rejects(w.notices.sync()); w.down = false; await w.notices.sync()
  }, { posts: [post()] })
})

test('messages for Bruno go only to the team; off without configuration', async () => {
  await world(async (w) => {
    w.relay = [{ phone: '5491100000001', text: 'No pude publicar' }, { phone: '5491199999999', text: 'ajeno' }]
    await w.notices.sync(); assert.deepEqual(w.told, [[BRUNO, 'No pude publicar']])
    w.notices.token = ''; assert.deepEqual(await w.notices.sync(), { skipped: true })
  })
})
