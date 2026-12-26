// Aviso a cada tester, por separado, cuando una app nueva queda en la prueba cerrada de Google Play.
//
// Lo pide el Bridge de la Mac (backend/app/testers). Acá está el último control antes de escribirle a alguien:
//   - No es un envío libre: se piden una app y una persona, y el texto se arma acá. No hay forma de mandar otro.
//   - En modo «bruno» (así arranca) se rechaza cualquier número que no sea el de Bruno.
//   - Cada mensaje gasta un permiso de un solo uso de la guardia, atado a esa persona, ese texto y ese id.
//   - Un aviso sale una vez. Si no se sabe si salió, reintentarlo repite el MISMO id de mensaje: WhatsApp no lo muestra dos veces.
// Celulares y textos quedan en tester-notices.json (0600); nunca en el registro.
import { createHash, randomBytes } from 'node:crypto'
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises'
import path from 'node:path'

export const JOIN_BASE = 'https://play.google.com/apps/testing/'
// Ya estaban publicadas cuando empezó esto: no se avisan nunca por acá.
export const NEVER = new Set(['com.nienfos.polobarber', 'com.nienfos.rd', 'com.nienfos.sea'])
const PACKAGE = /^com\.nienfos\.[a-z][a-z0-9_]{1,40}$/
const NOT_PUBLIC = /^com\.nienfos\.(dev|qa|test|staging)$/
const MODES = new Set(['bruno', 'todos'])
const OUT = new Set(['enviado', 'entregado'])
const digits = (value) => String(value || '').split('@')[0].split(':')[0].replace(/\D/g, '')

export function noticeText({ name, package: id, guideBase, hint = '', test = false, available = true }) {
  const guide = `${guideBase}/${id.split('.').at(-1)}${available ? '' : '?ensayo'}`
  if (test) {
    return [`*PRUEBA · Aviso a testers de Nienfos*`,
      `Así va a llegar el aviso cuando ${name} salga en la prueba de Google Play.`,
      ...(available ? [`Para sumarte: ${JOIN_BASE}${id}`] : [`${name} todavía no está publicada, así que el enlace para sumarse todavía no existe.`]),
      `Mirá cómo se hace: ${guide}`].join('\n\n')
  }
  return [`¡Hola! Ya podés probar *${name}*, la nueva app de Nienfos.`,
    `1. Abrí este enlace con el correo de Google que nos pasaste${hint ? ` (${hint})` : ''} y tocá el botón para ser tester:\n${JOIN_BASE}${id}`,
    '2. Instalala desde Google Play.\n3. No te salgas de la prueba por 14 días.',
    `Mirá cómo se hace: ${guide}`].join('\n\n')
}

export class TesterNotices {
  constructor({ dataDir, owner, guideBase, getSocket, ackWaitMs = 20000, sendTimeoutMs = 60000, lookupMs = 15000, gapMs = 20000, dailyCap = 150, now = () => Date.now(), logger }) {
    Object.assign(this, { getSocket, ackWaitMs, sendTimeoutMs, lookupMs, gapMs, dailyCap, now, logger })
    this.owner = digits(owner)
    this.guideBase = String(guideBase || '').replace(/\/+$/, '')
    this.file = path.join(dataDir, 'tester-notices.json')
    this.permit = null
    this.waiting = new Map()
    this.acked = new Set()
    this.running = Promise.resolve()
    this.state = null
  }

  /** Para la guardia: un mensaje, a esa persona, con ese texto y ese id, durante ese envío. */
  consumePermit(method, jid, args = []) {
    const p = this.permit
    if (method !== 'sendMessage' || !p || p.jid !== jid || args.length !== 3) return false
    if (Object.keys(args[1] || {}).join() !== 'text' || args[1].text !== p.text || args[2]?.messageId !== p.id || Object.keys(args[2]).join() !== 'messageId') return false
    this.permit = null
    return true
  }

  noteAck(id) {
    if (!id) return
    this.acked.add(id)
    if (this.acked.size > 200) this.acked.delete(this.acked.values().next().value)
    this.waiting.get(id)?.('enviado')
    this.#settle(id, 'enviado')
  }

