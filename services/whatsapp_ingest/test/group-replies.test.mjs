import assert from 'node:assert/strict'
import { createCipheriv, createHash, createHmac, randomBytes } from 'node:crypto'
import { mkdtemp, rm } from 'node:fs/promises'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { test } from 'node:test'
import { proto } from '@whiskeysockets/baileys'

import { handleReplies } from '../src/admin-server.mjs'
import { GroupNotices } from '../src/group-notices.mjs'
import { GroupReplies } from '../src/group-replies.mjs'
import { guardSocket } from '../src/never-reply.mjs'

const BRUNO = '5491100000001@s.whatsapp.net', ME = '5491155550000@s.whatsapp.net', GROUP = '120363000000000001@g.us'
const TEXT = 'Hola Ana, ya podés entrar a la lista de precios.\n\nCualquier cosa avisame.'

function vote(poll, label, secret, voter = BRUNO) {
  const first = createHmac('sha256', Buffer.alloc(32)).update(secret).digest()
  const key = createHmac('sha256', first).update(Buffer.concat([poll, ME, voter, 'Poll Vote'].map((v) => Buffer.from(v)).concat(Buffer.from([1])))).digest()
  const encIv = randomBytes(12), cipher = createCipheriv('aes-256-gcm', key, encIv)
  cipher.setAAD(Buffer.from(`${poll}\0${voter}`))
  const body = proto.Message.PollVoteMessage.encode({ selectedOptions: [createHash('sha256').update(label).digest()] }).finish()
  return { key: { id: `vote-${poll}-${label}`, remoteJid: voter, fromMe: false }, message: { pollUpdateMessage: { pollCreationMessageKey: { id: poll, fromMe: true }, vote: { encIv, encPayload: Buffer.concat([cipher.update(body), cipher.final(), cipher.getAuthTag()]) } } } }
}

async function world(fn) {
  const dataDir = await mkdtemp(path.join(os.tmpdir(), 'group-replies-'))
  const w = { chat: [], inGroup: [], secrets: new Map(), clock: Date.now(), ack: true, groups: [{ id: GROUP, subject: 'Vivero', status: 'provisional' }, { id: 'c@g.us', subject: 'Nienfos', status: 'community' }] }
  w.start = () => {
    const socket = { user: { id: ME }, groupMetadata: async () => ({ participants: [{ id: ME }] }), sendMessage: async (jid, content) => {
      const id = `m${randomBytes(4).toString('hex')}`
      if (jid.endsWith('@g.us')) {
        w.inGroup.push([jid, content.text])
        if (w.ack) setTimeout(() => w.notices.noteAck(id), 1)
        return { key: { id } }
      }
      assert.equal(jid, BRUNO)
      const secret = randomBytes(32); w.secrets.set(id, secret); w.chat.push({ id, text: content.text, poll: content.poll })
      return { key: { id }, message: { messageContextInfo: { messageSecret: secret } } }
    } }
    const notices = new GroupNotices({ url: '', token: '', dataDir, registryFile: path.join(dataDir, 'r.json'), getSocket: () => socket, getState: () => ({ groups: w.groups }), coreJids: () => [BRUNO], notify: async () => {}, ackWaitMs: 40, now: () => w.clock })
    guardSocket(socket, { isAllowedGroup: () => false, permit: (method, jid, args) => notices.consumePermit(method, jid, args) })
    const replies = new GroupReplies({ dataDir, recipient: BRUNO, getSocket: () => socket, getGroups: () => w.groups, publish: (post) => notices.publishApproved(post), now: () => w.clock })
    Object.assign(w, { socket, notices, replies })
  }
  w.offer = (extra = {}) => w.replies.offer({ id: 'c1234567', version: 1, group_id: GROUP, context: 'Ana pidió ver la lista de precios. Ya está publicada.', text: TEXT, ...extra })
  w.poll = () => w.chat.filter((m) => m.poll).at(-1)
  w.tap = (label, { poll = w.poll(), voter = BRUNO, secret = w.secrets.get(poll.id) } = {}) => w.replies.handleVote(w.socket, vote(poll.id, label, secret, voter), async () => voter === BRUNO)
  w.state = async () => (await w.replies.status()).replies[0]
  w.start()
  try { await fn(w) } finally { await rm(dataDir, { recursive: true, force: true }) }
}

test('sin el toque de Bruno no sale nada; con el toque sale una vez, idéntico', () => world(async (w) => {
  assert.equal((await w.offer()).status, 'recibida')
  await w.replies.tick()
  assert.deepEqual(w.chat.map((m) => m.text || m.poll.name), ['Ana pidió ver la lista de precios. Ya está publicada.\n\nTexto para «Vivero»:', TEXT, '¿Mando ese texto al grupo «Vivero»?'])
  w.clock += 5 * 24 * 3600e3; await w.replies.tick(); w.start(); await w.replies.tick()
  assert.deepEqual(w.inGroup, []); assert.equal(w.chat.length, 3, 'no insiste ni se repite al reiniciar')
  await w.tap('Sí, mandalo')
  assert.deepEqual(w.inGroup, [[GROUP, TEXT]])
  await w.tap('Sí, mandalo'); w.start(); await w.replies.tick(); await w.offer(); await w.offer({ version: 2 }); await w.replies.tick()
  assert.equal(w.inGroup.length, 1); assert.equal((await w.state()).state, 'enviada')
  await assert.rejects(w.socket.sendMessage(GROUP, { text: TEXT }), /never replies/)
}))

