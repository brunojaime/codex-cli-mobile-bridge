// Envíos salientes pedidos por el Bridge («Mostrar»): a Bruno o al grupo de un proyecto.
// Sólo con clave (WHATSAPP_OUTBOUND_KEY). Sin clave el envío está apagado.
// El grupo de un proyecto sale del registro de grupos (status «matched»); si un
// proyecto no tiene grupo, no se envía y el Bridge no ofrece la opción.
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import { timingSafeEqual } from 'node:crypto'
import path from 'node:path'

export const BRUNO_JID = 'numero-privado@s.whatsapp.net'
export const MAX_DOCUMENT_BYTES = 16 * 1024 * 1024
const MAX_DOCUMENTS = 10

async function readJson(file, fallback) {
  try { return JSON.parse(await readFile(file, 'utf8')) } catch (error) {
    if (error.code === 'ENOENT') return fallback
    throw error
  }
}

function sameKey(given, expected) {
  const a = Buffer.from(String(given || ''))
  const b = Buffer.from(String(expected || ''))
  return a.length === b.length && a.length > 0 && timingSafeEqual(a, b)
}

export class OutboundSender {
  constructor({ dataDir, registryFile, key, brunoJid = BRUNO_JID, getSocket, logger }) {
    this.key = key || ''
    this.registryFile = registryFile
    this.brunoJid = brunoJid
    this.getSocket = getSocket
    this.logger = logger
    this.sentFile = path.join(dataDir, 'outbound', 'sent.json')
    this.queue = Promise.resolve()
  }

  get enabled() { return Boolean(this.key) }

  authorized(headerValue) { return this.enabled && sameKey(headerValue, this.key) }

  async projectGroups() {
    const registry = await readJson(this.registryFile, {})
    const groups = registry && typeof registry === 'object' ? (registry.groups || registry) : {}
    const byProject = {}
    for (const [id, group] of Object.entries(groups)) {
      if (!group || typeof group !== 'object') continue
      if (group.status !== 'matched' || !group.project || group.active === false) continue
      byProject[group.project] = { id: group.group_id || id, subject: group.subject || '' }
    }
    return byProject
  }

  async targets() {
    const groups = await this.projectGroups()
    return {
      connected: Boolean(this.getSocket()),
      bruno: true,
      projects: Object.fromEntries(Object.entries(groups).map(([project, g]) => [project, { subject: g.subject }])),
    }
  }

  async resolve(to) {
    if (to === 'bruno') return { jid: this.brunoJid, label: 'Bruno' }
    if (to && typeof to === 'object' && typeof to.project === 'string') {
      const groups = await this.projectGroups()
      const group = groups[to.project]
      if (!group) return { error: 'project_group_missing' }
      return { jid: group.id, label: group.subject }
    }
    return { error: 'invalid_recipient' }
  }

  validate(body) {
    if (!body || typeof body !== 'object') return 'invalid_body'
    if (typeof body.idempotencyKey !== 'string' || !/^[\w.:-]{8,120}$/.test(body.idempotencyKey)) return 'invalid_idempotency_key'
    if (typeof body.text !== 'string' || !body.text.trim() || body.text.length > 4000) return 'invalid_text'
    const docs = body.documents || []
    if (!Array.isArray(docs) || docs.length > MAX_DOCUMENTS) return 'invalid_documents'
    for (const doc of docs) {
      if (!doc || typeof doc.filename !== 'string' || !doc.filename || doc.filename.includes('/')) return 'invalid_document_name'
      if (typeof doc.base64 !== 'string') return 'invalid_document_content'
      if (Math.floor(doc.base64.length * 3 / 4) > MAX_DOCUMENT_BYTES) return 'document_too_large'
    }
    return null
  }

  /** Envía texto y documentos. Idempotente por idempotencyKey. */
  send(body) {
    const run = this.queue.then(() => this.#send(body))
    this.queue = run.catch(() => {})
    return run
  }

  async #send(body) {
    const invalid = this.validate(body)
    if (invalid) return { status: 400, payload: { error: invalid } }
    const sent = await readJson(this.sentFile, {})
    if (sent[body.idempotencyKey]) return { status: 200, payload: { status: 'already_sent', ...sent[body.idempotencyKey] } }
    const target = await this.resolve(body.to)
    if (target.error) return { status: 422, payload: { error: target.error } }
    const socket = this.getSocket()
    if (!socket) return { status: 503, payload: { error: 'whatsapp_disconnected' } }
    const messageIds = []
    const text = await socket.sendMessage(target.jid, { text: body.text })
    messageIds.push(text?.key?.id || null)
    for (const doc of body.documents || []) {
      const buffer = Buffer.from(doc.base64, 'base64')
      const mimetype = typeof doc.mimetype === 'string' && doc.mimetype ? doc.mimetype : 'application/octet-stream'
      const content = /^image\/(png|jpe?g|webp)$/.test(mimetype)
        ? { image: buffer, mimetype, caption: doc.caption || undefined }
        : { document: buffer, mimetype, fileName: doc.filename, caption: doc.caption || undefined }
      const result = await socket.sendMessage(target.jid, content)
      messageIds.push(result?.key?.id || null)
    }
    const record = { sentAt: new Date().toISOString(), target: target.label, messages: messageIds.length }
    sent[body.idempotencyKey] = record
    await mkdir(path.dirname(this.sentFile), { recursive: true, mode: 0o700 })
    await writeFile(`${this.sentFile}.tmp`, JSON.stringify(sent), { mode: 0o600 })
    await rename(`${this.sentFile}.tmp`, this.sentFile)
    this.logger?.info({ target: target.label, messages: messageIds.length }, 'Outbound show sent')
    return { status: 200, payload: { status: 'sent', ...record } }
  }
}
