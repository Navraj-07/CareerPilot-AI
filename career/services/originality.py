"""Evidence-based project originality checks.

This module reports observable overlap and repository provenance. It never
interprets similarity as proof of plagiarism or authorship.
"""
import ast
import hashlib
import io
import logging
import re
import tokenize
from difflib import SequenceMatcher

from .github import API, MAX_FILE_BYTES, _cached_json

logger = logging.getLogger(__name__)


EXCLUDED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".mp4", ".mov", ".zip", ".pdf", ".pyc", ".class", ".min.js", ".map"}
EXCLUDED_PARTS = {"node_modules", "vendor", ".venv", "venv", "__pycache__", ".git", "dist", "build", "coverage"}
COMMON_FILES = {"license", "package-lock.json", "yarn.lock", "poetry.lock", "requirements.txt", "dockerfile"}
COMMON_TOKENS = {"self", "return", "class", "function", "const", "public", "private", "import", "from", "true", "false", "string", "main"}


def _excluded(path, size=0):
    lowered = path.lower().replace("\\", "/")
    name = lowered.rsplit("/", 1)[-1]
    return (any(part in EXCLUDED_PARTS for part in lowered.split("/")) or name.startswith(".env") or
            name in {"secrets.json", "credentials.json"} or size > 120_000 or
            any(lowered.endswith(ext) for ext in EXCLUDED_EXTENSIONS) or ".min." in name)


def normalize_source(content, language=""):
    text = re.sub(r"/\*.*?\*/|<!--.*?-->|#[^\n]*|//[^\n]*", " ", content, flags=re.S)
    if language.lower() == "python":
        try:
            text = " ".join(tok.string for tok in tokenize.generate_tokens(io.StringIO(content).readline)
                             if tok.type not in {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT})
        except (IndentationError, tokenize.TokenError):
            pass
    return re.sub(r"\s+", " ", text).strip().lower()