  /** 0 rechazado · 2 lo recibió WhatsApp · 3 o más, le llegó al teléfono. Si lo leyó no se guarda. */
  noteUpdates(updates) {
    for (const { key, update } of updates || []) {
      if (!key?.fromMe || update?.status == null) continue
      const status = update.status === 0 ? 'fallido' : update.status >= 3 ? 'entregado' : update.status === 2 ? 'enviado' : null
      if (!status) continue
      this.waiting.get(key.id)?.(status)
      this.#settle(key.id, status)
    }
  }

  messageFor(id) {
    const entry = id && Object.values(this.state?.sent || {}).find((item) => item.message_id === id)
    return entry ? { extendedTextMessage: { text: entry.text } } : undefined
  }

  async status(ids = []) {
    const state = await this.#load()
    return {
      connected: Boolean(this.getSocket()), mode: state.mode, owner: this.owner,
      sent: Object.fromEntries(ids.filter((id) => Object.hasOwn(state.sent, id)).map((id) => [id, this.#public(state.sent[id])])),
    }
  }

  async setMode(mode) {
    if (!MODES.has(mode)) return { error: 'invalid_mode' }
    return this.#turn(async () => {
      const state = await this.#load()
      state.mode = mode
      state.mode_at = new Date(this.now()).toISOString()
      await this.#save()
      this.logger?.info?.({ mode }, 'Tester notices mode changed')
      return { mode }
    })
  }

  send(request) { return this.#turn(() => this.#send(request || {})) }

  #turn(work) {
    const run = this.running.then(work)
    this.running = run.catch(() => undefined)
    return run
  }

  async #load() {
    if (this.state) return this.state
    let state
    try { state = JSON.parse(await readFile(this.file, 'utf8')) } catch (error) {
      if (error.code !== 'ENOENT') throw error
      state = {}
    }
    this.state = { mode: MODES.has(state.mode) ? state.mode : 'bruno', mode_at: state.mode_at, sent: state.sent || {} }
    // Se apagó en el medio de un envío: puede haber salido.
    for (const entry of Object.values(this.state.sent)) if (entry.status === 'enviando') Object.assign(entry, { status: 'incierto', error: 'restarted' })
    return this.state
  }

