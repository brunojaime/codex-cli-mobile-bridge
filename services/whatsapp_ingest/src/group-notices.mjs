// Avisos de reuniones aprobados desde el número oficial (nienfos-whatsapp) para el grupo de un cliente.
//
// Cada ~30 s esta cuenta le cuenta al asistente en qué grupos está, toma lo que haya que publicar ahora,
// lo publica una sola vez e informa qué pasó. El texto llega cerrado: acá no se redacta ni se decide nada.
//   - Nunca se reintenta: ante la duda se informa «incierto» y Bruno mira el grupo.
//   - Lo vencido no se publica, aunque haya llegado a esta cuenta.
//   - La guardia never-reply sigue puesta: cada mensaje gasta un permiso de un solo uso, atado al grupo y al texto.
// Las minutas aprobadas por Bruno (client-minutes.mjs) salen por acá con publishApproved.
// Sin TEAM_GROUPS_URL/TEAM_GROUPS_TOKEN queda apagado.
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import path from 'node:path'

import { participantJids } from './project-reconciler.mjs'

const CONTROL_STATUSES = new Set(['community', 'administrative'])
const KEEP_MS = 60 * 24 * 60 * 60 * 1000
const digits = (value) => String(value || '').split('@')[0].split(':')[0].replace(/\D/g, '')

async function readJson(file, fallback) {
  try { return JSON.parse(await readFile(file, 'utf8')) } catch (error) {
    if (error.code === 'ENOENT') return fallback
    throw error
  }
}

/** Grupos de clientes para el asistente: nombre, id y a qué proyecto corresponden. Nunca integrantes. */
export function groupDirectory({ groups = [], projects = [], registry = {} }) {
  const bySlug = new Map(projects.map((project) => [project.slug, project]))
  const keys = (group) => {
    const project = group.project ? bySlug.get(group.project) : null
    return [...new Set([group.project, project?.name, ...(project?.identifiers || [])].filter(Boolean))].slice(0, 12)
  }
  const active = groups.filter((group) => group && group.active !== false && !CONTROL_STATUSES.has(group.status))
  const known = new Set(groups.map((group) => group?.id))
  const left = Object.values(registry?.groups || {}).filter((group) => group?.active === false && group.group_id && !known.has(group.group_id))
  return [
    ...active.map((group) => ({ id: group.id, subject: group.subject || '', active: true, keys: keys(group) })),
    ...left.map((group) => ({ id: group.group_id, subject: group.subject || '', active: false, keys: keys(group) })),
  ]
}

export class GroupNotices {
  constructor({ url, token, dataDir, registryFile, fetchImpl = globalThis.fetch, getSocket, getState, coreJids, notify, onOpenQuestions = null, takeDrafts = null, sendTimeoutMs = 60000, rejectWaitMs = 4000, ackWaitMs = 20000, now = () => Date.now(), logger }) {
    Object.assign(this, { fetch: fetchImpl, registryFile, getSocket, getState, coreJids, notify, onOpenQuestions, takeDrafts, sendTimeoutMs, rejectWaitMs, ackWaitMs, now, logger })
    this.url = String(url || '').replace(/\/+$/, '')
    this.token = token || ''
    this.file = path.join(dataDir, 'group-notices.json')
    this.permit = null
    this.running = null
    this.rejected = new Map()
    this.acks = new Map()
    this.acked = new Set()
    this.journal = null
  }

  get enabled() { return Boolean(this.url && this.token) }

  /** Permiso de un solo uso para la guardia: un mensaje, a un grupo, con ese texto exacto, durante esa publicación. */
  consumePermit(method, jid, args = []) {
    if (method !== 'sendMessage' || !this.permit || this.permit.jid !== jid) return false
    const content = args[1]
    if (!content || Object.keys(content).join() !== 'text' || content.text !== this.permit.text || args.length > 2) return false
    this.permit = null
    return true
  }

  /** WhatsApp rechazó un mensaje ya enviado (evento messages.update con estado 0). */
  noteUpdates(updates) {
    for (const { key, update } of updates || []) if (key?.fromMe && update?.status === 0) this.rejected.get(key.id)?.()
  }

  /** WhatsApp recibió un mensaje de esta cuenta (nodo ack del servidor, sin error). */
  noteAck(id) {
    if (!id) return
    this.acked.add(id)
    if (this.acked.size > 200) this.acked.delete(this.acked.values().next().value)
    this.acks.get(id)?.()
  }

