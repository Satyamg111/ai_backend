from app.graphs.jd_match_graph import (
    add_message,
    build_jd_match_messages,
    jd_match_llm,
)


def _format_sse_data(content: str) -> str:
    """Format multi-line content as a valid SSE data frame."""
    lines = content.split("\n")
    return "".join(f"data: {line}\n" for line in lines) + "\n"


async def stream_jd_match_response(
    resume_text: str,
    jd_text: str,
    session_id: str,
    metadata_out: dict = None,
):
    messages = build_jd_match_messages(
        resume_text=resume_text,
        jd_text=jd_text,
        session_id=session_id,
    )

    full_response = ""

    async for chunk in jd_match_llm.astream(messages):
        if chunk.content:
            full_response += chunk.content
            yield _format_sse_data(chunk.content)

        if metadata_out is not None and hasattr(chunk, "usage_metadata") and chunk.usage_metadata:
            metadata_out["input_tokens"] = chunk.usage_metadata.get("input_tokens", 0)
            metadata_out["output_tokens"] = chunk.usage_metadata.get("output_tokens", 0)

    if metadata_out is not None:
        metadata_out["response_length"] = len(full_response)

    # Save the streamed response to chat history
    add_message(
        session_id,
        f"[JD Match] {jd_text[:200]}",
        full_response,
    )
