// La respuesta para un grupo de cliente, con el toque de Bruno (docs/grupos-clientes.md).
//
// 1. El Bridge de la Mac entrega el texto cuando la corrección ya está donde la usa el cliente.
// 2. A Bruno, en su chat directo, le llega de qué se trata, el texto exacto y una encuesta.
// 3. Con su voto (o su «sí» citando el texto) sale una sola vez, por group-notices.mjs.
//
// La aprobación vale para una versión: la encuesta está atada a la huella de texto + grupo. No hay forma de aprobar
// por la API local: sólo un voto o un mensaje de Bruno, descifrado como suyo, posterior a mostrarle el texto.
import { createHash } from 'node:crypto'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import path from 'node:path'

import { parseDecision } from './client-minutes.mjs'
import { readVote, sendPoll, votedPollId } from './poll-vote.mjs'

const HOUR = 60 * 60 * 1000
const KEEP = 60 * 24 * HOUR
const FINAL = new Set(['enviada', 'incierta', 'descartada', 'retirada'])
const WAITING = ['esperando', 'cambiar']
const VOTE = { yes: 'Sí, mandalo', change: 'Quiero cambiar algo', no: 'No lo mandes' }
const HINT = 'También podés responder citando el mensaje: «sí», «no» o qué cambiar.'
const MAX_TEXT = 3000

const fingerprint = (groupId, text) => createHash('sha256').update(`${groupId}\0${text}`).digest('hex')

export class GroupReplies {
  constructor({ dataDir, recipient, getSocket, getGroups, publish, now = () => Date.now(), logger = null }) {
    Object.assign(this, { recipient, getSocket, getGroups, publish, now, logger })
    this.file = path.join(dataDir, 'group-replies.json')
    this.queue = Promise.resolve()
    this.data = null
  }

