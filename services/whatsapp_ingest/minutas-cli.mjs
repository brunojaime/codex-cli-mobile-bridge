#!/usr/bin/env node
// Entrega a la cuenta que escucha, en esta misma máquina. No puede aprobar ni publicar.
//   node minutas-cli.mjs estado | grupos
//   node minutas-cli.mjs reunion | texto | destino   < datos.json
import { readFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'

const action = process.argv[2]
const reads = { estado: '/api/minutas', grupos: '/api/minutas/grupos' }
const writes = { reunion: '/api/minutas/reunion', texto: '/api/minutas/texto', destino: '/api/minutas/destino' }
if (!reads[action] && !writes[action]) { console.error('Uso: minutas-cli.mjs estado|grupos|reunion|texto|destino'); process.exit(2) }
const env = readFileSync(process.env.WHATSAPP_OUTBOUND_ENV || path.join(os.homedir(), '.private/whatsapp-outbound.env'), 'utf8')
const key = env.match(/^WHATSAPP_OUTBOUND_KEY="?([^"\n]+)"?$/m)?.[1]
const base = process.env.WHATSAPP_ADMIN_URL || 'http://127.0.0.1:8787'
const response = await fetch(base + (reads[action] || writes[action]), {
  method: writes[action] ? 'POST' : 'GET',
  headers: { 'x-outbound-key': key || '', 'content-type': 'application/json' },
  body: writes[action] ? readFileSync(0, 'utf8') : undefined,
})
console.log(await response.text())
process.exit(response.ok ? 0 : 1)
