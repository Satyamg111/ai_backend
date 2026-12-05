# ============================================
# FILE:
# app/graphs/jd_match_graph.py
# ============================================

from typing import TypedDict

from langgraph.graph import (
    StateGraph,
    END
)

from langchain_core.messages import (
    HumanMessage,
    AIMessage,
    SystemMessage
)

from app.llm.openrouter import llm
from app.db.supabase import supabase
from app.services.config_service import ConfigService

# Deterministic LLM binding for structured JD-match scoring
jd_match_llm = llm.bind(temperature=0.0)


def get_chat_history(session_id: str):

    if not session_id:
        return []

    response = supabase.table(
        "chat_history"
    ).select("*").eq(
        "session_id", session_id
    ).order(
        "created_at", desc=True
    ).limit(10).execute()

    return response.data


def add_message(session_id: str, question: str, answer: str):

    if not session_id:
        return

    supabase.table("chat_history").insert({
        "session_id": session_id,
        "user_message": question,
        "assistant_message": answer
    }).execute()


def build_jd_match_messages(
    resume_text: str,
    jd_text: str,
    session_id: str = "",
) -> list:
    """Build the LangChain message list for JD match analysis."""
    history = get_chat_history(session_id)

    system_prompt = ConfigService.get_system_prompt(agent="jd_match")
    messages = [SystemMessage(content=system_prompt)]

    for msg in reversed(history):
        user_message = msg.get("user_message")
        assistant_message = msg.get("assistant_message")

        if user_message:
            messages.append(HumanMessage(content=user_message))
        if assistant_message:
            messages.append(AIMessage(content=assistant_message))

    final_prompt = f"""RESUME_TEXT:
<resume>
{resume_text}
</resume>

JD_TEXT:
<job_description>
{jd_text}
</job_description>

Please analyze how well this resume matches the job description."""

    messages.append(HumanMessage(content=final_prompt))
    return messages


# ============================================
# LANGGRAPH STATE
# ============================================

class JDMatchState(TypedDict):

    resume_text: str
    jd_text: str
    answer: str
    session_id: str
    input_tokens: int
    output_tokens: int


# ============================================
# ANALYZE NODE
# ============================================

async def analyze(state: JDMatchState):

    resume_text = state.get("resume_text", "")
    jd_text = state.get("jd_text", "")
    session_id = state.get("session_id", "")

    messages = build_jd_match_messages(
        resume_text=resume_text,
        jd_text=jd_text,
        session_id=session_id,
    )

    response = await jd_match_llm.ainvoke(messages)
    answer = response.content

    input_tokens = 0
    output_tokens = 0

    if hasattr(response, "usage_metadata") and response.usage_metadata:
        input_tokens = response.usage_metadata.get("input_tokens", 0)
        output_tokens = response.usage_metadata.get("output_tokens", 0)

    add_message(
        session_id,
        f"[JD Match] {jd_text[:200]}",
        answer,
    )

    return {
        "answer": answer,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }


# ============================================
# BUILD GRAPH
# ============================================

graph = StateGraph(JDMatchState)

graph.add_node("analyze", analyze)

graph.set_entry_point("analyze")

graph.add_edge("analyze", END)

# ============================================
# COMPILE GRAPH
# ============================================

jd_match_graph = graph.compile()