  /** Texto de un aviso publicado, para que Baileys pueda reenviarlo a un teléfono que no lo pudo leer. */
  messageFor(id) {
    const entry = id && Object.values(this.journal || {}).find((item) => item.message_id === id)
    return entry ? { extendedTextMessage: { text: entry.text } } : undefined
  }

  /** Una vuelta a la vez; un pedido durante otra vuelta espera y hace la suya. */
  sync() {
    const run = (this.running || Promise.resolve()).then(() => this.#sync())
    const settled = run.catch(() => undefined)
    this.running = settled
    settled.then(() => { if (this.running === settled) this.running = null })
    return run
  }

  /**
   * Publica una sola vez un texto que Bruno aprobó acá mismo; no pasa por el asistente. Con el mismo id
   * nunca sale dos veces: devuelve lo que ya se sabe. Sin acuse de WhatsApp queda «incierto».
   */
  publishApproved(post) {
    const run = (this.running || Promise.resolve()).then(async () => {
      await this.#load()
      const known = this.journal[post.id]
      if (!known) await this.#publish(post, { local: true })
      const entry = this.journal[post.id]
      return entry ? { status: entry.status, error: entry.error, repeated: Boolean(known) } : { status: 'fallido', error: 'invalid' }
    })
    const settled = run.catch(() => undefined)
    this.running = settled
    settled.then(() => { if (this.running === settled) this.running = null })
    return run
  }

  async #load() {
    if (this.journal) return this.journal
    this.journal = await readJson(this.file, {})
    // Quedó a mitad de un envío cuando se apagó: puede haber salido. No se repite.
    for (const entry of Object.values(this.journal)) if (entry.status === 'enviando') Object.assign(entry, { status: 'incierto', error: 'restarted', reported: Boolean(entry.local) })
    return this.journal
  }

