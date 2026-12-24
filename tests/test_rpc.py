"""Client RPC RabbitMQ de l'orchestrateur, testé avec un VRAI serveur RabbitMQ et de faux workers
qui respectent le contrat de docs/api.md. Ignoré si RabbitMQ est injoignable (RABBITMQ_URL)."""

import asyncio
import json
import shutil
import subprocess
import time

import aio_pika
import pytest

from orchestrator import agent, executor, proposals, rpc
from orchestrator.config import settings
from orchestrator.tools import TOOLS

QUEUES = list(rpc.EXPECTED_FIELD)
ITEMS = [{"product_id": "P005", "name": "Écouteurs filaires jack", "category": "écouteurs",
          "trend_6m": -0.71, "margin_rate": 0.1, "score": 0.64}]
CANDIDATES = [{"supplier_product_id": "S104", "name": "Écouteurs Bluetooth", "category": "écouteurs", "price": 24.0}]


async def _rabbitmq_up() -> bool:
    try:
        conn = await aio_pika.connect(settings.rabbitmq_url, timeout=2)
    except Exception:
        return False
    await conn.close()
    return True


pytestmark = pytest.mark.skipif(not asyncio.run(_rabbitmq_up()), reason="RabbitMQ injoignable (RABBITMQ_URL)")


@pytest.fixture(autouse=True)
def real_services(monkeypatch):
    monkeypatch.setattr(settings, "use_mock_services", False)
    monkeypatch.setattr(settings, "analysis_timeout", 2.0)
    monkeypatch.setattr(settings, "max_retries", 1)


class FakeWorker:
    """Worker de test : prefetch 1, ack après traitement, réponse dans reply_to avec le correlation_id."""

    def __init__(self, name: str, answer, delay: float = 0.0):
        self.name, self.answer, self.delay, self.handled, self.received = name, answer, delay, 0, []

    async def start(self):
        self.conn = await aio_pika.connect(settings.rabbitmq_url)
        channel = await self.conn.channel()
        await channel.set_qos(prefetch_count=1)
        for q in QUEUES:
            queue = await channel.declare_queue(q, durable=True)
            await queue.consume(self._handle(channel, q))
        return self

    def _handle(self, channel, queue_name):
        async def handle(message: aio_pika.abc.AbstractIncomingMessage):
            async with message.process():  # ack après traitement
                self.received.append(message)
                await asyncio.sleep(self.delay)
                reply = self.answer(queue_name, json.loads(message.body))
                self.handled += 1
                await channel.default_exchange.publish(
                    aio_pika.Message(body=json.dumps(reply).encode(), correlation_id=message.correlation_id),
                    routing_key=message.reply_to)
        return handle

    async def stop(self):
        await self.conn.close()


def contract(queue, payload):
    if queue == "analysis.underperforming":
        return {"period_months": payload["period_months"], "items": ITEMS[: payload["top_n"]]}
    return {"product_id": payload["product_id"], "candidates": CANDIDATES[: payload["max_results"]]}


async def purge():
    conn = await aio_pika.connect(settings.rabbitmq_url)
    channel = await conn.channel()
    try:
        queues = [await channel.declare_queue(name, durable=True) for name in QUEUES]
        busy = [q.name for q in queues if q.declaration_result.consumer_count]
        if busy:
            pytest.skip(f"des workers sont déjà abonnés à {busy} : utilisez un RabbitMQ dédié")
        for queue in queues:
            await queue.purge()
    finally:
        await conn.close()


def run(coro):
    async def wrapped():
        await purge()
        try:
            return await coro
        finally:
            await rpc.client.close()
    return asyncio.run(wrapped())


def test_round_trip_respects_the_contract():
    async def scenario():
        worker = await FakeWorker("w1", contract).start()
        try:
            result, attempts = await executor.execute(TOOLS["find_underperforming_products"],
                                                      {"period_months": 1, "top_n": 3})
        finally:
            await worker.stop()
        return result, attempts, worker.received[0]
    result, attempts, message = run(scenario())
    assert result == {"period_months": 1, "items": ITEMS} and attempts == 1
    assert json.loads(message.body) == {"period_months": 1, "top_n": 3}
    assert message.reply_to and message.correlation_id
    assert message.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
    assert message.content_type == "application/json"


def test_two_workers_share_the_tasks():
    async def scenario():
        w1 = await FakeWorker("w1", contract, delay=0.4).start()
        w2 = await FakeWorker("w2", contract, delay=0.4).start()
        tool = TOOLS["find_replacements"]
        t0 = time.perf_counter()
        try:
            results = await asyncio.gather(*[executor.execute(tool, {"product_id": f"P00{i}", "max_results": 1})
                                             for i in range(4)])
        finally:
            await w1.stop()
            await w2.stop()
        return results, time.perf_counter() - t0, (w1.handled, w2.handled)
    results, elapsed, handled = run(scenario())
    assert [r["product_id"] for r, _ in results] == ["P000", "P001", "P002", "P003"]  # chaque réponse à sa demande
    assert handled == (2, 2)  # prefetch 1 : les tâches sont réparties
    assert elapsed < 1.4  # 4 tâches de 0,4 s en parallèle sur 2 workers (≈ 0,8 s), pas 1,6 s


def test_no_worker_stops_after_retries_and_tasks_expire():
    async def scenario():
        t0 = time.perf_counter()
        with pytest.raises(executor.ServiceUnavailable) as err:
            await executor.execute(TOOLS["find_underperforming_products"], {"period_months": 1, "top_n": 3})
        elapsed = time.perf_counter() - t0
        await asyncio.sleep(0.3)
        conn = await aio_pika.connect(settings.rabbitmq_url)
        left = (await (await conn.channel()).declare_queue("analysis.underperforming", durable=True)
                ).declaration_result.message_count
        await conn.close()
        return err.value, elapsed, left
    err, elapsed, left = run(scenario())
    assert err.service == "analysis" and err.attempts == 2  # 1 essai + 1 reprise
    assert elapsed < 7
    assert left == 0  # tâches abandonnées supprimées par RabbitMQ (expiration), pas traitées plus tard


