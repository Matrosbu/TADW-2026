import asyncio
import logging

from aio_pika import ExchangeType, connect_robust

logger = logging.getLogger("recsys")


class CleanedConsumer:
    def __init__(self, settings):
        self.settings = settings
        self.connection = None
        self.channel = None
        self.queue = None

    async def connect(self) -> None:
        last_error = None
        for attempt in range(1, 31):
            try:
                self.connection = await connect_robust(
                    host=self.settings.rabbit_host,
                    port=self.settings.rabbit_port,
                    login=self.settings.rabbit_user,
                    password=self.settings.rabbit_password,
                    timeout=3,
                    reconnect_interval=2,
                )
                self.channel = await self.connection.channel()
                await self.channel.set_qos(prefetch_count=1)
                exchange = await self.channel.declare_exchange(
                    "pipeline", ExchangeType.TOPIC, durable=True
                )
                self.queue = await self.channel.declare_queue("recsys.cleaned", durable=True)
                await self.queue.bind(exchange, routing_key="data.cleaned")
                logger.info("consumidor de data.cleaned conectado")
                return
            except Exception as exc:
                last_error = exc
                logger.warning("RabbitMQ no disponible, reintento %s/30: %s", attempt, exc)
                self.connection = None
                if attempt == 30:
                    raise RuntimeError("no se pudo conectar a RabbitMQ") from last_error
                await asyncio.sleep(min(2 * attempt, 10))

    async def get(self, timeout: float = 5.0):
        return await self.queue.get(timeout=timeout)

    async def close(self) -> None:
        if self.connection is not None:
            await self.connection.close()
