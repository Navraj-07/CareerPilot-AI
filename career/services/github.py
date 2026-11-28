import re
import logging
from collections import Counter
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache

from .matching import ROLE_PROFILES

logger = logging.getLogger(__name__)


class GitHubRateLimitError(ValueError):
    """GitHub rejected the request because the public API quota is exhausted."""

    def __init__(self, message, *, resource="core", limit=None, remaining=None, reset=None, secondary=False):
        super().__init__(message)
        self.resource = resource
        self.limit = limit
        self.remaining = remaining
        self.reset = reset
        self.secondary = secondary


class GitHubNetworkError(ConnectionError):
    """GitHub could not be reached or returned a transport-level failure."""


class GitHubResponseError(ValueError):
    """GitHub returned an invalid or otherwise unusable response."""

API = "https://api.github.com"
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
MAX_REPOSITORIES = 30
MAX_FILES_PER_REPOSITORY = 40
MAX_FILE_BYTES = 120_000
SKILL_ALIASES = {"node.js": ("node.js", "nodejs"), "scikit-learn": ("scikit-learn", "sklearn"), "rest api": ("rest api", "restful"), "machine learning": ("machine learning", "ml"), "deep learning": ("deep learning",), "power bi": ("power bi",), "c++": ("c++",), "typescript": ("typescript",), "javascript": ("javascript",), "python": ("python",), "java": ("java",), "php": ("php",), "sql": ("sql",), "django": ("django",), "flask": ("flask",), "react": ("react",), "express": ("express",), "bootstrap": ("bootstrap",), "mysql": ("mysql",), "postgresql": ("postgresql",), "sqlite": ("sqlite",), "mongodb": ("mongodb",), "firebase": ("firebase",), "pandas": ("pandas",), "numpy": ("numpy",), "tensorflow": ("tensorflow",), "pytorch": ("pytorch",), "nlp": ("nlp", "natural language"), "git": ("git",), "github": ("github",), "html": ("html",), "css": ("css",), "docker": ("docker",), "testing": ("pytest", "unittest", "test_")}


def normalize_username(value):
    value = (value or "").strip()
    if "github.com" in value.lower():
        path = urlparse(value if value.startswith(("http://", "https://")) else "https://" + value).path.strip("/")
        parts = path.split("/")
        if len(parts) != 1:
            raise ValueError("Enter a GitHub profile URL, not a repository URL.")
        value = parts[0]
    if not USERNAME_PATTERN.fullmatch(value):
        raise ValueError("Enter a valid public GitHub username or profile URL.")
    return value


