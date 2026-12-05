import time
import uuid
import fitz

from typing import Optional

from fastapi import (
    APIRouter,
    Request,
    UploadFile,
    File,
    Form,
    HTTPException,
)

from fastapi.responses import StreamingResponse

from app.graphs.jd_match_graph import jd_match_graph
from app.services.jd_match_stream_service import stream_jd_match_response
from app.services.usage_service import UsageTracker

router = APIRouter()

MAX_PDF_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB

# ============================================
# HELPERS
# ============================================


def extract_text_from_pdf(file_bytes: bytes, filename: str) -> str:
    """Extract text from PDF bytes using PyMuPDF."""
    try:
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            text = "".join(page.get_text() for page in doc)

        if not text.strip():
            raise HTTPException(
                status_code=400,
                detail=f"Could not extract text from {filename}. The PDF may be image-based.",
            )

        return text

    except HTTPException:
        raise

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"PDF processing failed for {filename}: {str(e)}",
        )


async def _read_pdf_upload(upload: UploadFile, label: str) -> str:
    """Validate, size-check, and extract text from an uploaded PDF file."""
    filename = upload.filename or ""
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=400,
            detail=f"{label} must be a PDF file.",
        )

    file_bytes = await upload.read()
    if len(file_bytes) > MAX_PDF_SIZE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"{label} exceeds maximum allowed size of 10 MB.",
        )

    return extract_text_from_pdf(file_bytes, filename)


async def _parse_jd_match_inputs(
    resume: UploadFile,
    jd_file: Optional[UploadFile],
    jd_text: Optional[str],
) -> tuple[str, str]:
    """Validate and extract (resume_text, jd_content) from request inputs."""
    has_jd_file = jd_file is not None and bool(jd_file.filename)
    has_jd_text = bool(jd_text and jd_text.strip())

    if not has_jd_file and not has_jd_text:
        raise HTTPException(
            status_code=400,
            detail="Provide either jd_file (PDF) or non-empty jd_text.",
        )

    resume_text = await _read_pdf_upload(resume, "Resume")

    if has_jd_file:
        jd_content = await _read_pdf_upload(jd_file, "JD file")
    else:
        jd_content = jd_text.strip()

    return resume_text, jd_content


# ============================================
# NORMAL JD MATCH
# ============================================


@router.post("")
async def jd_match(
    req: Request,
    resume: UploadFile = File(...),
    jd_file: Optional[UploadFile] = File(None),
    jd_text: Optional[str] = Form(None),
    session_id: Optional[str] = Form(None),
):
    """
    Match a resume (PDF) against a job description.
    - resume: PDF file (required)
    - jd_file: JD as PDF file (optional)
    - jd_text: JD as plain text (optional)
    At least one of jd_file or jd_text must be provided.
    """
    start = time.time()
    ip = req.client.host if req.client else "unknown"
    session_id = session_id or str(uuid.uuid4())

    resume_text, jd_content = await _parse_jd_match_inputs(resume, jd_file, jd_text)

    try:
        result = await jd_match_graph.ainvoke({
            "resume_text": resume_text,
            "jd_text": jd_content,
            "session_id": session_id,
        })

        elapsed = int((time.time() - start) * 1000)

        UsageTracker.log(
            session_id=session_id,
            ip_address=ip,
            user_message=jd_content[:200],
            response_length=len(result["answer"]),
            response_time_ms=elapsed,
            agent="jd_match",
            input_tokens=result.get("input_tokens", 0),
            output_tokens=result.get("output_tokens", 0),
        )

        return {
            "success": True,
            "response": result["answer"],
        }

    except Exception as e:
        elapsed = int((time.time() - start) * 1000)

        UsageTracker.log(
            session_id=session_id,
            ip_address=ip,
            user_message=jd_content[:200],
            response_length=0,
            response_time_ms=elapsed,
            agent="jd_match",
            status="error",
            error_message=str(e),
        )

        raise


# ============================================
# STREAM JD MATCH
# ============================================


@router.post("/stream")
async def stream_jd_match(
    req: Request,
    resume: UploadFile = File(...),
    jd_file: Optional[UploadFile] = File(None),
    jd_text: Optional[str] = Form(None),
    session_id: Optional[str] = Form(None),
):
    """
    Stream a resume-JD match analysis.
    Same inputs as POST /jd-match.
    """
    start = time.time()
    ip = req.client.host if req.client else "unknown"
    session_id = session_id or str(uuid.uuid4())

    resume_text, jd_content = await _parse_jd_match_inputs(resume, jd_file, jd_text)

    metadata_out = {}

    async def tracked_stream():
        try:
            async for chunk in stream_jd_match_response(
                resume_text,
                jd_content,
                session_id,
                metadata_out,
            ):
                yield chunk

            elapsed = int((time.time() - start) * 1000)

            UsageTracker.log(
                session_id=session_id,
                ip_address=ip,
                user_message=jd_content[:200],
                response_length=metadata_out.get("response_length", 0),
                response_time_ms=elapsed,
                agent="jd_match",
                input_tokens=metadata_out.get("input_tokens", 0),
                output_tokens=metadata_out.get("output_tokens", 0),
            )

        except Exception as e:
            elapsed = int((time.time() - start) * 1000)

            UsageTracker.log(
                session_id=session_id,
                ip_address=ip,
                user_message=jd_content[:200],
                response_length=0,
                response_time_ms=elapsed,
                agent="jd_match",
                status="error",
                error_message=str(e),
            )

            yield f"event: error\ndata: {str(e)}\n\n"

    return StreamingResponse(
        tracked_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
