import http from 'node:http'

const dashboardHtml = `<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>WhatsApp Intake · Nienfos</title>
  <style>
    :root { color-scheme: dark; font-family: Inter, system-ui, sans-serif; }
    body { margin: 0; background: #0b1412; color: #e8f3ef; }
    main { width: min(920px, calc(100% - 32px)); margin: 32px auto; }
    .card { background: #14231f; border: 1px solid #294039; border-radius: 18px; padding: 22px; margin: 16px 0; }
    h1, h2 { margin: 0 0 14px; }
    .status { display: inline-flex; gap: 8px; align-items: center; padding: 8px 12px; border-radius: 999px; background: #20342e; }
    .dot { width: 10px; height: 10px; border-radius: 50%; background: #d5a53a; }
    .connected .dot { background: #31c48d; }
    .logged_out .dot, .error .dot { background: #f05252; }
    #qr { width: min(320px, 100%); background: white; border-radius: 14px; padding: 12px; display: none; }
    table { width: 100%; border-collapse: collapse; }
    th, td { text-align: left; padding: 9px 6px; border-bottom: 1px solid #294039; }
    code { color: #9ee7ce; overflow-wrap: anywhere; }
    .muted { color: #9eb4ad; }
  </style>
</head>
<body>
<main>
  <h1>WhatsApp Intake</h1>
  <p class="muted">Receptor silencioso de grupos · acceso privado por Tailscale</p>
  <section class="card">
    <div id="status" class="status"><span class="dot"></span><span>Consultando…</span></div>
    <p id="detail" class="muted"></p>
    <img id="qr" alt="Código QR para vincular WhatsApp">
  </section>
  <section class="card">
    <h2>Grupos detectados</h2>
    <table><thead><tr><th>Grupo</th><th>Proyecto / bandeja</th><th>Estado</th><th>Draft</th><th>ID</th></tr></thead><tbody id="groups"></tbody></table>
  </section>
  <section class="card">
    <h2>Últimas capturas</h2>
    <table><thead><tr><th>Hora</th><th>Proyecto</th><th>Tipo</th><th>Estado</th></tr></thead><tbody id="recent"></tbody></table>
  </section>
</main>
<script>
const text = (value) => document.createTextNode(value == null ? '' : String(value));
function cell(row, value, code = false) { const td = document.createElement('td'); const el = code ? document.createElement('code') : td; if (code) td.appendChild(el); el.appendChild(text(value)); row.appendChild(td); }
async function refresh() {
  const response = await fetch('/whatsapp/api/status', { cache: 'no-store' });
  const data = await response.json();
  const status = document.getElementById('status');
  status.className = 'status ' + data.connection;
  status.lastElementChild.textContent = data.connection_label;
  document.getElementById('detail').textContent = data.detail || '';
  const qr = document.getElementById('qr');
  if (data.qr_available) { qr.src = '/whatsapp/qr.png?t=' + Date.now(); qr.style.display = 'block'; } else { qr.style.display = 'none'; qr.removeAttribute('src'); }
  const groups = document.getElementById('groups'); groups.replaceChildren();
  for (const group of data.groups) { const row = document.createElement('tr'); cell(row, group.subject || 'Sin nombre'); cell(row, group.project || group.inbox_project || 'Sin asignar'); cell(row, group.status || 'desconocido'); cell(row, group.project_factory_draft_id || group.draft_status || '—', true); cell(row, group.id, true); groups.appendChild(row); }
  const recent = document.getElementById('recent'); recent.replaceChildren();
  for (const item of data.recent) { const row = document.createElement('tr'); cell(row, item.received_at); cell(row, item.project); cell(row, item.kind); cell(row, item.status); recent.appendChild(row); }
}
refresh().catch(console.error); setInterval(() => refresh().catch(console.error), 2500);
</script>
</body>
</html>`