def _tokens(content):
    return re.findall(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|==|!=|<=|>=|=>|[{}()\[\].,:;=+*/<>-]", content)


def _shingles(tokens, size=5):
    return {" ".join(tokens[index:index + size]) for index in range(max(0, len(tokens) - size + 1))}


def _python_symbols(content):
    try:
        tree = ast.parse(content)
    except (SyntaxError, ValueError):
        return set()
    return {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}


def compare_sources(candidate, source, candidate_path="candidate", source_path="source", language=""):
    candidate_normal = normalize_source(candidate, language)
    source_normal = normalize_source(source, language)
    if not candidate_normal or not source_normal:
        return None
    exact = hashlib.sha256(candidate_normal.encode()).hexdigest() == hashlib.sha256(source_normal.encode()).hexdigest()
    candidate_tokens, source_tokens = _tokens(candidate_normal), _tokens(source_normal)
    sequence_score = SequenceMatcher(None, candidate_tokens, source_tokens).ratio()
    candidate_shingles, source_shingles = _shingles(candidate_tokens), _shingles(source_tokens)
    shingle_score = len(candidate_shingles & source_shingles) / max(1, len(candidate_shingles | source_shingles))
    score = round(max(sequence_score, shingle_score) * 100, 2)
    if exact:
        match_type = "exact_duplicate"
    elif score >= 85:
        match_type = "high_similarity"
    elif score >= 65:
        match_type = "moderate_similarity"
    elif score >= 45:
        match_type = "low_similarity"
    else:
        return {"match": False, "score": score, "match_type": "no_significant_match"}
    shared_sections = sorted(candidate_shingles & source_shingles, key=len, reverse=True)[:5]
    evidence = ["Normalized source tokens and structure were compared.", f"Sequence similarity: {sequence_score:.2f}.", f"Token shingle similarity: {shingle_score:.2f}."]
    if shared_sections:
        evidence.append("Shared code sections (normalized n-grams): " + " | ".join(shared_sections[:3]))
    if language.lower() == "python":
        shared = sorted(_python_symbols(candidate) & _python_symbols(source))
        if shared:
            evidence.append(f"Shared Python symbol names: {', '.join(shared[:10])}.")
    return {"match": True, "score": score, "match_type": match_type, "candidate_file": candidate_path, "source_file": source_path, "evidence": evidence}


def discover_public_matches(repo, username):
    """Use GitHub's authenticated code-search API when it is available.

    GitHub code search is intentionally treated as a bounded candidate source;
    search failures, authentication requirements, and rate limits are exposed
    in coverage rather than converted into invented results.
    """
    source_files = [item for item in repo.get("source_contents", []) if not _excluded(item.get("path", ""), item.get("size", 0))]
    candidate = next((item for item in source_files if len(_tokens(item.get("content", ""))) >= 12), None)
    if not candidate:
        return {"matches": [], "sources": [], "coverage": {"status": "insufficient_data", "searched": False, "reason": "No sufficiently large inspectable source file was available for a distinctive query."}}
    identifiers = [token for token in _tokens(normalize_source(candidate["content"], candidate.get("language", ""))) if token.isidentifier() and token not in COMMON_TOKENS and len(token) > 4]
    query_tokens = list(dict.fromkeys(identifiers))[:4]
    if len(query_tokens) < 2:
        return {"matches": [], "sources": [], "coverage": {"status": "insufficient_data", "searched": False, "reason": "The bounded source sample did not contain enough distinctive identifiers."}}
    try:
        payload = _cached_json(f"{API}/search/code", {"q": " ".join(f'"{token}"' for token in query_tokens), "per_page": 10})
    except (ConnectionError, ValueError, TypeError, AttributeError):
        logger.exception("Public GitHub source discovery failed for repository=%s/%s", username, repo.get("name"))
        return {"matches": [], "sources": [], "coverage": {"status": "unavailable", "searched": False, "reason": "GitHub code search was unavailable, unauthenticated, or rate limited."}}
    matches, sources = [], []
    for item in payload.get("items", []) if isinstance(payload, dict) else []:
        repository = item.get("repository") or {}
        full_name = repository.get("full_name", "")
        if not full_name or full_name.lower() == f"{username}/{repo.get('name', '')}".lower():
            continue
        try:
            owner, name = full_name.split("/", 1)
            blob = _cached_json(f"{API}/repos/{owner}/{name}/contents/{item.get('path', '')}")
            import base64
            content = base64.b64decode(blob.get("content", "")).decode("utf-8", "ignore")[:MAX_FILE_BYTES]
            comparison = compare_sources(candidate.get("content", ""), content, candidate.get("path", ""), item.get("path", ""), candidate.get("language", ""))
        except (ConnectionError, ValueError, KeyError, TypeError, AttributeError, UnicodeError):
            logger.exception("Public source candidate could not be fetched or compared: repository=%s path=%s", full_name, item.get("path"))
            continue
        if comparison and comparison.get("match"):
            comparison.update({"source_name": full_name, "source_url": repository.get("html_url") or f"https://github.com/{full_name}", "source_created_at": repository.get("created_at"), "source_kind": "github_code_search", "evidence": comparison.get("evidence", []) + [f"Candidate discovered by GitHub code search using distinctive tokens: {', '.join(query_tokens)}."]})
            matches.append(comparison)
            sources.append({"name": full_name, "url": comparison["source_url"], "path": item.get("path", ""), "created_at": repository.get("created_at")})
    return {"matches": matches, "sources": sources, "coverage": {"status": "searched", "searched": True, "query_tokens": query_tokens, "reason": "GitHub authenticated code-search candidates were fetched and compared; this is not universal GitHub coverage."}}


def scan_repository(repo, comparison_files=None, discovered=None):
    files = [item for item in repo.get("source_contents", []) if isinstance(item, dict) and item.get("path") and not _excluded(item["path"], item.get("size", 0))]
    files = files[:40]
    matches = []
    comparison_files = comparison_files or []
    for candidate in files:
        for source in comparison_files:
            if source.get("path") == candidate.get("path") and source.get("content") == candidate.get("content"):
                continue
            result = compare_sources(candidate.get("content", ""), source.get("content", ""), candidate["path"], source.get("path", ""), candidate.get("language", ""))
            if result and result.get("match"):
                parent = repo.get("parent") or repo.get("source") or {}
                result["source_name"] = parent.get("full_name", "") if isinstance(parent, dict) else ""
                result["source_url"] = parent.get("html_url", "") if isinstance(parent, dict) else ""
                matches.append(result)
    discovered = discovered or {"matches": [], "sources": [], "coverage": {"status": "not_run", "searched": False}}
    matches.extend(discovered.get("matches", []))
    fork = bool(repo.get("fork"))
    parent = repo.get("parent") or repo.get("source")
    origin_status = "fork_or_derived" if fork or parent else "originality_not_established"
    assessment = "Strong Duplication Evidence" if any(m["match_type"] == "exact_duplicate" for m in matches) else "Possible Copied Content" if matches else "Insufficient Evidence" if not discovered.get("coverage", {}).get("searched") and not comparison_files else "Originality Evidence Found"
    return {
        "origin": {"status": origin_status, "fork": fork, "parent": parent, "created_at": repo.get("created_at"), "updated_at": repo.get("updated_at"), "owner": repo.get("owner_login")},
        "matches": matches[:100], "potential_sources": discovered.get("sources", []), "assessment": assessment,
        "development": {"contributors": repo.get("contributors", []), "branches": repo.get("branches", []), "recent_commits": repo.get("recent_commits", []), "observable_patterns": ["Fork metadata is reported when supplied by GitHub.", "Commit and contributor activity is descriptive evidence, not an authorship test."]},
        "coverage": {"files_considered": len(files), "files_excluded": max(0, len(repo.get("source_contents", [])) - len(files)), "public_comparison_performed": bool(comparison_files) or bool(discovered.get("coverage", {}).get("searched")), "search": discovered.get("coverage", {}), "limitations": ["GitHub code search is bounded and does not provide universal coverage.", "Similarity is not proof of theft, AI generation, or authorship.", "Open-source licenses and legitimate forks require human review."]},
    }
