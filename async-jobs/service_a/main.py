import json
import threading
from contextlib import asynccontextmanager
from uuid import uuid4

import pika
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel


jobs = {}
jobs_lock = threading.Lock()


def connect():
    return pika.BlockingConnection(
        pika.ConnectionParameters(
            host="rabbitmq",
            credentials=pika.PlainCredentials("app", "app_password")
        )
    )


def receive_result(ch, method, properties, body):
    event = json.loads(body)
    job_id = event["id"]

    with jobs_lock:
        if job_id in jobs and jobs[job_id]["status"] != "DONE":
            jobs[job_id] = {
                "id": job_id,
                "status": "DONE",
                "result": event["result"],
                "completedAt": event["completedAt"]
            }

    ch.basic_ack(delivery_tag=method.delivery_tag)


def listen_results(stop_event):
    while not stop_event.is_set():
        try:
            with connect() as connection:
                channel = connection.channel()

                channel.queue_declare(queue="results", durable=True)

                channel.basic_consume(
                    queue="results",
                    on_message_callback=receive_result,
                    auto_ack=False
                )

                print("Сервис A ожидает результаты")

                while not stop_event.is_set():
                    connection.process_data_events(time_limit=1)

        except pika.exceptions.AMQPError as error:
            print(f"Ошибка подключения: {error}")
            stop_event.wait(2)


@asynccontextmanager
async def lifespan(app):
    stop_event = threading.Event()

    listener = threading.Thread(
        target=listen_results,
        args=(stop_event,),
        daemon=True
    )

    listener.start()
    yield
    stop_event.set()
    listener.join(timeout=5)


app = FastAPI(
    title="Асинхронный анализ текста",
    lifespan=lifespan
)


class JobRequest(BaseModel):
    text: str


@app.post("/jobs", status_code=202)
def create_job(request: JobRequest):
    job_id = str(uuid4())

    with jobs_lock:
        jobs[job_id] = {
            "id": job_id,
            "status": "ACCEPTED"
        }

    try:
        with connect() as connection:
            channel = connection.channel()
            channel.queue_declare(queue="tasks", durable=True)
            channel.confirm_delivery()

            channel.basic_publish(
                exchange="",
                routing_key="tasks",
                body=json.dumps({
                    "id": job_id,
                    "text": request.text
                }),
                properties=pika.BasicProperties(delivery_mode=2),
                mandatory=True
            )

    except pika.exceptions.AMQPError:
        raise HTTPException(
            status_code=503,
            detail="Брокер сообщений недоступен"
        )

    return {"id": job_id, "status": "ACCEPTED"}


@app.get("/jobs/{job_id}")
def get_job(job_id: str):
    with jobs_lock:
        if job_id not in jobs:
            raise HTTPException(
                status_code=404,
                detail="Задача не найдена"
            )

        return jobs[job_id].copy()