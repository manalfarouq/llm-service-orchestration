// Local demonstration gateway shared by Vite dev and preview.
const ports = { orchestrator: 8000, sales: 8001, inventory: 8002, catalog: 8003 }
const reads = {
  orchestrator: /^\/(health|services\/health|actions\/pending)$/,
  sales: /^\/(health|sales\/(summary|monthly))$/,
  inventory: /^\/(health|stocks(?:\/[A-Za-z0-9_-]+)?)$/,
  catalog: /^\/(health|catalog\/categories|catalog\/(?:supplier-products|products)\/[A-Za-z0-9_-]+|decisions(?:\/\d+)?)$/,
}

function reply(res, status, data) {
  res.writeHead(status, { 'content-type': 'application/json', 'cache-control': 'no-store' })
  res.end(JSON.stringify(data))
}

export function createGateway(env) {
  const directRead = /^(1|true|yes|oui)$/i.test((env.DASHBOARD_DIRECT_READ ?? 'true').trim())
  return async (req, res, next) => {
    if (!req.url?.startsWith('/api/')) return next()
    const url = new URL(req.url, 'http://localhost')
    if (url.pathname === '/api/config' && req.method === 'GET') {
      return reply(res, 200, { directRead })
    }
    const match = /^\/api\/(orchestrator|sales|inventory|catalog)(\/.*)$/.exec(url.pathname)
    if (!match) return reply(res, 404, { detail: 'Route inconnue.' })
    const [, service, path] = match
    const decision = /^\/actions\/[A-Za-z0-9_-]+\/decision$/.test(path)
    const write = req.method === 'POST' && service === 'orchestrator' &&
      (path === '/chat' || decision)
    if (!write && !(req.method === 'GET' && reads[service].test(path))) {
      return reply(res, 405, { detail: 'Opération indisponible.' })
    }
    if (!directRead && service !== 'orchestrator') return reply(res, 403, { detail: 'Lecture directe désactivée.' })
    const origin = req.headers.origin
    if (write && (req.headers['content-type']?.split(';')[0].trim() !== 'application/json' ||
      (origin && origin !== 'http://' + req.headers.host && origin !== 'https://' + req.headers.host))) {
      return reply(res, 403, { detail: 'Origine ou format de requête refusé.' })
    }
    let body
    if (write) {
      const chunks = []
      let bytes = 0
      try {
        for await (const chunk of req) {
          bytes += chunk.length
          if (bytes > 16384) return reply(res, 413, { detail: 'Requête trop longue.' })
          chunks.push(chunk)
        }
      } catch {
        if (!res.destroyed) reply(res, 400, { detail: 'Requête interrompue.' })
        return
      }
      body = Buffer.concat(chunks)
    }
    const seconds = path === '/chat' ? env.UI_CHAT_TIMEOUT ?? 90
      : write ? env.UI_DECISION_TIMEOUT ?? 30 : env.UI_HTTP_TIMEOUT ?? 5
    const headers = write ? { 'content-type': 'application/json' } : {}
    // Personal access code: forwarded for decisions only.
    if (write && decision && req.headers.authorization) headers.authorization = req.headers.authorization
    try {
      const upstream = env[service.toUpperCase() + '_URL'] || 'http://127.0.0.1:' + (env['LSO_' + service.toUpperCase() + '_PORT'] || ports[service])
      const response = await fetch(new URL(path + url.search, upstream), {
        method: req.method, body, redirect: 'error', headers,
        signal: AbortSignal.timeout(Math.ceil(Number(seconds) * 1000)),
      })
      const data = await response.json()
      reply(res, response.status, data)
    } catch (err) {
      const timeout = err.name === 'TimeoutError'
      reply(res, timeout ? 504 : 502, { detail: timeout ? 'Délai de réponse dépassé.' : 'Service injoignable.' })
    }
  }
}
