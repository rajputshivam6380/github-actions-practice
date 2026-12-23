
# For GitHub Actions Testing
# Hello Shivam

from fastapi import FastAPI

app = FastAPI(
    title="FinSmart Backend",
    version="1.0.0"
)


@app.get("/")
def home():
    return {
        "message": "Welcome to FinSmart Backend"
    }


@app.get("/health")
def health_check():
    return {
        "status": "success",
        "message": "Application is running"
    }


@app.get("/hello")
def hello():
    return {
        "message": "Hello Shivam!"
    }
