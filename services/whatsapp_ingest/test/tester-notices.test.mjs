import assert from 'node:assert/strict'
import { mkdtemp, readFile, stat } from 'node:fs/promises'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import test from 'node:test'

import { handleTesters } from '../src/admin-server.mjs'
import { guardSocket } from '../src/never-reply.mjs'
import { NEVER, TesterNotices, noticeText } from '../src/tester-notices.mjs'

const OWNER = '5490000000001', OTHER = '5490000000002'
const APP = { package: 'com.nienfos.peloteo', name: 'Peloteo' }
const silent = { info() {}, warn() {}, error() {} }

async function setup({ ack = 'enviado', dataDir, exists = true, connected = true, throws = false } = {}) {
  const dir = dataDir || await mkdtemp(path.join(os.tmpdir(), 'testers-'))
  const sent = [], logs = []
  let clock = 1_000_000_000_000
  let notices
  const socket = {
    onWhatsApp: async (jid) => (exists ? [{ exists: true, jid }] : []),
    sendMessage: async (jid, content, options) => {
      sent.push({ jid, text: content.text, id: options?.messageId })
      if (throws) throw new Error('Connection Closed')
      if (ack) queueMicrotask(() => (ack === 'fallido' ? notices.noteUpdates([{ key: { id: options.messageId, fromMe: true }, update: { status: 0 } }]) : notices.noteAck(options.messageId)))
      return { key: { id: options?.messageId } }
    },
  }
  notices = new TesterNotices({ dataDir: dir, owner: `${OWNER}@s.whatsapp.net`, guideBase: 'https://guia.test/', getSocket: () => (connected ? socket : null), ackWaitMs: 30, now: () => clock,
    logger: { info: (...a) => logs.push(a), warn: (...a) => logs.push(a) } })
  guardSocket(socket, { isAllowedGroup: () => false, isTeamPerson: () => false, permit: (...a) => notices.consumePermit(...a), logger: silent })
  return { notices, sent, socket, dir, logs, pass: (ms = 60_000) => { clock += ms } }
}
const ask = (over = {}) => ({ id: 'entrega-0001', phone: OWNER, app: APP, ...over })

test('arranca en sólo Bruno y rechaza a cualquier otro', async () => {
  const { notices, sent } = await setup()
  assert.equal((await notices.status()).mode, 'bruno')
  assert.deepEqual(await notices.send(ask({ phone: OTHER })), { error: 'only_bruno' })
  assert.equal(sent.length, 0)
  assert.equal((await notices.send(ask())).status, 'enviado')
  assert.equal(sent[0].jid, `${OWNER}@s.whatsapp.net`)
})

test('en modo todos sale a cada persona por separado; la prueba sigue siendo sólo para Bruno', async () => {
  const { notices, sent, pass } = await setup()
  await notices.setMode('todos')
  assert.equal((await notices.send(ask({ phone: OTHER }))).status, 'enviado')
  pass()
  assert.equal((await notices.send(ask({ id: 'entrega-0002', phone: '5490000000003' }))).status, 'enviado')
  pass()
  assert.deepEqual(await notices.send(ask({ id: 'entrega-0003', phone: OTHER, test: true })), { error: 'only_bruno' })
  assert.deepEqual(sent.map((s) => s.jid.split('@')[0]), [OTHER, '5490000000003'])
  assert.deepEqual(await notices.setMode('cualquiera'), { error: 'invalid_mode' })
})

test('repetir, reiniciar o pedirlo con otro id no lo manda dos veces', async () => {
  const one = await setup()
  await one.notices.send(ask()); one.pass()
  assert.equal((await one.notices.send(ask())).repeated, true)
  const two = await setup({ dataDir: one.dir }); two.pass(120_000)
  assert.equal((await two.notices.send(ask())).repeated, true)
  assert.equal((await two.notices.send(ask({ id: 'entrega-9999' }))).repeated, true)
  assert.equal(one.sent.length + two.sent.length, 1)
})

test('sin confirmación queda incierto; reintentar usa el mismo id de mensaje', async () => {
  const { notices, sent, pass } = await setup({ ack: null })
  assert.equal((await notices.send(ask())).status, 'incierto')
  pass()
  assert.equal((await notices.send(ask())).status, 'incierto')
  assert.equal(sent.length, 1)
  await notices.send(ask({ retry: true }))
  assert.equal(sent.length, 2)
  assert.equal(sent[0].id, sent[1].id)
  notices.noteUpdates([{ key: { id: sent[0].id, fromMe: true }, update: { status: 3 } }])
  assert.equal((await notices.status(['entrega-0001'])).sent['entrega-0001'].status, 'entregado')
  assert.equal(notices.messageFor(sent[0].id).extendedTextMessage.text, sent[0].text)
})

test('apagarse en el medio deja incierto, no lo repite solo', async () => {
  const one = await setup({ ack: null })
  const sending = one.notices.send(ask())
  while (!one.sent.length) await new Promise((r) => setTimeout(r, 2))
  const two = await setup({ dataDir: one.dir })
  assert.equal((await two.notices.status(['entrega-0001'])).sent['entrega-0001'].status, 'incierto')
  assert.equal(two.sent.length, 0)
  await sending
})