def _get_json(url, params=None, *, allow_quota_response=False):
    headers = {"Accept": "application/vnd.github+json"}
    token = getattr(settings, "GITHUB_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.get(url, params=params, headers=headers, timeout=10)
    except requests.RequestException as exc:
        logger.exception("GitHub request failed: url=%s params=%s", url, params)
        raise GitHubNetworkError("GitHub could not be reached. Check the connection and try again.") from exc
    resource = response.headers.get("X-RateLimit-Resource") or ("search" if "/search/" in url else "core")
    remaining = response.headers.get("X-RateLimit-Remaining")
    limit = response.headers.get("X-RateLimit-Limit")
    reset = response.headers.get("X-RateLimit-Reset")
    if remaining is not None:
        cache.set(f"career-github-quota-{resource}", {"limit": limit, "remaining": remaining, "reset": reset}, 60)
    response_text = response.text if isinstance(getattr(response, "text", ""), str) else ""
    secondary = response.status_code == 429 or (response.status_code == 403 and "secondary rate limit" in response_text.lower())
    if response.status_code in {403, 429} and (remaining == "0" or secondary) and not allow_quota_response:
        logger.error("GitHub API quota blocked: url=%s status=%s resource=%s limit=%s remaining=%s reset=%s secondary=%s", url, response.status_code, resource, limit, remaining, reset, secondary)
        raise GitHubRateLimitError("GitHub's API rate limit is temporarily exhausted. Try again later.", resource=resource, limit=limit, remaining=remaining, reset=reset, secondary=secondary)
    if response.status_code == 401:
        logger.error("GitHub rejected the configured token: url=%s", url)
        raise GitHubResponseError("The configured GitHub token is invalid or expired.")
    if response.status_code == 403:
        logger.error("GitHub denied access: url=%s", url)
        raise GitHubResponseError("GitHub denied this request. Check the token permissions.")
    if response.status_code == 404:
        raise GitHubResponseError("GitHub username or repository was not found.")
    try:
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        logger.exception("GitHub returned an HTTP error: url=%s status=%s", url, response.status_code)
        raise GitHubResponseError("GitHub could not return this public profile right now.") from exc
    except ValueError as exc:
        logger.exception("GitHub returned invalid JSON: url=%s status=%s", url, response.status_code)
        raise GitHubResponseError("GitHub returned an unreadable response.") from exc


def _cached_json(url, params=None):
    # Include only authentication state, never the token itself, so switching
    # between authenticated and anonymous clients cannot reuse the wrong cache.
    auth_state = "authenticated" if getattr(settings, "GITHUB_TOKEN", "") else "anonymous"
    key = "career-github-" + auth_state + "-" + re.sub(r"[^a-zA-Z0-9]+", "-", url + repr(params))
    resource = "search" if "/search/" in url else "core"
    quota = cache.get(f"career-github-quota-{resource}")
    if isinstance(quota, dict) and str(quota.get("remaining")) == "0":
        raise GitHubRateLimitError("GitHub's API rate limit is temporarily exhausted. Try again later.", resource=resource, limit=quota.get("limit"), remaining=quota.get("remaining"), reset=quota.get("reset"))
    value = cache.get(key)
    if value is None:
        value = _get_json(url, params)
        cache.set(key, value, 300)
    return value


def get_github_rate_limit():
    """Return safe GitHub quota diagnostics without exposing credentials."""
    configured = bool(getattr(settings, "GITHUB_TOKEN", ""))
    payload = _get_json(f"{API}/rate_limit", allow_quota_response=True)
    core = payload.get("resources", {}).get("core", {}) if isinstance(payload, dict) else {}
    remaining = core.get("remaining")
    limit = core.get("limit")
    reset = core.get("reset")
    return {
        "token_configured": configured,
        "token_recognized": bool(configured and isinstance(limit, int) and limit > 60),
        "remaining": remaining,
        "limit": limit,
        "reset": reset,
        "resources": payload.get("resources", {}) if isinstance(payload, dict) else {},
        "endpoint": f"{API}/rate_limit",
    }


def _skill_evidence(text, repo_name, path, source):
    lowered = text.lower()
    found = []
    for skill, aliases in SKILL_ALIASES.items():
        if any(re.search(rf"(?<!\w){re.escape(alias.lower())}(?!\w)", lowered) for alias in aliases):
            found.append({"skill": skill, "source": source, "confidence": 90 if source == "source_code" else 70, "evidence": [{"repository": repo_name, "file": path, "reason": f"Matched {skill} in {source.replace('_', ' ')}."}]})
    return found


def extract_skill_evidence(repositories):
    evidence = {}
    for repo in repositories:
        for item in repo.get("evidence", []):
            evidence.setdefault((item["skill"], item["source"]), []).extend(item["evidence"])
    return [{"skill": skill, "source": source, "confidence": 90 if source == "source_code" else 70, "evidence": details[:5]} for (skill, source), details in sorted(evidence.items())]


def calculate_authenticity_evidence(repo):
    """Summarize public development evidence; this is not an authorship detector."""
    dimensions = repo.get("dimensions") if isinstance(repo.get("dimensions"), dict) else {}
    weights = {"commit_history": 20, "code_quality": 20, "implementation_depth": 25, "documentation": 15, "testing": 10, "ownership": 10}
    available = {}
    for name in weights:
        dimension = dimensions.get(name)
        if not isinstance(dimension, dict):
            continue
        # A dimension with an explicit score from older saved analyses remains
        # compatible; a newly-created unavailable dimension must opt in with
        # available=True and a real score.
        is_available = dimension.get("available", "score" in dimension and dimension.get("score") is not None)
        score = dimension.get("score")
        if not is_available or score is None:
            continue
        try:
            available[name] = max(0, min(100, int(score)))
        except (TypeError, ValueError):
            continue
    score = round(sum(value * weights[name] for name, value in available.items()) / sum(weights[name] for name in available)) if available else None
    category = "Strong development evidence" if score is not None and score >= 80 else "Good development evidence" if score is not None and score >= 60 else "Limited development evidence" if score is not None and score >= 40 else "Insufficient development evidence"
    return {"score": score, "category": category if score is not None else "Unavailable", "weights": weights, "dimensions": dimensions, "calculation": "Weighted average of available dimension scores; unavailable dimensions are excluded rather than treated as zero.", "disclaimer": "This score summarizes public development evidence. It is not proof of human authorship or AI generation."}


def _unavailable_dimensions(reason="Evidence was unavailable from the public GitHub response."):
    labels = {
        "commit_history": "Commit history", "code_quality": "Code quality", "implementation_depth": "Implementation depth",
        "documentation": "Documentation consistency", "testing": "Testing evidence", "ownership": "Project ownership evidence",
    }
    return {key: {"score": None, "available": False, "evidence": [reason], "label": label} for key, label in labels.items()}


def _extract_symbols(content):
    symbols = []
    for pattern in (r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)", r"^\s*class\s+([A-Za-z_]\w*)"):
        symbols.extend(re.findall(pattern, content, flags=re.MULTILINE))
    return sorted(set(symbols))[:20]


def _quality_observations(files, source_files):
    names = [item.get("path", "") for item in source_files]
    observations = []
    if any("test" in name.lower() for name in names):
        observations.append("Test-related files are present in the inspected public tree.")
    else:
        observations.append("No test-named file was found in the bounded public file sample; this is not proof that tests do not exist.")
    if len(names) > 1:
        observations.append(f"The repository exposes {len(names)} inspectable text files in the bounded sample.")
    if any(name.lower().endswith((".env", ".env.example")) for name in names):
        observations.append("Environment configuration files were present; secrets were excluded from processing.")
    return observations


def _repo_summary(repo):
    return {"name": repo.get("name"), "description": repo.get("description") or "No description provided", "language": repo.get("language") or "Not specified", "stars": repo.get("stargazers_count", 0), "forks": repo.get("forks_count", 0), "updated_at": repo.get("updated_at"), "pushed_at": repo.get("pushed_at"), "created_at": repo.get("created_at"), "url": repo.get("html_url"), "fork": bool(repo.get("fork")), "owner_login": (repo.get("owner") or {}).get("login"), "parent": repo.get("parent"), "source": repo.get("source"), "default_branch": repo.get("default_branch"), "relevance": 0}


def fetch_repository_for_originality(username, repository):
    """Fetch a bounded public source snapshot for an on-demand originality scan."""
    repo = _cached_json(f"{API}/repos/{username}/{repository}")
    import base64
    def read_files(owner, name, language):
        result = []
        contents = _cached_json(f"{API}/repos/{owner}/{name}/contents", {"per_page": MAX_FILES_PER_REPOSITORY})
        for item in contents if isinstance(contents, list) else []:
            path = item.get("path", "")
            if item.get("type") != "file" or item.get("size", 0) > MAX_FILE_BYTES or path.lower().startswith(".env"):
                continue
            if not any(path.lower().endswith(ext) for ext in (".py", ".js", ".ts", ".java", ".php", ".sql", ".html", ".css", ".json", ".yml", ".yaml", ".md", ".txt")):
                continue
            try:
                blob = _cached_json(f"{API}/repos/{owner}/{name}/contents/{path}")
                result.append({"path": path, "size": item.get("size", 0), "content": base64.b64decode(blob.get("content", "")).decode("utf-8", "ignore")[:MAX_FILE_BYTES], "language": language or ""})
            except (ConnectionError, ValueError, KeyError, TypeError, AttributeError, UnicodeError):
                logger.exception("Source file could not be read: repository=%s/%s path=%s", owner, name, path)
                continue
        return result
    source_contents = read_files(username, repository, repo.get("language"))
    commits = _cached_json(f"{API}/repos/{username}/{repository}/commits", {"per_page": 20})
    repo["source_contents"] = source_contents
    parent = repo.get("parent") or repo.get("source")
    if isinstance(parent, dict) and parent.get("full_name"):
        parent_owner, parent_name = parent["full_name"].split("/", 1)
        repo["comparison_contents"] = read_files(parent_owner, parent_name, parent.get("language"))
    repo["recent_commits"] = [{"sha": item.get("sha"), "author": (item.get("author") or {}).get("login"), "date": ((item.get("commit") or {}).get("author") or {}).get("date"), "message": ((item.get("commit") or {}).get("message") or "").splitlines()[0]} for item in commits if isinstance(item, dict)] if isinstance(commits, list) else []
    return repo


def fetch_github_profile(username, role=None, include_analysis=False):
    username = normalize_username(username)
    get_json = _cached_json if include_analysis else _get_json
    user = get_json(f"{API}/users/{username}")
    repos = get_json(f"{API}/users/{username}/repos", {"per_page": 100, "sort": "updated", "type": "owner"})
    if not isinstance(user, dict) or not isinstance(repos, list):
        raise ValueError("GitHub returned an unexpected response.")
    languages = Counter(repo.get("language") for repo in repos if repo.get("language"))
    profile = ROLE_PROFILES.get(role, {})
    relevant_terms = set(profile.get("required", []) + profile.get("preferred", []))
    normalized = [_repo_summary(repo) for repo in repos]
    for item, raw in zip(normalized, repos):
        haystack = f"{raw.get('name', '')} {raw.get('description') or ''} {raw.get('language') or ''}".lower()
        item["relevance"] = sum(bool(re.search(rf"(?<!\w){re.escape(term.lower())}(?!\w)", haystack)) for term in relevant_terms)
    normalized.sort(key=lambda item: (item["relevance"], item["updated_at"] or ""), reverse=True)
    recognized = set(SKILL_ALIASES) | {term.lower() for p in ROLE_PROFILES.values() for term in p["required"] + p["preferred"]}
    portfolio_skills = sorted({skill for skill in recognized if any(re.search(rf"(?<!\w){re.escape(skill)}(?!\w)", (r.get("description") or "").lower()) for r in repos)})
    result = {"name": user.get("name") or username, "username": username, "avatar": user.get("avatar_url"), "bio": user.get("bio") or "No bio available", "public_repos": user.get("public_repos", 0), "followers": user.get("followers", 0), "following": user.get("following", 0), "created_at": user.get("created_at"), "profile_url": user.get("html_url"), "languages": dict(languages), "portfolio_skills": portfolio_skills, "portfolio_skills_source": "Explicit mentions in public repository descriptions only; language metadata is not treated as proficiency.", "top_repos": normalized[:6], "repository_count": user.get("public_repos", len(repos)), "analyzed_repository_count": len(repos), "total_stars": sum(r["stars"] for r in normalized), "total_forks": sum(r["forks"] for r in normalized), "role": role or "", "portfolio_summary": f"{len(repos)} public repositories, {len(languages)} primary languages, {sum(r['stars'] for r in normalized)} stars and {sum(r['forks'] for r in normalized)} forks."}
    if include_analysis:
        result["analysis"] = analyze_repositories(username, repos[:MAX_REPOSITORIES], result)
    return result


def analyze_repositories(username, repos, profile):
    analyzed = []
    for raw in repos:
        repo = _repo_summary(raw)
        try:
            contents = _cached_json(f"{API}/repos/{username}/{raw['name']}/contents", {"per_page": MAX_FILES_PER_REPOSITORY})
            files = [item for item in contents if item.get("type") == "file" and item.get("size", 0) <= MAX_FILE_BYTES and not item.get("name", "").startswith(".env")][:MAX_FILES_PER_REPOSITORY]
            source_files = []
            evidence = _skill_evidence(str(raw.get("description") or ""), raw["name"], "README/description", "self_declared")
            import base64
            for item in files:
                path = item.get("path", "")
                if not any(path.lower().endswith(ext) for ext in (".py", ".js", ".ts", ".java", ".php", ".sql", ".html", ".css", ".json", ".yml", ".yaml", ".md", ".txt")):
                    continue
                try:
                    blob = _cached_json(f"{API}/repos/{username}/{raw['name']}/contents/{path}")
                    content = base64.b64decode(blob.get("content", "")).decode("utf-8", "ignore")[:MAX_FILE_BYTES]
                    source_files.append({"path": path, "size": item.get("size", 0), "symbols": _extract_symbols(content)})
                    evidence.extend(_skill_evidence(content, raw["name"], path, "source_code" if not path.lower().endswith(".md") else "readme"))
                except (ValueError, KeyError, TypeError):
                    continue
            commit_error = None
            try:
                commits = _cached_json(f"{API}/repos/{username}/{raw['name']}/commits", {"per_page": 20})
                commits_available = isinstance(commits, list)
                if not commits_available:
                    commit_error = "GitHub returned an unexpected commit-history response."
                    commits = []
            except (ConnectionError, ValueError, TypeError) as exc:
                logger.exception("GitHub commit history unavailable: username=%s repository=%s", username, raw.get("name"))
                commits = []
                commits_available = False
                commit_error = str(exc) or "GitHub commit history was unavailable."
            commit_count = len(commits)
            commit_evidence = [f"{commit_count} recent public commits"] if commits_available and commits else (["GitHub returned an empty public commit history."] if commits_available else [f"Unavailable: {commit_error}"])
            dimensions = {
                "commit_history": {"score": min(100, commit_count * 5) if commits_available and commits else None, "available": commits_available and bool(commits), "evidence": commit_evidence, "label": "Commit history"},
                "code_quality": {"score": min(100, 40 + (20 if source_files else 0)), "available": bool(source_files), "evidence": _quality_observations(files, source_files), "label": "Code quality"},
                "implementation_depth": {"score": min(100, 20 + len(source_files) * 5) if source_files else None, "available": bool(source_files), "evidence": [f"{len(source_files)} inspectable source files with extracted symbols"] if source_files else [], "label": "Implementation depth"},
                "documentation": {"score": 70 if any(f.get("name", "").lower() == "readme.md" for f in files) else None, "available": any(f.get("name", "").lower() == "readme.md" for f in files), "evidence": ["README.md was inspected"] if any(f.get("name", "").lower() == "readme.md" for f in files) else [], "label": "Documentation consistency"},
                "testing": {"score": 70 if any("test" in f.get("name", "").lower() for f in files) else None, "available": any("test" in f.get("name", "").lower() for f in files), "evidence": ["Test-related file was found"] if any("test" in f.get("name", "").lower() for f in files) else [], "label": "Testing evidence"},
                "ownership": {"score": 30 if raw.get("fork") else 70, "available": True, "evidence": ["Repository is a fork" if raw.get("fork") else "Repository is not marked as a fork", "Public owner and repository metadata were returned"], "label": "Project ownership evidence"},
            }
            repo["evidence"] = evidence
            repo["dimensions"] = dimensions
            repo["source_files"] = source_files
            repo["technologies"] = sorted({item["skill"] for item in evidence})
            repo["code_quality_observations"] = _quality_observations(files, source_files)
            repo["development_history"] = {"recent_commit_count": commit_count, "available": commits_available, "evidence": commit_evidence, "commit_messages": [item.get("commit", {}).get("message", "").splitlines()[0] for item in commits[:10] if isinstance(item, dict)]}
            repo["positive_evidence"] = [detail for dimension in dimensions.values() for detail in dimension.get("evidence", []) if detail]
            repo["areas_for_improvement"] = ["Add public tests or document where tests live."] if not dimensions["testing"]["available"] else []
            repo["authenticity"] = calculate_authenticity_evidence(repo)
        except (ConnectionError, ValueError, KeyError, TypeError):
            logger.exception("GitHub repository analysis failed: username=%s repository=%s", username, raw.get("name"))
            repo["analysis_unavailable"] = True
            repo["evidence"] = []
            repo["dimensions"] = _unavailable_dimensions()
            repo["development_history"] = {"recent_commit_count": 0, "available": False, "evidence": ["Repository analysis failed before complete public evidence could be collected."], "commit_messages": []}
            repo["authenticity"] = calculate_authenticity_evidence({"dimensions": {}})
        analyzed.append(repo)
    all_evidence = extract_skill_evidence(analyzed)
    return {"repositories": analyzed, "skills": all_evidence, "demonstrated_skills": sorted({item["skill"] for item in all_evidence if item["source"] == "source_code"}), "strongly_supported_skills": sorted({item["skill"] for item in all_evidence if item["confidence"] >= 90}), "profile_skills": profile.get("portfolio_skills", []), "limitations": ["Only public repositories and files were inspected.", "Private repositories were not accessed or inferred."]}
