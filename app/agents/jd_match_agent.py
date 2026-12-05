from app.graphs.jd_match_graph import jd_match_graph


class JDMatchAgent:

    async def run(self, message: str, resume_text: str = "", session_id: str = "") -> str:
        if not resume_text.strip():
            raise ValueError("resume_text is required for JDMatchAgent.")

        result = await jd_match_graph.ainvoke({
            "resume_text": resume_text,
            "jd_text": message,
            "session_id": session_id,
        })

        return result["answer"]
