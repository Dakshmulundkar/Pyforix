"""Run against the installed package with optional frameworks. No listening sockets."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import django
from django.conf import settings
from django.http import HttpResponse
from django.test import Client
from django.urls import path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flask import Flask
from opentelemetry.sdk.trace import TracerProvider

from pyforix.integrations.web import Monitor
from pyforix.storage.catalog import folder_for, search_sessions
from pyforix.storage.database import reader

monitor = Monitor(Path(__file__).parent, sample_rate=1)
api = FastAPI()
flask = Flask(__name__)
flask.wsgi_app = monitor.flask(flask.wsgi_app)
django_monitor = monitor.django


@api.get("/")
async def api_failure():
    raise ValueError("test")


@flask.get("/")
def flask_failure():
    return "failed", 503


def django_failure(request):
    return HttpResponse(status=500)


urlpatterns = [path("", django_failure)]


def check():
    settings.configure(
        ROOT_URLCONF=__name__,
        ALLOWED_HOSTS=["testserver"],
        MIDDLEWARE=[__name__ + ".django_monitor"],
    )
    django.setup()
    tracer = TracerProvider().get_tracer("check")
    with TemporaryDirectory() as tmp:
        os.environ.update(PYFORIX_HOME=tmp, PYFORIX_OTEL="1")
        with tracer.start_as_current_span("request") as span:
            context = span.get_span_context()
            with TestClient(monitor.fastapi(api), raise_server_exceptions=False) as client:
                assert client.get("/").status_code == 500
            assert flask.test_client().get("/").status_code == 503
            assert Client().get("/").status_code == 500
        rows = search_sessions(f"{context.trace_id:032x}")
        assert monitor.errors == 0 and len(rows) == 3
        names = set()
        for row in rows:
            assert row["status"] == "failed"
            assert row["context"]["span_id"] == f"{context.span_id:016x}"
            with reader(folder_for(row["id"])) as db:
                assert db.execute("SELECT count(*) FROM variable_changes").fetchone()[0] == 0
                assert not db.execute(
                    "SELECT 1 FROM sources WHERE content_text IS NOT NULL"
                ).fetchone()
                names.update(r[0] for r in db.execute("SELECT function_name FROM frames"))
        assert {"api_failure", "flask_failure", "django_failure"} <= names
        print("FastAPI, Flask, Django and active OpenTelemetry span verified")


if __name__ == "__main__":
    check()
