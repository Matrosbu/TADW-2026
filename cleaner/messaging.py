import asyncio
import json
import logging

import aio_pika
from aio_pika import ExchangeType, Message

from config import Settings

logger = logging.getLogger("cleaner")


class PipelinePublisher:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.connection = None
        self.channel = None
        self.exchange = None

    async def connect(self) -> None:
        last_error = None
        for attempt in range(1, 31):
            try:
                self.connection = await aio_pika.connect_robust(
                    host=self.settings.rabbitmq_host,
                    port=self.settings.rabbitmq_port,
                    login=self.settings.rabbitmq_user,
                    password=self.settings.rabbitmq_password,
                )
                self.channel = await self.connection.channel(publisher_confirms=True)
                self.exchange = await self.channel.declare_exchange(
                    "pipeline",
                    ExchangeType.TOPIC,
                    durable=True,
                )
                queue = await self.channel.declare_queue("recsys.cleaned", durable=True)
                await queue.bind(self.exchange, routing_key="data.cleaned")
                logger.info("conexión a RabbitMQ establecida")
                return
            except Exception as exc:
                last_error = exc
                logger.warning("RabbitMQ no disponible, reintento %s/30", attempt)
                await asyncio.sleep(min(2 * attempt, 10))
        raise RuntimeError("no se pudo conectar a RabbitMQ") from last_error

    async def publish(self, event: str, payload: dict, message_id: str) -> None:
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        await self.exchange.publish(
            Message(
                body,
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                message_id=message_id,
            ),
            routing_key=event,
        )

    async def publish_with_retry(
        self,
        event: str,
        payload: dict,
        message_id: str,
        attempts: int = 3,
    ) -> None:
        last_error = None
        for attempt in range(1, attempts + 1):
            try:
                await self.publish(event, payload, message_id)
                return
            except Exception as exc:
                last_error = exc
                logger.warning("publicación de %s falló (%s/%s): %s", event, attempt, attempts, exc)
                if attempt < attempts:
                    await asyncio.sleep(min(2 * attempt, 10))
        raise last_error

    async def close(self) -> None:
        if self.connection:
            await self.connection.close()
