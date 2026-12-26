// Hard guarantee that the intake never talks inside client groups.
//
// Every socket method that could produce something visible for the other
// members of a group (a message, a read receipt, "typing…", a subject or
// description change, participant changes, leaving) is wrapped. Calls aimed
// at a group that is not explicitly allowed (the internal administration
// group) are refused before reaching WhatsApp.

const GUARDED_METHODS = [
  'sendMessage',
  'relayMessage',
  'sendReceipt',
  'sendReceipts',
  'readMessages',
  'sendPresenceUpdate',
  'presenceSubscribe',
  'groupUpdateSubject',
  'groupUpdateDescription',
  'groupParticipantsUpdate',
  'groupSettingUpdate',
  'groupToggleEphemeral',
  'groupLeave',
  'groupRevokeInvite',
  'groupInviteCode',
  'groupMemberAddMode',
  'groupJoinApprovalMode',
  'groupRequestParticipantsUpdate',
  'updateProfilePicture',
  'removeProfilePicture',
  'chatModify',
  'sendMessageAck',
]

export class ClientGroupReplyBlocked extends Error {
  constructor(method, jid) {
    super(isPersonJid(jid) ? `Blocked ${method} towards a person outside the team` : `Blocked ${method} towards client group ${jid}: the intake never replies in groups`)
    this.name = 'ClientGroupReplyBlocked'
    this.method = method
    this.jid = jid
  }
}

export function targetJids(method, args) {
  const [first] = args
  if (method === 'readMessages' || method === 'sendReceipts') {
    return (Array.isArray(first) ? first : []).map((key) => key?.remoteJid).filter(Boolean)
  }
  if (method === 'sendMessageAck') return [first?.attrs?.from].filter(Boolean)
  if (method === 'chatModify') return [args[1]].filter(Boolean)
  if (method === 'sendPresenceUpdate') return [args[1]].filter(Boolean)
  if (typeof first === 'string') return [first]
  if (first && typeof first === 'object' && typeof first.remoteJid === 'string') return [first.remoteJid]
  return []
}

/** Una persona. Escribirle a alguien que no es del equipo también necesita permiso. */
export function isPersonJid(jid) {
  return typeof jid === 'string' && /@(s\.whatsapp\.net|c\.us|lid|hosted|hosted\.lid)$/.test(jid)
}
const PERSON_METHODS = new Set(['sendMessage', 'relayMessage'])

export function isGroupJid(jid) {
  return typeof jid === 'string' && jid.endsWith('@g.us')
}

/**
 * Wraps `socket` in place. `isAllowedGroup(jid)` returns true only for the
 * internal administration group. Calls without a group target (for example a
 * global presence update) are refused too when they could be broadcast.
 */
const OWN_GROUP_SETUP_METHODS = new Set(['groupUpdateDescription', 'groupUpdateSubject'])

export function guardSocket(socket, { isAllowedGroup, isTeamPerson = null, permit = null, logger = null, onBlocked = null }) {
  if (!socket || socket.__neverReplyGuard) return socket
  // Groups this very process just created (admin command or configured
  // integration) may get their initial description; nothing else.
  const ownGroups = new Set()
  for (const method of ['groupCreate', 'communityCreateGroup']) {
    const original = socket[method]
    if (typeof original !== 'function') continue
    socket[method] = async function tracked(...args) {
      const group = await original.apply(this, args)
      if (group?.id) ownGroups.add(group.id)
      return group
    }
  }
  // `permit(method, jid, args)`: one-shot permission for a single action a person of the team approved
  // explicitly (e.g. the first message of a group they asked to create). Consumed on use.
  const allowed = (method, jid, args) => isAllowedGroup(jid)
    || (OWN_GROUP_SETUP_METHODS.has(method) && ownGroups.has(jid))
    || Boolean(permit?.(method, jid, args))
  for (const method of GUARDED_METHODS) {
    const original = socket[method]
    if (typeof original !== 'function') continue
    socket[method] = function guarded(...args) {
      const jids = targetJids(method, args)
      const blocked = method === 'sendPresenceUpdate' && !jids.length
        ? 'broadcast-presence'
        : jids.find((jid) => (isGroupJid(jid) && !allowed(method, jid, args))
          || (isTeamPerson && PERSON_METHODS.has(method) && isPersonJid(jid) && !isTeamPerson(jid) && !permit?.(method, jid, args)))
      if (blocked) {
        const error = new ClientGroupReplyBlocked(method, blocked)
        logger?.error?.({ method, groupId: isPersonJid(blocked) ? 'person' : blocked }, isGroupJid(blocked) ? 'Refused an outgoing action towards a client group' : 'Refused an outgoing action')
        onBlocked?.(error)
        return Promise.reject(error)
      }
      return original.apply(this, args)
    }
  }
  Object.defineProperty(socket, '__neverReplyGuard', { value: true })
  return socket
}

export { GUARDED_METHODS }
