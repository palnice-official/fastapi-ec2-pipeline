import os

from fastapi import FastAPI

# The pipeline sets APP_VERSION to the git commit SHA, so a deploy can prove
# which version is actually running. Locally it is just "dev".
APP_VERSION = os.getenv("APP_VERSION", "dev")

app = FastAPI(title="fastapi-ec2-pipeline", version=APP_VERSION)


@app.get("/")
def root():
    return {"service": "fastapi-ec2-pipeline", "version": APP_VERSION}


@app.get("/health")
def health():
    return {"status": "ok", "version": APP_VERSION}


@app.get("/greet/{name}")
def greet(name: str):
    return {"message": f"Hello, {name}!"}
