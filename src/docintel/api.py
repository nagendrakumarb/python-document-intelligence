"""Optional FastAPI adapter. Install with the 'api' extra."""

from fastapi import FastAPI, HTTPException

from docintel.core import DocumentIntelligence
from docintel.errors import DocumentIntelligenceError

app = FastAPI(title="Python Document Intelligence", version="0.1.0")
_service = DocumentIntelligence()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/formats")
def formats() -> dict[str, list[str]]:
    return {"extensions": list(_service.supported_extensions)}


@app.post("/v1/extract")
def extract(path: str) -> dict[str, object]:
    try:
        return _service.extract(path).to_dict()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (DocumentIntelligenceError, IsADirectoryError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