test('el voto de otra persona o uno mal firmado no aprueba, y un «sí» suelto tampoco', () => world(async (w) => {
  await w.offer(); await w.replies.tick()
  await w.tap('Sí, mandalo', { voter: '5491199999999@s.whatsapp.net' })
  await w.tap('Sí, mandalo', { secret: randomBytes(32) })
  assert.equal(await w.replies.answer(w.socket, { id: 'x', text: 'sí' }), false)
  assert.deepEqual(w.inGroup, []); assert.equal((await w.state()).state, 'esperando')
  assert.equal(await w.replies.answer(w.socket, { id: 'x', text: 'sí', quotedId: w.chat[1].id }), true)
  assert.equal(w.inGroup.length, 1)
}))

test('cambiar algo: vuelve al Bridge, y sólo vale la versión nueva', () => world(async (w) => {
  await w.offer(); await w.replies.tick(); const old = w.poll()
  await w.tap('Quiero cambiar algo')
  assert.equal(await w.replies.answer(w.socket, { id: 'x', text: 'dale' }), false, 'un sí suelto después de pedir un cambio no aprueba')
  await w.replies.answer(w.socket, { id: 'y', text: 'sacá lo de cualquier cosa' })
  assert.deepEqual([(await w.state()).state, (await w.state()).instruction], ['reescribir', 'sacá lo de cualquier cosa'])
  await w.offer({ version: 2, text: 'Hola Ana, ya podés entrar.' }); await w.replies.tick()
  await w.tap('Sí, mandalo', { poll: old }); assert.deepEqual(w.inGroup, [])
  await w.tap('Sí, mandalo'); assert.deepEqual(w.inGroup, [[GROUP, 'Hola Ana, ya podés entrar.']])
}))

test('«No lo mandes», retirar y un texto cambiado después de mostrarse no mandan nada', async () => {
  await world(async (w) => { await w.offer(); await w.replies.tick(); await w.tap('No lo mandes'); await w.tap('Sí, mandalo'); assert.deepEqual(w.inGroup, []); assert.equal((await w.state()).state, 'descartada') })
  await world(async (w) => { await w.offer(); await w.replies.tick(); await w.replies.withdraw({ id: 'c1234567' }); await w.tap('Sí, mandalo'); assert.deepEqual(w.inGroup, []) })
  await world(async (w) => { await w.offer(); await w.replies.tick(); w.replies.data.replies.c1234567.text = 'otra cosa'; await w.tap('Sí, mandalo'); assert.deepEqual(w.inGroup, []) })
})

test('sin confirmación de WhatsApp queda incierto y no se repite', () => world(async (w) => {
  w.ack = false; await w.offer(); await w.replies.tick(); await w.tap('Sí, mandalo')
  assert.match(w.chat.at(-1).text, /No sé si salió/); w.start(); await w.replies.tick(); assert.equal(w.inGroup.length, 1)
}))

test('la API pide clave, no deja aprobar y rechaza grupos que no son de clientes', () => world(async (w) => {
  const server = http.createServer((q, s) => handleReplies(q, s, new URL(q.url, 'http://x').pathname, { outbound: { enabled: true, authorized: (k) => k === 'clave' }, groupReplies: w.replies }))
  await new Promise((done) => server.listen(0, '127.0.0.1', done))
  const call = async (route, body, key = 'clave') => { const r = await fetch(`http://127.0.0.1:${server.address().port}${route}`, { method: body ? 'POST' : 'GET', headers: { 'x-outbound-key': key }, body: body && JSON.stringify(body) }); return [r.status, await r.json()] }
  try {
    const body = { id: 'c1234567', version: 1, group_id: GROUP, context: 'x', text: TEXT }
    assert.equal((await call('/api/respuestas', body, 'mala'))[0], 401)
    assert.equal((await call('/api/respuestas', { ...body, group_id: 'c@g.us' }))[0], 422)
    assert.equal((await call('/api/respuestas', { ...body, text: '' }))[0], 422)
    assert.equal((await call('/api/respuestas', { ...body, state: 'aprobada', approval: { version: 1 } }))[1].state, 'mostrar')
    assert.equal((await call('/api/respuestas/aprobar', { id: 'c1234567' }))[0], 404)
    assert.equal((await call('/api/respuestas'))[1].replies.length, 1)
    assert.deepEqual(w.inGroup, [])
  } finally { server.close() }
}))