  #save() {
    this.saving = (this.saving || Promise.resolve()).catch(() => undefined).then(async () => {
      await mkdir(path.dirname(this.file), { recursive: true, mode: 0o700 })
      await writeFile(`${this.file}.tmp`, JSON.stringify(this.state, null, 1), { mode: 0o600 })
      await rename(`${this.file}.tmp`, this.file)
    })
    return this.saving
  }

  #public({ status, error, at, reached_at: reachedAt }) { return { status, error: error || null, at: new Date(at).toISOString(), reached_at: reachedAt || null } }

  /** Una confirmación que llega tarde también cuenta: resuelve lo incierto y nunca vuelve atrás. */
  #settle(id, status) {
    const entry = Object.values(this.state?.sent || {}).find((item) => item.message_id === id)
    if (!entry || entry.status === 'enviando' || entry.status === status || entry.status === 'entregado' || (status === 'fallido' && entry.status === 'enviado')) return
    entry.status = status
    entry.error = status === 'fallido' ? 'send_rejected' : undefined
    if (status === 'entregado') entry.reached_at = new Date(this.now()).toISOString()
    this.#save().catch((error) => this.logger?.warn?.({ err: { message: error.message } }, 'Could not save a tester notice'))
  }

  async #send({ id, phone, app, hint = '', test = false, available = true, retry = false }) {
    const to = digits(phone), pkg = String(app?.package || ''), name = String(app?.name || '').trim()
    if (!/^[\w-]{8,64}$/.test(String(id || '')) || !/^\d{8,15}$/.test(to)) return { error: 'invalid_request' }
    if (!PACKAGE.test(pkg) || NOT_PUBLIC.test(pkg)) return { error: 'invalid_app' }
    if (NEVER.has(pkg)) return { error: 'app_already_told' }
    if (!/^[\p{L}\p{N}][\p{L}\p{N} .&'+-]{0,39}$/u.test(name)) return { error: 'invalid_name' }
    if (hint && !/^[^\s@()]{1,12}@[a-z0-9.-]{3,60}$/i.test(hint)) return { error: 'invalid_hint' }
    if (!this.guideBase) return { error: 'no_guide' }
    const state = await this.#load()
    if (to !== this.owner && (state.mode !== 'todos' || test)) return { error: 'only_bruno' }

    const known = Object.hasOwn(state.sent, id) ? state.sent[id] : null
    if (known && (known.phone !== to || known.package !== pkg)) return { error: 'id_reused' }
    // Lo ya resuelto se contesta; repetir algo incierto o fallido, sólo si Bruno lo pidió.
    if (known && (OUT.has(known.status) || retry !== true)) return { ...this.#public(known), repeated: true }
    const person = createHash('sha256').update(`${pkg}\0${to}`).digest('hex')
    const twin = !test && Object.entries(state.sent).find(([key, item]) => key !== id && !item.test && item.person === person && item.status !== 'fallido')
    if (twin) return { ...this.#public(twin[1]), repeated: true }

    const last = Math.max(0, ...Object.values(state.sent).map((item) => item.at))
    if (this.now() - last < this.gapMs) return { error: 'too_soon' }
    if (Object.values(state.sent).filter((item) => this.now() - item.at < 86400000).length >= this.dailyCap) return { error: 'daily_cap' }
    const socket = this.getSocket()
    if (!socket) return { error: 'not_connected' }
    let jid
    if (to === this.owner) jid = `${to}@s.whatsapp.net`
    else {
      let found
      try { found = await this.#timed(socket.onWhatsApp(`${to}@s.whatsapp.net`), this.lookupMs) } catch { return { error: 'lookup_failed' } }
      if (!Array.isArray(found)) return { error: 'lookup_failed' }
      const match = found.find((item) => item?.exists)
      // Nada salió: un número sin WhatsApp es un fallo seguro.
      jid = match?.jid?.endsWith('@s.whatsapp.net') ? match.jid : match ? `${to}@s.whatsapp.net` : null
    }
    const text = known?.text || noticeText({ name, package: pkg, guideBase: this.guideBase, hint, test, available })
    const entry = state.sent[id] = {
      status: 'enviando', at: this.now(), phone: to, package: pkg, person, text, test: Boolean(test) || undefined,
      message_id: known?.message_id || `3EB0${randomBytes(9).toString('hex').toUpperCase()}`,
    }
    const finish = async (status, error) => {
      Object.assign(entry, { status, error })
      await this.#save()
      this.logger?.[OUT.has(status) ? 'info' : 'warn']?.({ notice: id, app: pkg, status, error }, 'Tester notice')
      return this.#public(entry)
    }
    if (!jid) return finish('fallido', 'no_whatsapp')
    await this.#save()
    this.permit = { jid, text, id: entry.message_id }
    // Se escucha desde antes de mandar: la confirmación puede llegar primero.
    let answer
    const confirmed = new Promise((resolve) => { answer = resolve; this.waiting.set(entry.message_id, resolve) })
    let timer
    try {
      await this.#timed(socket.sendMessage(jid, { text }, { messageId: entry.message_id }), this.sendTimeoutMs)
      if (this.acked.has(entry.message_id)) answer('enviado')
      timer = setTimeout(() => answer(null), this.ackWaitMs)
      const outcome = await confirmed
      if (outcome === 'entregado') entry.reached_at = new Date(this.now()).toISOString()
      return await finish(outcome || 'incierto', outcome === 'fallido' ? 'send_rejected' : outcome ? undefined : 'no_ack')
    } catch (error) {
      const blocked = error?.name === 'ClientGroupReplyBlocked'
      this.logger?.warn?.({ notice: id, reason: error?.name }, 'Could not send a tester notice')
      return finish(blocked ? 'fallido' : 'incierto', blocked ? 'blocked' : 'send_error')
    } finally {
      clearTimeout(timer)
      this.permit = null
      this.waiting.delete(entry.message_id)
    }
  }

  #timed(promise, ms) {
    let timer
    return Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('timeout')), ms) })]).finally(() => clearTimeout(timer))
  }
}