  async #save() {
    const limit = this.now() - KEEP_MS
    for (const [id, entry] of Object.entries(this.journal)) if (entry.reported && entry.at < limit) delete this.journal[id]
    await mkdir(path.dirname(this.file), { recursive: true, mode: 0o700 })
    await writeFile(`${this.file}.tmp`, JSON.stringify(this.journal, null, 2), { mode: 0o600 })
    await rename(`${this.file}.tmp`, this.file)
  }

  async #post(body) {
    const response = await this.fetch(`${this.url}/api/team/groups/sync`, {
      method: 'POST',
      headers: { authorization: `Bearer ${this.token}`, 'content-type': 'application/json' },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(20000),
    })
    if (!response.ok) throw new Error(`group notices sync → ${response.status}`)
    return response.json()
  }

  async #sync() {
    if (!this.enabled) return { skipped: true }
    const startedAt = this.now()
    const journal = await this.#load()
    const socket = this.getSocket()
    const state = this.getState()
    // Recién conectada todavía no leyó sus grupos: una lista vacía haría creer que no está en ninguno.
    const ready = Boolean(socket) && state.groups.length > 0
    const reporting = Object.entries(journal).filter(([, entry]) => !entry.reported)
    const drafts = this.takeDrafts?.() || []
    let answer
    try {
      answer = await this.#post({
        v: 1,
        connected: ready,
        phone: digits(socket?.user?.id) || undefined,
        groups: ready ? groupDirectory({ ...state, registry: await readJson(this.registryFile, {}) }) : undefined,
        results: reporting.map(([id, entry]) => ({ id, status: entry.status, error: entry.error })),
        drafts: drafts.length ? drafts : undefined,
      })
    } catch (error) {
      if (drafts.length) this.takeDrafts?.(drafts)
      throw error
    }
    for (const [, entry] of reporting) entry.reported = true
    if (reporting.length) await this.#save()
    await this.onOpenQuestions?.(answer.open_questions || [], startedAt)
    for (const relay of answer.relay || []) await this.#relay(socket, relay)
    let published = 0
    for (const post of answer.posts || []) if (await this.#publish(post)) published += 1
    // Informar enseguida: hasta entonces el asistente no dice que salió.
    if (answer.posts?.length) {
      const pending = Object.entries(this.journal).filter(([, entry]) => !entry.reported)
      const more = await this.#post({ v: 1, connected: Boolean(this.getSocket()), results: pending.map(([id, entry]) => ({ id, status: entry.status, error: entry.error })) }).catch(() => null)
      if (more) {
        for (const [, entry] of pending) entry.reported = true
        await this.#save()
        for (const relay of more.relay || []) await this.#relay(this.getSocket(), relay)
        // Algo que venció justo en el medio: se publica igual que en cualquier vuelta.
        for (const post of more.posts || []) if (await this.#publish(post)) published += 1
      }
    }
    return { published, reported: reporting.length }
  }

  /** Al chat de alguien del equipo; nunca a otra persona. */
  async #relay(socket, relay) {
    const jid = relay?.phone ? participantJids([relay.phone])[0] : null
    if (!socket || !jid || !this.coreJids().includes(jid)) return
    await this.notify(socket, jid, String(relay.text || '').slice(0, 3500)).catch((error) => this.logger?.warn?.({ err: error }, 'Could not tell the team about a group notice'))
  }

  async #publish(post, { local = false } = {}) {
    const id = String(post?.id || ''), jid = String(post?.group_id || ''), text = String(post?.text || '')
    if (!id || this.journal[id] || !jid.endsWith('@g.us') || !text.trim()) return false
    const finish = async (status, error, extra = {}) => {
      this.journal[id] = { status, error, at: this.now(), group_id: jid, text, reported: local, ...(local ? { local } : {}), ...extra }
      await this.#save()
      this.logger?.[status === 'enviado' ? 'info' : 'warn']?.({ notice: id, status, error }, 'Meeting notice for a client group')
      return status === 'enviado'
    }
    if (!(Number(post.expires_at) > this.now())) return finish('vencido', 'listener_late')
    const socket = this.getSocket()
    if (!socket) return finish('fallido', 'listener_offline')
    // Comprobar que sigue adentro antes de escribir: hasta acá nada salió, así que fallar es seguro.
    try {
      const metadata = await this.#timed(socket.groupMetadata(jid), 15000)
      const me = [digits(socket.user?.id), digits(socket.user?.lid)].filter(Boolean)
      const members = (metadata?.participants || []).flatMap((p) => [p?.id, p?.phoneNumber, p?.jid, p?.lid]).map(digits)
      if (members.length && me.length && !me.some((value) => members.includes(value))) return finish('fallido', 'not_in_group')
    } catch (error) {
      const code = error?.output?.statusCode || error?.data
      return finish('fallido', [401, 403, 404].includes(Number(code)) || /forbidden|not-authorized|item-not-found/.test(String(error?.message)) ? 'not_in_group' : 'group_unavailable')
    }
    await finish('enviando', undefined)
    this.permit = { jid, text }
    try {
      const sent = await this.#timed(socket.sendMessage(jid, { text }), this.sendTimeoutMs)
      const messageId = sent?.key?.id || null
      if (local) {
        const outcome = messageId ? await this.#outcome(messageId) : 'sin_acuse'
        return finish({ recibido: 'enviado', rechazado: 'fallido', sin_acuse: 'incierto' }[outcome], { rechazado: 'send_rejected', sin_acuse: 'no_ack' }[outcome], { message_id: messageId })
      }
      if (messageId && await this.#wasRejected(messageId)) return finish('fallido', 'send_rejected', { message_id: messageId })
      return finish('enviado', undefined, { message_id: messageId })
    } catch (error) {
      this.logger?.warn?.({ err: error, notice: id }, 'Could not publish a meeting notice')
      // La guardia lo frenó: seguro que no salió. Cualquier otro error deja la duda.
      return finish(error?.name === 'ClientGroupReplyBlocked' ? 'fallido' : 'incierto', error?.name === 'ClientGroupReplyBlocked' ? 'blocked' : 'send_error')
    } finally {
      this.permit = null
    }
  }

  #timed(promise, ms) {
    let timer
    return Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('timeout')), ms) })]).finally(() => clearTimeout(timer))
  }

  /** Espera el acuse del servidor: «recibido», «rechazado» o, si no llega, «sin_acuse». */
  #outcome(messageId) {
    return new Promise((resolve) => {
      const done = (value) => { clearTimeout(timer); this.rejected.delete(messageId); this.acks.delete(messageId); resolve(value) }
      const timer = setTimeout(() => done('sin_acuse'), this.ackWaitMs)
      this.rejected.set(messageId, () => done('rechazado'))
      this.acks.set(messageId, () => done('recibido'))
      if (this.acked.has(messageId)) done('recibido')
    })
  }

  #wasRejected(messageId) {
    return new Promise((resolve) => {
      const done = (value) => { clearTimeout(timer); this.rejected.delete(messageId); resolve(value) }
      const timer = setTimeout(() => done(false), this.rejectWaitMs)
      this.rejected.set(messageId, () => done(true))
    })
  }
}