test('un error al mandar es incierto; un rechazo o un número sin WhatsApp es un fallo', async () => {
  assert.equal((await (await setup({ throws: true })).notices.send(ask())).status, 'incierto')
  assert.equal((await (await setup({ ack: 'fallido' })).notices.send(ask())).status, 'fallido')
  const none = await setup({ exists: false })
  await none.notices.setMode('todos')
  const r = await none.notices.send(ask({ phone: OTHER }))
  assert.deepEqual([r.status, r.error, none.sent.length], ['fallido', 'no_whatsapp', 0])
})

test('Polo, RD, SEA y las versiones de prueba interna nunca salen', async () => {
  const { notices, sent } = await setup()
  for (const id of NEVER) assert.deepEqual(await notices.send(ask({ app: { package: id, name: 'X' } })), { error: 'app_already_told' })
  for (const id of ['com.nienfos.peloteo.dev', 'com.nienfos.peloteo.qa', 'com.nienfos.dev', 'com.otra.app']) assert.deepEqual(await notices.send(ask({ app: { package: id, name: 'X' } })), { error: 'invalid_app' })
  assert.equal(sent.length, 0)
})

test('no hay forma de colar otro texto, enlaces o datos', async () => {
  const { notices, sent } = await setup()
  assert.deepEqual(await notices.send(ask({ app: { ...APP, name: 'Peloteo https://malo.test' } })), { error: 'invalid_name' })
  assert.deepEqual(await notices.send(ask({ app: { ...APP, name: 'a\nb' } })), { error: 'invalid_name' })
  assert.deepEqual(await notices.send(ask({ hint: 'mirá esto (http)' })), { error: 'invalid_hint' })
  await notices.send(ask({ text: 'otra cosa' }))
  assert.equal(sent[0].text, noticeText({ ...APP, guideBase: 'https://guia.test' }))
})

test('pausa entre mensajes y sin conexión no se anota nada', async () => {
  const { notices, pass } = await setup()
  await notices.setMode('todos')
  await notices.send(ask())
  assert.deepEqual(await notices.send(ask({ id: 'entrega-0002', phone: OTHER })), { error: 'too_soon' })
  pass()
  assert.equal((await notices.send(ask({ id: 'entrega-0002', phone: OTHER }))).status, 'enviado')
  const off = await setup({ connected: false })
  assert.deepEqual(await off.notices.send(ask()), { error: 'not_connected' })
  assert.deepEqual((await off.notices.status(['entrega-0001'])).sent, {})
})

test('la guardia no deja escribirle a nadie de afuera sin el permiso exacto', async () => {
  const { notices, socket, sent } = await setup()
  await assert.rejects(socket.sendMessage(`${OTHER}@s.whatsapp.net`, { text: 'hola' }), { name: 'ClientGroupReplyBlocked' })
  await assert.rejects(socket.sendMessage('123@lid', { text: 'hola' }), { name: 'ClientGroupReplyBlocked' })
  notices.permit = { jid: `${OTHER}@s.whatsapp.net`, text: 'a', id: '3EB0' }
  await assert.rejects(socket.sendMessage(`${OTHER}@s.whatsapp.net`, { text: 'b' }, { messageId: '3EB0' }))
  await socket.sendMessage(`${OTHER}@s.whatsapp.net`, { text: 'a' }, { messageId: '3EB0' })
  await assert.rejects(socket.sendMessage(`${OTHER}@s.whatsapp.net`, { text: 'a' }, { messageId: '3EB0' }))
  assert.equal(sent.length, 1)
})

test('el archivo es privado y el registro no lleva celulares ni textos', async () => {
  const { notices, dir, logs } = await setup()
  await notices.send(ask())
  const file = path.join(dir, 'tester-notices.json')
  assert.equal((await stat(file)).mode & 0o777, 0o600)
  assert.match(await readFile(file, 'utf8'), /Peloteo/)
  assert.doesNotMatch(JSON.stringify(logs), new RegExp(`${OWNER}|Hola`))
})

test('la prueba dice que es prueba y no inventa un enlace', () => {
  const text = noticeText({ ...APP, guideBase: 'https://guia.test', test: true, available: false })
  assert.match(text, /PRUEBA/); assert.match(text, /todavía no existe/); assert.doesNotMatch(text, /play\.google/)
})

test('la dirección local pide la clave', async () => {
  const { notices } = await setup()
  const outbound = { enabled: true, authorized: (key) => key === 'clave' }
  const server = http.createServer((q, s) => { const url = new URL(q.url, 'http://x'); handleTesters(q, s, url.pathname, url, { outbound, testerNotices: notices, logger: silent }) })
  await new Promise((r) => server.listen(0, '127.0.0.1', r))
  const base = `http://127.0.0.1:${server.address().port}`
  assert.equal((await fetch(`${base}/api/testers`)).status, 401)
  const headers = { 'x-outbound-key': 'clave' }
  const post = (p, b) => fetch(base + p, { method: 'POST', headers, body: JSON.stringify(b) })
  assert.equal((await post('/api/testers/enviar', ask({ phone: OTHER }))).status, 422)
  assert.equal((await (await post('/api/testers/enviar', ask())).json()).status, 'enviado')
  assert.equal((await (await fetch(`${base}/api/testers?id=entrega-0001`, { headers })).json()).sent['entrega-0001'].status, 'enviado')
  assert.equal((await post('/api/testers/otra', {})).status, 404)
  server.close()
})
