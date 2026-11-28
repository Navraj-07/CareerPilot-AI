import json

import requests
from django.conf import settings

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = getattr(settings, "CAREER_OLLAMA_MODEL", "qwen2.5:3b")


class OllamaGenerationError(Exception):
    def __init__(self, message, *, retryable=False):
        super().__init__(message)
        self.retryable = retryable


FREE_RESOURCES = {
    "python": ["Official Python tutorial", "Exercism Python track"],
    "data": ["Kaggle Learn", "pandas getting-started guides"],
    "web": ["MDN Web Docs", "Django documentation"],
    "general": ["Official framework documentation", "GitHub Skills"],
}


def generate_json(prompt, timeout=120, *, raise_errors=False, options=None, response_format="json"):
    payload = {
        "model": MODEL,
        "prompt": prompt,
        "format": response_format,
        "stream": False,
    }
    if options:
        payload["options"] = options
    try:
        response = requests.post(
            OLLAMA_URL,
            json=payload,
            timeout=timeout,
        )
        response.raise_for_status()
    except requests.ConnectTimeout as exc:
        message = f"Connection to Ollama at http://localhost:11434 timed out. Start or check the local Ollama service."
        if raise_errors:
            raise OllamaGenerationError(message) from exc
        return None
    except requests.ReadTimeout as exc:
        message = "Ollama is still processing; the request exceeded its response timeout. Try again with less input if this persists."
        if raise_errors:
            raise OllamaGenerationError(message) from exc
        return None
    except requests.ConnectionError as exc:
        message = f"Could not connect to Ollama at http://localhost:11434. Start the local Ollama service and try again."
        if raise_errors:
            raise OllamaGenerationError(message) from exc
        return None
    except requests.HTTPError as exc:
        response = exc.response
        try:
            error = response.json().get("error", "") if response is not None else ""
        except (ValueError, TypeError, AttributeError):
            error = ""
        if "model" in error.lower() and "not found" in error.lower():
            message = f"Ollama model '{MODEL}' is not installed. Run `ollama pull {MODEL}` and try again."
        else:
            message = f"Ollama rejected the request: {error or exc}"
        if raise_errors:
            raise OllamaGenerationError(message) from exc
        return None
    except requests.RequestException as exc:
        message = f"Ollama request failed: {exc}"
        if raise_errors:
            raise OllamaGenerationError(message) from exc
        return None

    try:
        payload = response.json()
        if not isinstance(payload, dict):
            raise ValueError("Ollama returned an unexpected response format.")
        done_reason = payload.get("done_reason")
        if raise_errors and (
            payload.get("done") is False
            or isinstance(done_reason, str) and done_reason.casefold() in {"length", "max_tokens"}
        ):
            raise OllamaGenerationError(
                f"Ollama stopped before completing the response (finish reason: {done_reason or 'incomplete'}).",
                retryable=True,
            )
        content = payload.get("response")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Ollama returned an empty response.")
        result = json.loads(content)
    except (ValueError, TypeError) as exc:
        if raise_errors:
            raise OllamaGenerationError(
                f"Could not parse Ollama's JSON response: {exc}",
                retryable=True,
            ) from exc
        return None
    if not isinstance(result, dict):
        if raise_errors:
            raise OllamaGenerationError("Ollama returned JSON, but it was not an object.", retryable=True)
        return None
    return result


def _valid_roadmap(data):
    weeks = data.get("weeks") if isinstance(data, dict) else None
    if not isinstance(weeks, list) or len(weeks) != 4:
        return False
    for week in weeks:
        if not isinstance(week, dict):
            return False
        if not all(isinstance(week.get(key), str) and week[key].strip() for key in ("objective", "outcome")):
            return False
        if any(not isinstance(week.get(key), list) or not week[key] for key in ("topics", "tasks", "resources")):
            return False
        if any(not isinstance(item, str) or not item.strip() for key in ("topics", "tasks", "resources") for item in week[key]):
            return False
    return True


def _fallback_roadmap(analysis):
    missing = analysis.get("missing_skills", [])
    role = analysis["role"]
    focus = missing[:3] or [role]
    resource_set = FREE_RESOURCES["data"] if role == "Data Analyst" else (
        FREE_RESOURCES["web"] if role in {"Frontend Developer", "Full Stack Developer"} else FREE_RESOURCES["python"]
    )
    return {"weeks": [
        {"objective": "Build a reliable foundation", "topics": focus, "tasks": [
            f"Study the fundamentals of {focus[0]}", "Write concise notes and examples", "Complete five focused practice exercises"
        ], "outcome": "A small set of tested examples for the first skill gap", "resources": resource_set},
        {"objective": "Apply the skills in context", "topics": focus[:2], "tasks": [
            "Complete a guided exercise using the target stack", "Add input validation and error handling", "Review the implementation against official documentation"
        ], "outcome": "A working feature with a short explanation", "resources": resource_set},
        {"objective": "Create a portfolio artifact", "topics": focus, "tasks": [
            "Build a role-relevant mini-project", "Add tests or a documented validation checklist", "Write a README describing decisions and limitations"
        ], "outcome": f"A documented {role} project ready to publish", "resources": ["GitHub Skills", *resource_set[:1]]},
        {"objective": "Consolidate and communicate", "topics": analysis.get("interview_topics", [])[:3] or ["Project explanation"], "tasks": [
            "Explain the project design aloud in five minutes", "Answer three role-specific practice questions", "Choose the next skill gap based on your results"
        ], "outcome": "A recorded project walkthrough and next-step checklist", "resources": ["Official documentation", "GitHub Skills"]},
    ]}


def create_roadmap(analysis, github=None):
    profile_context = ", ".join(analysis.get("sections", {}).get("projects", "").splitlines()[:5])
    github_context = ", ".join(repo.get("name", "") for repo in (github or {}).get("top_repos", [])[:4])
    prompt = f"""Create a realistic four-week learning roadmap for a student targeting {analysis['role']}.
Matched skills: {', '.join(analysis.get('matched_skills', [])) or 'None detected'}.
Missing required skills: {', '.join(analysis.get('missing_skills', [])) or 'None detected'}.
Existing resume projects: {profile_context or 'No project section detected'}.
Public GitHub projects: {github_context or 'Not connected'}.
Return JSON only with this exact shape: {{"weeks":[{{"objective":"...","topics":["..."],"tasks":["..."],"outcome":"...","resources":["free resource title"]}}]}}.
Include exactly four weeks, at least two practical tasks per week, and only real free resource names. Never include URLs. Do not claim this predicts employment."""
    roadmap = generate_json(prompt)
    if _valid_roadmap(roadmap):
        resource_set = FREE_RESOURCES["data"] if analysis["role"] == "Data Analyst" else (
            FREE_RESOURCES["web"] if analysis["role"] in {"Frontend Developer", "Full Stack Developer"} else FREE_RESOURCES["python"]
        )
        for week in roadmap["weeks"]:
            week["resources"] = resource_set
        return {"source": "Ollama · " + MODEL, **roadmap}
    return {"source": "Built-in free fallback (local AI unavailable or returned invalid data)", **_fallback_roadmap(analysis)}