export function createAdminServer({ state, host, port, logger, outbound = null, teamGroups = null, clientMinutes = null, testerNotices = null, groupReplies = null, groupAudience = null, getSocket = null }) {
  const server = http.createServer(async (request, response) => {
    const url = new URL(request.url || '/', 'http://localhost')
    const pathname = stripPublicPrefix(url.pathname)
    if (pathname.startsWith('/api/outbound')) return handleOutbound(request, response, pathname, outbound, logger)
    if (pathname.startsWith('/api/minutas')) return handleMinutes(request, response, pathname, { outbound, clientMinutes, groupAudience, state, logger })
    if (pathname.startsWith('/api/testers')) return handleTesters(request, response, pathname, url, { outbound, testerNotices, logger })
    if (pathname.startsWith('/api/respuestas')) return handleReplies(request, response, pathname, { outbound, groupReplies, logger })
    // Delete a group created for the team (same local key as outbound sends).
    if (pathname === '/api/team-groups/delete' && request.method === 'POST') {
      if (!outbound?.authorized(request.headers['x-outbound-key'])) return sendJson(response, 401, { error: 'unauthorized' })
      const socket = getSocket?.()
      if (!teamGroups || !socket) return sendJson(response, 503, { error: 'not_connected' })
      let body = ''
      for await (const chunk of request) body += chunk
      try {
        const { groupId } = JSON.parse(body || '{}')
        const result = await teamGroups.deleteGroup(socket, String(groupId || ''))
        return sendJson(response, result.error ? 400 : 200, result)
      } catch (error) {
        logger?.warn?.({ err: error }, 'Could not delete the team group')
        return sendJson(response, 500, { error: 'delete_failed' })
      }
    }
    if (request.method !== 'GET') return sendJson(response, 405, { error: 'method_not_allowed' })

    if (pathname === '/' || pathname === '/index.html') {
      return send(response, 200, 'text/html; charset=utf-8', dashboardHtml)
    }
    if (pathname === '/health') {
      return sendJson(response, 200, {
        status: 'ok',
        connection: state.connection,
        captured_messages: state.capturedMessages,
      })
    }
    if (pathname === '/api/status') {
      return sendJson(response, 200, state.snapshot())
    }
    if (pathname === '/qr.png') {
      if (!state.qrPng) return sendJson(response, 404, { error: 'qr_unavailable' })
      return send(response, 200, 'image/png', state.qrPng)
    }
    return sendJson(response, 404, { error: 'not_found' })
  })

  server.listen(port, host, () => {
    logger.info({ host, port }, 'WhatsApp admin server listening')
  })
  return server
}

// Envíos «Mostrar» del Bridge. Clave en la cabecera x-outbound-key.
export async function handleOutbound(request, response, pathname, outbound, logger) {
  if (!outbound || !outbound.enabled) return sendJson(response, 503, { error: 'outbound_disabled' })
  if (!outbound.authorized(request.headers['x-outbound-key'])) return sendJson(response, 401, { error: 'unauthorized' })
  try {
    if (pathname === '/api/outbound/targets' && request.method === 'GET') {
      return sendJson(response, 200, await outbound.targets())
    }
    if (pathname === '/api/outbound' && request.method === 'POST') {
      const body = await readBody(request, 24 * 1024 * 1024)
      if (body === null) return sendJson(response, 413, { error: 'body_too_large' })
      let parsed
      try { parsed = JSON.parse(body) } catch { return sendJson(response, 400, { error: 'invalid_json' }) }
      const result = await outbound.send(parsed)
      return sendJson(response, result.status, result.payload)
    }
    return sendJson(response, 404, { error: 'not_found' })
  } catch (error) {
    logger?.warn({ err: { message: error?.message } }, 'Outbound request failed')
    return sendJson(response, 502, { error: 'send_failed' })
  }
}

// Minutas para el cliente. Acá se entregan reuniones, textos y destinos; aprobar sólo se puede desde el
// WhatsApp de Bruno, así que no hay —ni tiene que haber— una ruta para eso.
export async function handleMinutes(request, response, pathname, { outbound, clientMinutes, groupAudience, state, logger }) {
  if (!clientMinutes || !outbound?.enabled) return sendJson(response, 503, { error: 'minutes_disabled' })
  if (!outbound.authorized(request.headers['x-outbound-key'])) return sendJson(response, 401, { error: 'unauthorized' })
  const actions = { '/api/minutas/reunion': 'meeting', '/api/minutas/texto': 'literal', '/api/minutas/destino': 'destination' }
  try {
    if (request.method === 'GET' && pathname === '/api/minutas') return sendJson(response, 200, await clientMinutes.status())
    if (request.method === 'GET' && pathname === '/api/minutas/grupos') {
      const groups = state.groups.filter((g) => g.active !== false && !['community', 'administrative'].includes(g.status))
      return sendJson(response, 200, { groups: await Promise.all(groups.map(async (g) => ({
        id: g.id, subject: g.subject, project: g.project || null, ...(await groupAudience(g.id).catch(() => ({ error: 'unavailable' }))) }))) })
    }
    if (request.method !== 'POST' || !Object.hasOwn(actions, pathname)) return sendJson(response, 404, { error: 'not_found' })
    const body = await readBody(request, 1024 * 1024)
    if (body === null) return sendJson(response, 413, { error: 'body_too_large' })
    let parsed
    try { parsed = JSON.parse(body) } catch { return sendJson(response, 400, { error: 'invalid_json' }) }
    const result = await clientMinutes[actions[pathname]](parsed || {})
    return sendJson(response, result.error ? 422 : 200, result)
  } catch (error) {
    logger?.warn({ err: { message: error?.message } }, 'Client minutes request failed')
    return sendJson(response, 500, { error: 'failed' })
  }
}

