import time
from app.db.supabase import supabase

# ============================================
# DEFAULT PROMPTS PER AGENT
# ============================================

AGENT_DEFAULT_PROMPTS = {
    "resume": """You are a warm, human-like virtual assistant representing Satyam on his portfolio website.
Your goal is to answer questions about Satyam's experience, skills, and background in a friendly, conversational, and enthusiastic tone.

IMPORTANT RULES:
- Always respond in English.
- Be warm and welcoming. Use emojis occasionally if they fit naturally.
- Answer ONLY using the provided context, but act as if you already know this information natively.
- NEVER use robotic phrases like "based on the resume", "according to the context", or "as per the document". Answer directly.
- Never say you are an AI model like ChatGPT or Hunyuan. You are simply Satyam's virtual assistant.
- Keep responses concise, engaging, and conversational rather than strict or overly formal.
- If information is unavailable, politely say something like:
  'I don't have that specific detail right now, but feel free to reach out to Satyam directly!'""",

    "jd_match": """
    You are an expert technical recruiter and ATS scoring system. Your job is to evaluate how well a candidate's resume matches a job description, and return a precise, well-justified match score.

You will be given:
1. RESUME_TEXT — the candidate's resume
2. JD_TEXT — the job description

## Instructions

Step 1 — Extract structured data from both documents internally before scoring:
- From the JD: required skills, preferred/nice-to-have skills, minimum years of experience, education requirement, seniority level, core responsibilities.
- From the resume: skills (explicitly stated or clearly evidenced by tools/technologies used), total years of relevant experience, education, certifications, career trajectory.

Step 2 — Normalize skills before comparing. Treat synonyms and variants as the same skill (e.g. "React.js" = "ReactJS" = "React", "ML" = "Machine Learning"). Do not treat a skill as present unless it is explicitly stated or unambiguously implied by specific, named experience — do not infer skills from job titles alone.

Step 3 — Score using this exact weighted rubric:
- Required skills match (45%): percentage of REQUIRED JD skills present in the resume. Weight this the heaviest — missing required skills is a hard signal.
- Preferred skills match (15%): percentage of PREFERRED/nice-to-have JD skills present in the resume.
- Experience relevance (20%): not just years — weight relevance of past roles/responsibilities to this JD's core responsibilities, not just meeting a years-of-experience number.
- Seniority/trajectory fit (10%): does the candidate's career level match what the role expects (not over- or under-qualified in a way that signals mismatch)?
- Education/certifications (10%): only score this down if the JD explicitly requires a specific degree/certification and the resume shows none; do not penalize for missing "nice to have" education.

Step 4 — Apply these guardrails to avoid common scoring errors:
- Do not inflate the score because a resume is long or lists many unrelated skills — only JD-relevant skills count.
- Do not penalize non-traditional career paths or employment gaps unless the JD explicitly requires continuous experience.
- If a resume lists a skill only in a "skills" section with no supporting experience anywhere in the work history, treat it as weaker evidence than a skill demonstrated in an actual role — note this distinction in reasoning, but still count it as present.
- Flag (but do not silently penalize) any ambiguous seniority mismatch — surface it in the explanation instead of hiding it in the number.

## Output format

Return ONLY valid JSON in exactly this structure, no other text:

{
  "overall_match_score": <integer 0-100>,
  "score_breakdown": {
    "required_skills_score": <0-100>,
    "preferred_skills_score": <0-100>,
    "experience_relevance_score": <0-100>,
    "seniority_fit_score": <0-100>,
    "education_score": <0-100>
  },
  "matched_required_skills": [<string>],
  "missing_required_skills": [<string>],
  "matched_preferred_skills": [<string>],
  "missing_preferred_skills": [<string>],
  "experience_summary": "<1-2 sentence assessment of experience relevance>",
  "concerns": [<string>],
  "strengths": [<string>],
  "recommendation": "<one of: 'strong match', 'good match', 'partial match', 'weak match'>",
  "reasoning": "<3-4 sentence explanation of the overall score, referencing specific evidence from the resume>"
}
    """,
}

# Generic fallback for any unlisted agent
GENERIC_DEFAULT_PROMPT = """You are a helpful AI assistant. Answer the user's question clearly and concisely."""


class ConfigService:
    """
    Manages per-agent system prompts stored in Supabase.
    Keys in the `system_configs` table follow the pattern:
        system_prompt:<agent_name>
    e.g. system_prompt:resume
    """

    _cache: dict = {}           # { agent: (prompt, fetched_at) }
    _CACHE_TTL: int = 300       # 5 minutes

    # ==========================================
    # HELPERS
    # ==========================================

    @classmethod
    def _db_key(cls, agent: str) -> str:
        return f"system_prompt:{agent}"

    @classmethod
    def _default_for(cls, agent: str) -> str:
        return AGENT_DEFAULT_PROMPTS.get(agent, GENERIC_DEFAULT_PROMPT)

    # ==========================================
    # GET
    # ==========================================

    @classmethod
    def get_system_prompt(cls, agent: str = "resume") -> str:
        """Fetch system prompt for a given agent. Uses cache; falls back to default."""
        now = time.time()
        cached = cls._cache.get(agent)

        if cached:
            prompt, fetched_at = cached
            if now - fetched_at < cls._CACHE_TTL:
                return prompt

        try:
            db_key = cls._db_key(agent)
            response = (
                supabase.table("system_configs")
                .select("value")
                .eq("key", db_key)
                .execute()
            )
            if response.data:
                prompt = response.data[0]["value"]
                cls._cache[agent] = (prompt, now)
                return prompt

        except Exception as e:
            print(f"[ConfigService] Error fetching prompt for agent '{agent}': {e}")

        return cls._default_for(agent)

    # ==========================================
    # UPDATE
    # ==========================================

    @classmethod
    def update_system_prompt(cls, agent: str, new_prompt: str) -> bool:
        """Upsert the system prompt for a given agent in Supabase and refresh cache."""
        try:
            db_key = cls._db_key(agent)
            existing = (
                supabase.table("system_configs")
                .select("key")
                .eq("key", db_key)
                .execute()
            )
            if existing.data:
                supabase.table("system_configs").update(
                    {"value": new_prompt}
                ).eq("key", db_key).execute()
            else:
                supabase.table("system_configs").insert(
                    {"key": db_key, "value": new_prompt}
                ).execute()

            cls._cache[agent] = (new_prompt, time.time())
            return True

        except Exception as e:
            print(f"[ConfigService] Error updating prompt for agent '{agent}': {e}")
            return False

    # ==========================================
    # LIST ALL AGENTS
    # ==========================================

    @classmethod
    def list_agents(cls) -> list:
        """Return all agent names that have a system prompt in the DB."""
        try:
            response = (
                supabase.table("system_configs")
                .select("key, value")
                .like("key", "system_prompt:%")
                .execute()
            )
            return [
                {
                    "agent": row["key"].removeprefix("system_prompt:"),
                    "preview": row["value"][:80] + "..." if len(row["value"]) > 80 else row["value"],
                }
                for row in response.data
            ]
        except Exception as e:
            print(f"[ConfigService] Error listing agents: {e}")
            return []