def test_worker_error_stops_without_retry():
    async def scenario():
        worker = await FakeWorker("w1", lambda q, p: {"status": "error", "message": "base indisponible"}).start()
        try:
            with pytest.raises(executor.ServiceUnavailable) as err:
                await executor.execute(TOOLS["find_underperforming_products"], {"period_months": 1, "top_n": 3})
        finally:
            await worker.stop()
        return err.value, worker.handled
    err, handled = run(scenario())
    assert err.attempts == 1 and handled == 1
    assert "base indisponible" in err.detail


def test_reply_outside_the_contract_is_rejected():
    """Ex. : le bouchon actuel de analysis.replacements (pas de « candidates »)."""
    stub = {"status": "pending_data_integration", "operation": "find_replacements", "product_id": "P005"}

    async def scenario():
        worker = await FakeWorker("w1", lambda q, p: stub).start()
        try:
            with pytest.raises(executor.ServiceUnavailable) as err:
                await executor.execute(TOOLS["find_replacements"], {"product_id": "P005", "max_results": 3})
        finally:
            await worker.stop()
        return err.value
    assert "candidates" in run(scenario()).detail


def test_health_counts_the_workers():
    async def scenario():
        workers = [await FakeWorker(f"w{i}", contract).start() for i in range(2)]
        try:
            return await rpc.client.consumers("analysis.underperforming")
        finally:
            for w in workers:
                await w.stop()
    assert run(scenario()) == 2


def test_chat_end_to_end_through_rabbitmq(monkeypatch):
    """Faux LLM + analyse par RabbitMQ ; service stocks absent ⇒ réponse partielle, décision en attente."""
    monkeypatch.setattr(settings, "llm_provider", "fake")
    monkeypatch.setattr(settings, "http_timeout", 0.5)
    monkeypatch.setattr(settings, "max_retries", 0)
    monkeypatch.setitem(settings.service_urls, "inventory", "http://127.0.0.1:9")  # port fermé

    async def saved(action):  # catalogue hors de ce test
        return None
    monkeypatch.setattr(proposals, "submit", saved)

    async def scenario():
        worker = await FakeWorker("w1", contract).start()
        try:
            return await agent.run_chat("Quels produits dois-je retirer ce mois-ci, et par quoi les remplacer ?")
        finally:
            await worker.stop()
    res = run(scenario())
    assert [(t.tool, t.status) for t in res.trace] == [
        ("find_underperforming_products", "ok"), ("get_stock_levels", "failed"),
        ("find_replacements", "ok"), ("record_decision", "pending_validation")]
    assert res.status == "partial" and res.pending_actions[0].args["replacement_id"] == "S104"


def test_reconnection_keeps_a_single_connection():
    """Après une coupure côté RabbitMQ, le client se reconnecte sans ouvrir de connexion en plus."""

    async def scenario():
        worker = await FakeWorker("w1", contract).start()
        tool = TOOLS["find_underperforming_products"]
        try:
            await executor.execute(tool, {"period_months": 1, "top_n": 1})
            first = rpc.client._connection
            subprocess.run(["rabbitmqctl", "-q", "close_all_connections", "test"], check=True,
                           capture_output=True, timeout=20)
            worker2 = await FakeWorker("w2", contract).start()  # le faux worker est coupé lui aussi
            try:
                for _ in range(20):  # la reconnexion automatique prend un instant
                    try:
                        result, _ = await executor.execute(tool, {"period_months": 1, "top_n": 1})
                        break
                    except executor.ServiceUnavailable:
                        await asyncio.sleep(0.5)
            finally:
                await worker2.stop()
            return first is rpc.client._connection, result
        finally:
            await worker.stop()

    if not shutil.which("rabbitmqctl"):
        pytest.skip("rabbitmqctl absent (RabbitMQ distant)")
    same, result = run(scenario())
    assert same and result["items"] == ITEMS


def test_health_does_not_create_missing_queues():
    async def scenario():
        count = await rpc.client.consumers("analysis.queue_qui_n_existe_pas")
        conn = await aio_pika.connect(settings.rabbitmq_url)
        channel = await conn.channel()
        try:
            await channel.declare_queue("analysis.queue_qui_n_existe_pas", passive=True)
            created = True
        except aio_pika.exceptions.ChannelNotFoundEntity:
            created = False
        await conn.close()
        return count, created
    assert run(scenario()) == (0, False)


@pytest.mark.skipif(not shutil.which("rabbitmqctl"), reason="rabbitmqctl absent")
def test_missing_work_queue_is_restored_after_reconnect():
    async def scenario():
        name = "analysis.review.restore"
        # Establish the same cached routing declaration as a normal request.
        with pytest.raises(TimeoutError):
            await rpc.client.call(name, {}, timeout=0.1)
        connection = rpc.client._connection
        async with connection.channel() as admin:
            await admin.queue_delete(name)
        restored = asyncio.Event()
        connection.reconnect_callbacks.add(lambda *_: restored.set())
        subprocess.run(["rabbitmqctl", "-q", "close_all_connections", "test"], check=True,
                       capture_output=True, timeout=20)
        await asyncio.wait_for(restored.wait(), timeout=30)
        with pytest.raises(TimeoutError):
            await rpc.client.call(name, {}, timeout=0.1)
        async with connection.channel() as admin:
            await admin.declare_queue(name, passive=True, robust=False)
            await admin.queue_delete(name)
    run(scenario())
