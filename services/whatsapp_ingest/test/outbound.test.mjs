import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import http from 'node:http'

import { OutboundSender, BRUNO_JID } from '../src/outbound.mjs'
import { createAdminServer } from '../src/admin-server.mjs'

async function setup({ key = 'clave-de-prueba-123', connected = true } = {}) {
  const dir = await mkdtemp(path.join(tmpdir(), 'outbound-'))
  const registryFile = path.join(dir, 'group-registry.json')
  await writeFile(registryFile, JSON.stringify({
    version: 1,
    groups: {
      'g1@g.us': { group_id: 'g1@g.us', subject: 'Sistema web Tarano', status: 'matched', project: 'cortinastarano', active: true },
      'g2@g.us': { group_id: 'g2@g.us', subject: 'Ideas', status: 'provisional', project: null },
      'g3@g.us': { group_id: 'g3@g.us', subject: 'Viejo', status: 'matched', project: 'viejo', active: false },
    },
  }))
  const sent = []
  const socket = { sendMessage: async (jid, content) => { sent.push({ jid, content }); return { key: { id: `m${sent.length}` } } } }
  const sender = new OutboundSender({ dataDir: dir, registryFile, key, getSocket: () => (connected ? socket : null) })
  return { sender, sent, dir }
}

const body = (extra = {}) => ({ idempotencyKey: 'show-1-v1-bruno', to: 'bruno', text: 'Listo: extras que suman', ...extra })

test('envía a Bruno texto y documentos, una sola vez por clave', async () => {
  const { sender, sent } = await setup()
  const docs = [
    { filename: 'parte.pdf', mimetype: 'application/pdf', base64: Buffer.from('pdf').toString('base64') },
    { filename: 'captura.png', mimetype: 'image/png', base64: Buffer.from('png').toString('base64') },
  ]
  const r = await sender.send(body({ documents: docs }))
  assert.equal(r.status, 200)
  assert.equal(r.payload.status, 'sent')
  assert.equal(sent.length, 3)
  assert.equal(sent[0].jid, BRUNO_JID)
  assert.equal(sent[0].content.text, 'Listo: extras que suman')
  assert.equal(sent[1].content.fileName, 'parte.pdf')
  assert.ok(sent[2].content.image)
  const again = await sender.send(body({ documents: docs }))
  assert.equal(again.payload.status, 'already_sent')
  assert.equal(sent.length, 3)
})

test('envía al grupo del proyecto; sin grupo o inactivo, no', async () => {
  const { sender, sent } = await setup()
  assert.equal((await sender.send(body({ idempotencyKey: 'show-2-v1-group', to: { project: 'cortinastarano' } }))).status, 200)
  assert.equal(sent[0].jid, 'g1@g.us')
  const missing = await sender.send(body({ idempotencyKey: 'show-3-v1-group', to: { project: 'patsa' } }))
  assert.equal(missing.status, 422)
  assert.equal(missing.payload.error, 'project_group_missing')
  assert.equal((await sender.send(body({ idempotencyKey: 'show-4-v1-group', to: { project: 'viejo' } }))).payload.error, 'project_group_missing')
  const targets = await sender.targets()
  assert.deepEqual(Object.keys(targets.projects), ['cortinastarano'])
})

test('valida el pedido y no envía si WhatsApp está desconectado', async () => {
  const { sender } = await setup()
  assert.equal((await sender.send(body({ text: '' }))).payload.error, 'invalid_text')
  assert.equal((await sender.send(body({ idempotencyKey: 'x' }))).payload.error, 'invalid_idempotency_key')
  assert.equal((await sender.send(body({ documents: [{ filename: '../a', base64: '' }] }))).payload.error, 'invalid_document_name')
  const off = await setup({ connected: false })
  assert.equal((await off.sender.send(body())).status, 503)
})

test('el servidor exige la clave y sin clave configurada el envío está apagado', async () => {
  const { sender } = await setup()
  const logger = { info() {}, warn() {} }
  const server = createAdminServer({ state: { snapshot: () => ({}) }, host: '127.0.0.1', port: 0, logger, outbound: sender })
  await new Promise((resolve) => server.once('listening', resolve))
  const { port } = server.address()
  const call = (method, pathname, headers = {}, payload) => new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, method, path: pathname, headers: { 'content-type': 'application/json', ...headers } }, (res) => {
      let data = ''
      res.on('data', (c) => { data += c })
      res.on('end', () => resolve({ status: res.statusCode, body: JSON.parse(data) }))
    })
    req.on('error', reject)
    if (payload) req.write(JSON.stringify(payload))
    req.end()
  })
  assert.equal((await call('GET', '/api/outbound/targets')).status, 401)
  assert.equal((await call('GET', '/whatsapp/api/outbound/targets', { 'x-outbound-key': 'otra' })).status, 401)
  const ok = await call('GET', '/whatsapp/api/outbound/targets', { 'x-outbound-key': 'clave-de-prueba-123' })
  assert.equal(ok.status, 200)
  assert.ok(ok.body.projects.cortinastarano)
  const sent = await call('POST', '/api/outbound', { 'x-outbound-key': 'clave-de-prueba-123' }, body())
  assert.equal(sent.body.status, 'sent')
  server.close()
  const disabled = await setup({ key: '' })
  assert.equal(disabled.sender.enabled, false)
})
