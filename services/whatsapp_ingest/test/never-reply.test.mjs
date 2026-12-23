import assert from 'node:assert/strict'
import test from 'node:test'

import { ClientGroupReplyBlocked, GUARDED_METHODS, guardSocket } from '../src/never-reply.mjs'

const ADMIN = '120363000000000009@g.us'
const CLIENT = '120363000000000001@g.us'

function fakeSocket() {
  const calls = []
  const socket = {}
  for (const method of GUARDED_METHODS) socket[method] = async (...args) => { calls.push([method, ...args]); return { ok: true } }
  socket.groupCreate = async (subject) => { calls.push(['groupCreate', subject]); return { id: '120363000000000099@g.us', subject } }
  return { socket, calls }
}

function guarded() {
  const { socket, calls } = fakeSocket()
  const blocked = []
  guardSocket(socket, { isAllowedGroup: (jid) => jid === ADMIN, onBlocked: (error) => blocked.push(error) })
  return { socket, calls, blocked }
}

test('never sends, reacts or edits inside a client group', async () => {
  const { socket, calls, blocked } = guarded()
  await assert.rejects(socket.sendMessage(CLIENT, { text: 'hola' }), ClientGroupReplyBlocked)
  await assert.rejects(socket.sendMessage(CLIENT, { react: { text: '👍', key: { remoteJid: CLIENT, id: 'x' } } }), ClientGroupReplyBlocked)
  await assert.rejects(socket.relayMessage(CLIENT, {}, {}), ClientGroupReplyBlocked)
  assert.equal(calls.length, 0)
  assert.equal(blocked.length, 3)
})

test('never marks client messages as read nor shows typing in client groups', async () => {
  const { socket, calls } = guarded()
  await assert.rejects(socket.readMessages([{ remoteJid: CLIENT, id: 'a', participant: 'p@lid' }]), ClientGroupReplyBlocked)
  await assert.rejects(socket.sendPresenceUpdate('composing', CLIENT), ClientGroupReplyBlocked)
  await assert.rejects(socket.sendPresenceUpdate('available'), ClientGroupReplyBlocked)
  await assert.rejects(socket.sendReceipt(CLIENT, 'p@lid', ['a'], 'read'), ClientGroupReplyBlocked)
  assert.equal(calls.length, 0)
})

test('never changes client group settings, participants or leaves it', async () => {
  const { socket, calls } = guarded()
  for (const method of ['groupUpdateSubject', 'groupUpdateDescription', 'groupParticipantsUpdate', 'groupSettingUpdate', 'groupLeave', 'groupToggleEphemeral', 'groupInviteCode']) {
    await assert.rejects(socket[method](CLIENT, 'x'), ClientGroupReplyBlocked, method)
  }
  await assert.rejects(socket.chatModify({ markRead: true }, CLIENT), ClientGroupReplyBlocked)
  assert.equal(calls.length, 0)
})

test('admin group and Bruno direct chat keep working', async () => {
  const { socket, calls } = guarded()
  await socket.sendMessage(ADMIN, { text: 'ok' })
  await socket.sendMessage('5491100000000@s.whatsapp.net', { text: 'ok' })
  await socket.groupUpdateDescription(ADMIN, 'desc')
  assert.equal(calls.length, 3)
})

test('only the initial description of a group created by the service is allowed', async () => {
  const { socket, calls } = guarded()
  const group = await socket.groupCreate('Proyecto X', [])
  await socket.groupUpdateDescription(group.id, 'Canal del proyecto')
  await assert.rejects(socket.sendMessage(group.id, { text: 'hola' }), ClientGroupReplyBlocked)
  assert.deepEqual(calls.map(([method]) => method), ['groupCreate', 'groupUpdateDescription'])
})
