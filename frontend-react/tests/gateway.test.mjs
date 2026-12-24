import assert from 'node:assert/strict'
import test from 'node:test'
import { Readable } from 'node:stream'
import { createGateway } from '../gateway.mjs'

async function call(path, method = 'GET', env = {}, headers = {}, body = '{}') {
  const req = Object.assign(Readable.from([Buffer.from(body)]), {
    method, url:path, headers:{host:'localhost:5173','content-type':'application/json',...headers},
  })
  const res = {writeHead(status) { this.status = status }, end(data) { this.body = JSON.parse(data) }}
  await createGateway(env)(req, res, () => { res.next = true })
  return res
}
test('configuration et lectures désactivées côté serveur', async () => {
  const env = {DASHBOARD_DIRECT_READ:'false'}
  assert.deepEqual((await call('/api/config','GET',env)).body,{directRead:false})
  assert.equal((await call('/api/catalog/decisions','GET',env)).status,403)
  assert.equal((await call('/assistant')).next,true)
})
test('seuls les deux POST orchestrateur sont autorisés', async () => {
  for (const path of ['/api/catalog/decisions','/api/sales/health','/api/orchestrator/tools']) {
    assert.equal((await call(path,'POST')).status,405)
  }
  assert.equal((await call('/api/orchestrator/chat','POST',{}, {origin:'null'})).status,403)
  assert.equal((await call('/api/orchestrator/chat','POST',{}, {}, 'a'.repeat(16385))).status,413)
})
test("une confirmation est transmise une seule fois, avec le code d'accès", async t => {
  const upstream = t.mock.method(globalThis, 'fetch', async (url, req) => {
    assert.equal(String(url),'http://127.0.0.1:8000/actions/abc/decision')
    assert.deepEqual(JSON.parse(req.body),{approved:false})
    assert.deepEqual(req.headers,{'content-type':'application/json',authorization:'Bearer code-de-recette-123'})
    return Response.json({status:'refused'})
  })
  const res = await call('/api/orchestrator/actions/abc/decision','POST',{}, {authorization:'Bearer code-de-recette-123'}, JSON.stringify({approved:false}))
  assert.equal(upstream.mock.callCount(),1)
  assert.deepEqual(res.body,{status:'refused'})
})
test("le code d'accès n'est transmis à aucune autre route", async t => {
  const upstream = t.mock.method(globalThis, 'fetch', async (_, req) => {
    assert.equal(req.headers.authorization,undefined)
    return Response.json({})
  })
  const code = {authorization:'Bearer code-de-recette-123'}
  await call('/api/orchestrator/chat','POST',{}, code)
  await call('/api/catalog/decisions','GET',{DASHBOARD_DIRECT_READ:'true'}, code)
  assert.equal(upstream.mock.callCount(),2)
})
test('une perte de réponse ne déclenche aucune reprise automatique', async t => {
  const upstream = t.mock.method(globalThis, 'fetch', async () => {throw new DOMException('timeout','TimeoutError')})
  assert.equal((await call('/api/orchestrator/actions/abc/decision','POST')).status,504)
  assert.equal(upstream.mock.callCount(),1)
})
