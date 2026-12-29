"""Suma las respuestas a grupos al index.mjs que corre en Batata, que no está en GitHub: se parchea, no se reemplaza."""
import sys
p=sys.argv[1]; s=open(p).read()
def r(a,b):
    global s
    assert s.count(a)==1,(a,s.count(a)); s=s.replace(a,b)
r("import { CommunityManager } from './community-manager.mjs'\n","import { GroupReplies } from './group-replies.mjs'\nimport { CommunityManager } from './community-manager.mjs'\n")
r("// Aviso a testers cuando una app entra en la prueba cerrada","""// Respuestas a un grupo de cliente: el Bridge deja el texto y sale sólo con el toque de Bruno.
const groupReplies = new GroupReplies({
  dataDir: settings.dataDir,
  recipient: BRUNO_DIRECT_JID,
  getSocket: () => (runtime.connection === 'connected' ? activeSocket : null),
  getGroups: () => runtime.groups,
  publish: (post) => groupNotices.publishApproved(post),
  logger,
})
setInterval(() => { groupReplies.tick().catch((error) => logger.warn({ err: error }, 'Group replies tick failed; it will retry')) }, 5000).unref()
// Aviso a testers cuando una app entra en la prueba cerrada""")
r("  clientMinutes,\n  testerNotices,\n  groupAudience,","  clientMinutes,\n  groupReplies,\n  testerNotices,\n  groupAudience,")
r("  if (await interactive.handleVote(socket, message)) return\n","  if (await groupReplies.handleVote(socket, message, () => interactive.authorized(socket, message))) return\n  if (await interactive.handleVote(socket, message)) return\n")
r("  if (minuteReply && await clientMinutes.answer(socket, { ...minuteReply, quotedOnly: true })) return\n","  if (minuteReply && await clientMinutes.answer(socket, { ...minuteReply, quotedOnly: true })) return\n  if (minuteReply && await groupReplies.answer(socket, minuteReply)) return\n")
open(p,"w").write(s)
