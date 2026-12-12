from __future__ import annotations
import uuid
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError


def err(code: str, message: str, status: int) -> HTTPException:
    return HTTPException(status, detail={"error": {"code": code, "message": message}})
