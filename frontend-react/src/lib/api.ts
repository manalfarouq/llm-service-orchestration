type Service = 'orchestrator' | 'sales' | 'inventory' | 'catalog'

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message) }
}

async function request<T>(url: string, body?: unknown, accessCode?: string): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, body === undefined ? { cache: 'no-store' } : {
      method: 'POST', headers: { 'content-type': 'application/json', ...(accessCode && { authorization: 'Bearer ' + accessCode }) },
      body: JSON.stringify(body),
    })
  } catch {
    throw new ApiError(503, 'Connexion au serveur impossible.')
  }
  const data = await response.json().catch(() => { throw new ApiError(502, 'Réponse illisible du serveur.') })
  if (!response.ok) throw new ApiError(response.status, typeof data?.detail === 'string' ? data.detail : 'Erreur HTTP ' + response.status)
  return data
}

export function api<T>(service: Service, path: string, body?: unknown, accessCode?: string) {
  return request<T>('/api/' + service + path, body, accessCode)
}
export async function readMode(): Promise<boolean | null> {
  try {
    const { mock_services } = await api<{ mock_services?: boolean }>('orchestrator', '/health')
    return typeof mock_services === 'boolean' ? mock_services : null
  } catch { return null }
}
export async function directRead(): Promise<boolean> {
  return (await request<{directRead: boolean}>('/api/config')).directRead === true
}
