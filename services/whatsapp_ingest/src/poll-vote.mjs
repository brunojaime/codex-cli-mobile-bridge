// Encuesta propia en el chat de una persona: enviarla y leer su voto.
import { createHash } from 'node:crypto'
import { decryptPollVote, jidNormalizedUser } from '@whiskeysockets/baileys'

/** Envía la encuesta y devuelve lo necesario para leer después el voto. `options`: [{ label, ... }]. */
export async function sendPoll(socket, recipient, title, options) {
  const sent = await socket.sendMessage(recipient, { poll: { name: title, values: options.map((o) => o.label), selectableCount: 1 } })
  return {
    id: sent.key.id,
    options,
    secret: Buffer.from(sent.message.messageContextInfo.messageSecret).toString('base64'),
    creators: [socket.user?.id, socket.user?.lid].filter(Boolean).map(jidNormalizedUser),
  }
}

export function votedPollId(message) {
  const key = message?.message?.pollUpdateMessage?.pollCreationMessageKey
  return key?.fromMe ? key.id : null
}

/** Opción elegida, sólo si el voto se puede descifrar como hecho por `recipient`; si no, null. */
export function readVote(poll, message, recipient) {
  const update = message.message.pollUpdateMessage
  const voters = [message.key.remoteJid, message.key.remoteJidAlt, recipient].filter(Boolean).map(jidNormalizedUser)
  for (const creator of poll.creators) {
    for (const voter of voters) {
      let vote
      try {
        vote = decryptPollVote(update.vote, { pollCreatorJid: creator, voterJid: voter, pollMsgId: poll.id, pollEncKey: Buffer.from(poll.secret, 'base64') })
      } catch { continue /* la dirección puede ser teléfono o LID */ }
      const selected = vote?.selectedOptions || []
      return poll.options.find((o) => selected.length === 1
        && createHash('sha256').update(o.label).digest().equals(Buffer.from(selected[0]))) || null
    }
  }
  return null
}