  #serial(action) {
    const result = this.queue.then(action)
    this.queue = result.catch(() => undefined)
    return result
  }

  async #load() {
    if (this.data) return this.data
    try { this.data = JSON.parse(await readFile(this.file, 'utf8')) } catch (error) {
      if (error.code !== 'ENOENT') throw error
      this.data = { version: 1, replies: {} }
    }
    return this.data
  }

  async #save() {
    for (const [id, item] of Object.entries(this.data.replies)) if (FINAL.has(item.state) && this.now() - item.at > KEEP) delete this.data.replies[id]
    await mkdir(path.dirname(this.file), { recursive: true, mode: 0o700 })
    await writeFile(`${this.file}.tmp`, JSON.stringify(this.data, null, 2), { mode: 0o600 })
    await rename(`${this.file}.tmp`, this.file)
  }

  #group(id) {
    return this.getGroups().find((g) => g && g.id === id && String(id).endsWith('@g.us') && g.active !== false && !['community', 'administrative', 'inactive'].includes(g.status))
  }

  // ── entrada (API local con clave): entrega, retira y consulta. Aprobar no se puede desde acá ──────────

  /** Un texto para mostrarle a Bruno. Repetir la misma versión no hace nada; una más nueva reemplaza a la anterior. */
  offer({ id, version, group_id: groupId, context = '', text }) {
    return this.#serial(async () => {
      const data = await this.#load()
      const value = String(text ?? '').trim(), number = Number(version)
      if (!/^[a-z0-9][a-z0-9_-]{2,60}$/i.test(String(id || '')) || !Number.isInteger(number) || number < 1 || !value || value.length > MAX_TEXT) return { error: 'invalid' }
      const known = data.replies[id]
      if (known && (known.version >= number || ['aprobada', 'publicando', 'enviada', 'incierta'].includes(known.state))) return { status: 'ya_estaba', ...this.#public(known) }
      if (!this.#group(groupId)) return { error: 'unknown_group' }
      data.replies[id] = {
        id, version: number, group_id: groupId, context: String(context).slice(0, 1500), text: value, state: 'mostrar', at: this.now(),
        messages: [], old_messages: [...(known?.old_messages || []), ...(known?.messages || [])].slice(-20),
      }
      await this.#save()
      return { status: 'recibida', ...this.#public(data.replies[id]) }
    })
  }

  /** Ya no hace falta: se resolvió de otra forma. */
  withdraw({ id }) {
    return this.#serial(async () => {
      const item = (await this.#load()).replies[id]
      if (!item) return { error: 'unknown' }
      if (!FINAL.has(item.state) && !['aprobada', 'publicando'].includes(item.state)) {
        Object.assign(item, { state: 'retirada', poll: null, approval: null, at: this.now() })
        await this.#save()
      }
      return this.#public(item)
    })
  }

  async status() {
    await this.#serial(() => this.#load())
    return { replies: Object.values(this.data.replies).map((item) => this.#public(item)) }
  }

  #public(item) {
    return { id: item.id, version: item.version, state: item.state, instruction: item.state === 'reescribir' ? item.instruction : null, shown_at: item.shown_at || null, error: item.error || null }
  }

  // ── lo que toca hacer ───────────────────────────────────────────────────

  tick() {
    return this.#serial(async () => {
      await this.#load()
      const socket = this.getSocket()
      if (!socket) return
      for (const item of Object.values(this.data.replies)) {
        try { await this.#advance(socket, item) } catch (error) {
          this.logger?.warn?.({ err: error, reply: item.id }, 'Could not advance a group reply; it will retry')
        }
      }
    })
  }

  async #advance(socket, item) {
    if (item.tell) {
      await socket.sendMessage(this.recipient, { text: item.tell })
      delete item.tell
      await this.#save()
    }
    if (item.state === 'mostrar') return this.#show(socket, item)
    if (item.state === 'aprobada' || item.state === 'publicando') return this.#publish(socket, item)
  }

  async #show(socket, item) {
    const group = this.#group(item.group_id)
    if (!group) return
    // El nombre del grupo lo dice esta cuenta, no quien entregó el texto.
    Object.assign(item, { subject: group.subject || 'sin nombre', approval: null, poll: null })
    const hash = fingerprint(item.group_id, item.text)
    item.old_messages = [...item.old_messages, ...item.messages].slice(-20)
    item.messages = []
    const note = item.note
    await socket.sendMessage(this.recipient, { text: [note, item.context, `Texto para «${item.subject}»:`].filter(Boolean).join('\n\n') })
    const sent = await socket.sendMessage(this.recipient, { text: item.text })
    item.messages.push(sent?.key?.id)
    const poll = await sendPoll(socket, this.recipient, `¿Mando ese texto al grupo «${item.subject}»?`.slice(0, 250),
      [{ label: VOTE.yes, action: 'si' }, { label: VOTE.change, action: 'cambiar' }, { label: VOTE.no, action: 'no' }])
    item.messages.push(poll.id)
    delete item.note
    Object.assign(item, { poll: { ...poll, hash }, shown_hash: hash, shown_at: this.now(), state: 'esperando', at: this.now() })
    await this.#save()
  }

  // ── la respuesta de Bruno ───────────────────────────────────────────────

  async handleVote(socket, message, isBruno) {
    const pollId = votedPollId(message)
    if (!pollId || message.key?.fromMe) return false
    return this.#serial(async () => {
      await this.#load()
      const items = Object.values(this.data.replies)
      const item = items.find((r) => r.poll?.id === pollId)
      if (!item) {
        if (!items.some((r) => [...r.old_messages, ...r.messages].includes(pollId))) return false
        if (await isBruno()) await socket.sendMessage(this.recipient, { text: 'Esa pregunta ya está cerrada: vale sólo la última versión del texto.' })
        return true
      }
      if (!await isBruno()) return true
      const option = readVote(item.poll, message, this.recipient)
      if (option) await this.#decide(socket, item, option.action, { by: 'encuesta', message_id: message.key.id })
      return true
    })
  }

  /** Texto directo de Bruno: sólo si cita el mensaje, o si es el cambio que se le acaba de pedir. Un «sí» suelto no vale. */
  answer(socket, { id, text, kind = 'text', quotedId = null, forwarded = false }) {
    return this.#serial(async () => {
      await this.#load()
      const items = Object.values(this.data.replies)
      const quoted = quotedId ? items.find((r) => r.messages.includes(quotedId)) : null
      if (!quoted && quotedId && items.some((r) => r.old_messages.includes(quotedId))) {
        await socket.sendMessage(this.recipient, { text: 'Ésa es una versión vieja del texto. Respondé sobre la última.' })
        return true
      }
      const changing = quotedId ? [] : items.filter((r) => r.state === 'cambiar' && this.now() - r.at < HOUR / 2)
      const item = quoted || (changing.length === 1 ? changing[0] : null)
      if (!item) return false
      if (!WAITING.includes(item.state)) {
        await socket.sendMessage(this.recipient, { text: item.state === 'reescribir' ? 'Ya lo estoy cambiando; en un momento te muestro cómo queda.' : 'Ese texto ya no espera respuesta.' })
        return true
      }
      if (kind !== 'text' || !String(text || '').trim()) {
        await socket.sendMessage(this.recipient, { text: 'Para cambiarlo necesito que me lo escribas.' })
        return true
      }
      const decision = forwarded ? null : parseDecision(text)
      if (decision === 'si' && !quoted) return false // Pidió cambiarlo: un «sí» suelto es para otra cosa.
      if (decision) await this.#decide(socket, item, decision, { by: 'texto', message_id: id })
      else {
        Object.assign(item, { state: 'reescribir', instruction: String(text).slice(0, 2000), poll: null, approval: null, at: this.now() })
        await this.#save()
        await socket.sendMessage(this.recipient, { text: 'Dale, lo cambio y te lo muestro de nuevo.' })
      }
      return true
    })
  }

  async #decide(socket, item, action, source) {
    if (!WAITING.includes(item.state)) return
    if (action === 'no') {
      Object.assign(item, { state: 'descartada', poll: null, approval: null, at: this.now() })
      await this.#save()
      await socket.sendMessage(this.recipient, { text: 'Listo, no mando nada.' })
    } else if (action === 'cambiar') {
      Object.assign(item, { state: 'cambiar', approval: null, at: this.now() })
      await this.#save()
      await socket.sendMessage(this.recipient, { text: `Decime por escrito qué cambio y te lo muestro de nuevo. ${HINT}` })
    } else if (action === 'si') {
      Object.assign(item, { state: 'aprobada', approval: { hash: item.shown_hash, version: item.version, at: this.now(), ...source } })
      await this.#save()
      await this.#publish(socket, item)
    }
  }

  // ── envío ───────────────────────────────────────────────────────────────

  async #publish(socket, item) {
    const again = async (note) => { Object.assign(item, { state: 'mostrar', approval: null, poll: null, note }); await this.#save() }
    const { approval } = item
    if (!approval || approval.version !== item.version || approval.hash !== fingerprint(item.group_id, item.text)) return again('Cambió algo después de tu aprobación. Te lo muestro de nuevo.')
    // Con `publicando` ya pudo haber salido: se consulta el diario, que no repite.
    if (item.state === 'aprobada') {
      if (this.now() - approval.at > HOUR / 6) return again('Quedó aprobado pero no lo pude mandar a tiempo. Confirmalo de nuevo.')
      item.state = 'publicando'
      await this.#save()
    }
    // Un intento por aprobación: si uno falló, el siguiente «sí» es otro pedido y no choca con el diario.
    const result = await this.publish({ id: `respuesta:${item.id}:${item.version}:${approval.at}`, group_id: item.group_id, text: item.text, expires_at: approval.at + HOUR / 6 })
    const where = `«${item.subject}»`
    if (result.status === 'enviado') Object.assign(item, { state: 'enviada', poll: null, tell: `Listo, lo mandé a ${where}. WhatsApp confirmó que lo recibió.` })
    else if (result.status === 'incierto') Object.assign(item, { state: 'incierta', error: result.error, poll: null, tell: `No sé si salió en ${where}: WhatsApp no confirmó. Fijate en el grupo. No lo voy a mandar de nuevo.` })
    else {
      const why = { not_in_group: 'esta cuenta no está en el grupo', group_unavailable: 'no pude comprobar el grupo', send_rejected: 'WhatsApp lo rechazó', listener_late: 'pasó demasiado tiempo' }[result.error] || 'falló antes de salir'
      this.logger?.warn?.({ reply: item.id, error: result.error }, 'Approved group reply was not sent')
      return again(`No salió en ${where}: ${why}. Si querés probar otra vez, aprobalo de nuevo.`)
    }
    item.at = this.now()
    await this.#save()
    await this.#advance(socket, item)
  }
}
