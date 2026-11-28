import json
import time
from datetime import datetime, timezone

import pika


connection = pika.BlockingConnection(
    pika.ConnectionParameters(
        host="rabbitmq",
        credentials=pika.PlainCredentials("app", "app_password")
    )
)

channel = connection.channel()

channel.queue_declare(queue="tasks", durable=True)
channel.queue_declare(queue="results", durable=True)

channel.basic_qos(prefetch_count=1)
channel.confirm_delivery()

completed_jobs = {}


def process_job(ch, method, properties, body):
    job = json.loads(body)
    job_id = job["id"]

    if job_id not in completed_jobs:
        print(f"Обработка задачи {job_id}")

        time.sleep(3)

        completed_jobs[job_id] = {
            "event": "JobCompleted",
            "id": job_id,
            "result": {
                "word_count": len(job["text"].split())
            },
            "completedAt": datetime.now(timezone.utc).isoformat()
        }
    else:
        print(f"Повторная доставка задачи {job_id}")

    ch.basic_publish(
        exchange="",
        routing_key="results",
        body=json.dumps(completed_jobs[job_id]),
        properties=pika.BasicProperties(delivery_mode=2),
        mandatory=True
    )

    ch.basic_ack(delivery_tag=method.delivery_tag)

    print(f"Задача {job_id} выполнена")


channel.basic_consume(
    queue="tasks",
    on_message_callback=process_job,
    auto_ack=False
)

print("Обработчик ожидает задачи...")
channel.start_consuming()