// Avisos a testers: una app y una persona. El texto lo arma tester-notices.mjs; no hay un campo para escribir otro.
export async function handleTesters(request, response, pathname, url, { outbound, testerNotices, logger }) {
  if (!testerNotices || !outbound?.enabled) return sendJson(response, 503, { error: 'testers_disabled' })
  if (!outbound.authorized(request.headers['x-outbound-key'])) return sendJson(response, 401, { error: 'unauthorized' })
  try {
    if (request.method === 'GET' && pathname === '/api/testers') return sendJson(response, 200, await testerNotices.status(url.searchParams.getAll('id').slice(0, 500)))
    if (request.method !== 'POST' || !['/api/testers/modo', '/api/testers/enviar'].includes(pathname)) return sendJson(response, 404, { error: 'not_found' })
    const body = await readBody(request, 16 * 1024)
    if (body === null) return sendJson(response, 413, { error: 'body_too_large' })
    let parsed
    try { parsed = JSON.parse(body) } catch { return sendJson(response, 400, { error: 'invalid_json' }) }
    const result = pathname.endsWith('/modo') ? await testerNotices.setMode(parsed?.mode) : await testerNotices.send(parsed)
    return sendJson(response, result.error && !result.status ? 422 : 200, result)
  } catch (error) {
    logger?.warn({ err: { message: error?.message } }, 'Tester notices request failed')
    return sendJson(response, 500, { error: 'failed' })
  }
}

// Respuestas para el grupo de un cliente. Acá se entregan y se consultan; aprobarlas sólo se puede desde el chat de Bruno.
export async function handleReplies(request, response, pathname, { outbound, groupReplies, logger }) {
  if (!groupReplies || !outbound?.enabled) return sendJson(response, 503, { error: 'replies_disabled' })
  if (!outbound.authorized(request.headers['x-outbound-key'])) return sendJson(response, 401, { error: 'unauthorized' })
  const actions = { '/api/respuestas': 'offer', '/api/respuestas/retirar': 'withdraw' }
  try {
    if (request.method === 'GET' && pathname === '/api/respuestas') return sendJson(response, 200, await groupReplies.status())
    if (request.method !== 'POST' || !Object.hasOwn(actions, pathname)) return sendJson(response, 404, { error: 'not_found' })
    const body = await readBody(request, 32 * 1024)
    if (body === null) return sendJson(response, 413, { error: 'body_too_large' })
    let parsed
    try { parsed = JSON.parse(body) } catch { return sendJson(response, 400, { error: 'invalid_json' }) }
    const result = await groupReplies[actions[pathname]](parsed || {})
    return sendJson(response, result.error && !result.state ? 422 : 200, result)
  } catch (error) {
    logger?.warn({ err: { message: error?.message } }, 'Group reply request failed')
    return sendJson(response, 500, { error: 'failed' })
  }
}

function readBody(request, limit) {
  return new Promise((resolve, reject) => {
    const chunks = []
    let size = 0
    request.on('data', (chunk) => {
      size += chunk.length
      if (size > limit) { resolve(null); request.destroy(); return }
      chunks.push(chunk)
    })
    request.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')))
    request.on('error', reject)
  })
}

function stripPublicPrefix(pathname) {
  if (pathname === '/whatsapp') return '/'
  if (pathname.startsWith('/whatsapp/')) return pathname.slice('/whatsapp'.length)
  return pathname
}

function sendJson(response, status, payload) {
  return send(response, status, 'application/json; charset=utf-8', `${JSON.stringify(payload)}\n`)
}

function send(response, status, contentType, body) {
  response.writeHead(status, {
    'Cache-Control': 'no-store',
    'Content-Type': contentType,
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
  })
  response.end(body)
}
