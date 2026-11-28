import re
import textwrap

import pymupdf

from .ollama import MODEL, OllamaGenerationError, generate_json
from .resume import detect_skills, extract_resume_sections

RESUME_FORMATS = {"professional", "modern", "minimal"}
SECTION_HEADINGS = {
    "certifications": {"certifications", "certificates", "licenses", "licenses and certifications"},
    "achievements": {"achievements", "awards", "honors", "accomplishments"},
}
RESUME_FIELDS = ("summary", "experience", "projects", "education", "certifications", "achievements")
CLAIM_STOP_WORDS = {
    "a", "an", "and", "as", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with",
}
SAFE_REWRITE_WORDS = {
    "build", "built", "create", "created", "develop", "developed", "implement", "implemented",
    "maintain", "maintained", "test", "tested", "use", "used", "using", "write", "wrote",
}
PROMPT_SECTION_LIMITS = {
    "summary": 1000,
    "experience": 2200,
    "projects": 1800,
    "education": 1000,
    "certifications": 500,
    "achievements": 500,
}
RESUME_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "contact": {
            "type": "object",
            "properties": {field: {"type": "string"} for field in ("name", "email", "phone", "location", "linkedin")},
            "required": ["name", "email", "phone", "location", "linkedin"],
            "additionalProperties": False,
        },
        "summary": {"type": "string"},
        "skills": {"type": "array", "items": {"type": "string"}},
        "experience": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "company": {"type": "string"},
                    "dates": {"type": "string"},
                    "bullets": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "company", "dates", "bullets"],
                "additionalProperties": False,
            },
        },
        "projects": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "array", "items": {"type": "string"}},
                    "technologies": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "description", "technologies"],
                "additionalProperties": False,
            },
        },
        "education": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "qualification": {"type": "string"},
                    "institution": {"type": "string"},
                    "dates": {"type": "string"},
                },
                "required": ["qualification", "institution", "dates"],
                "additionalProperties": False,
            },
        },
        "certifications": {"type": "array", "items": {"type": "string"}},
        "achievements": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["contact", "summary", "skills", "experience", "projects", "education", "certifications", "achievements"],
    "additionalProperties": False,
}


class ResumeBuilderError(Exception):
    pass


def extract_builder_sections(text):
    sections = extract_resume_sections(text)
    sections.update({name: "" for name in SECTION_HEADINGS})
    headings = {
        re.sub(r"[^a-z ]", "", heading.lower()).strip(): name
        for name, values in SECTION_HEADINGS.items()
        for heading in values
    }
    active_section = None
    extra_sections = {name: [] for name in SECTION_HEADINGS}
    for line in text.splitlines():
        normalized = re.sub(r"[^a-z ]", "", line.lower()).strip()
        if normalized in headings:
            active_section = headings[normalized]
            continue
        if normalized in {"education", "academic background", "academics", "experience", "work experience", "employment", "internship", "projects", "personal projects", "academic projects", "skills", "technical skills", "technology", "summary", "profile", "objective", "professional summary"}:
            active_section = None
        elif active_section and line.strip():
            extra_sections[active_section].append(line.strip())
    sections.update({name: "\n".join(lines).strip() for name, lines in extra_sections.items()})
    return sections


def build_ats_report(job_description, source_skills, resume_format):
    job_skills = detect_skills(job_description)
    provided = {skill.casefold() for skill in source_skills}
    matched = [skill for skill in job_skills if skill.casefold() in provided]
    missing = [skill for skill in job_skills if skill.casefold() not in provided]
    score = round(100 * len(matched) / len(job_skills)) if job_skills else 0
    suggestions = []
    if missing:
        suggestions.append("Consider adding a missing keyword only if it accurately describes your experience.")
    if not job_skills:
        suggestions.append("The job description has no recognized technical keywords; review the suggestions manually.")
    if resume_format == "minimal":
        formatting = "Use standard headings and a single-column layout for reliable ATS parsing."
    else:
        formatting = "Keep standard section headings, simple bullets, and a single-column layout for ATS parsing."
    suggestions.append("Lead experience and project bullets with clear actions and evidence already present in your resume.")
    return {
        "matches": matched,
        "missing": missing,
        "relevant_skills": matched,
        "suggestions": suggestions,
        "formatting": formatting,
        "score": score,
        "score_note": "Internal estimate based on recognized job-description skills only; it is not an ATS result or a selection guarantee.",
    }


def _clean_text(value, limit=1200):
    if not isinstance(value, str):
        return ""
    return value.replace("\x00", "").strip()[:limit]


def _clean_list(value, limit=20, text_limit=700):
    if not isinstance(value, list):
        return []
    return [cleaned for item in value[:limit] if (cleaned := _clean_text(item, text_limit))]


def _clean_entries(value, keys, list_fields=(), *, evidence=None, known_skills=None):
    if not isinstance(value, list):
        return []
    entries = []
    for item in value[:12]:
        if not isinstance(item, dict):
            continue
        entry = {}
        for key in keys:
            cleaned = _clean_text(item.get(key), 240)
            entry[key] = (
                cleaned
                if evidence is None or not cleaned or cleaned.casefold() in evidence.casefold()
                else ""
            )
        for key in list_fields:
            items = _clean_list(item.get(key), limit=12, text_limit=700)
            if evidence is not None and key in {"bullets", "description"}:
                items = [claim for item_text in items if (claim := _supported_claim(item_text, evidence))]
            elif key == "technologies" and known_skills is not None:
                items = [known_skills[skill.casefold()] for skill in items if skill.casefold() in known_skills]
            entry[key] = items
        if any(value for value in entry.values()):
            entries.append(entry)
    return entries


def _supported_contact(value, source_text):
    cleaned = _clean_text(value, 180)
    return cleaned if cleaned and cleaned.casefold() in source_text.casefold() else ""


def _source_contact(field, source_text):
    labels = {
        "name": {"name", "student name", "full name"},
        "email": {"email", "email address"},
        "phone": {"phone", "phone number"},
    }.get(field, set())
    for line in source_text.splitlines():
        label, separator, value = line.partition(":")
        if separator and label.strip().casefold() in labels:
            return _clean_text(value, 180)
    return ""


def _contact_context(source_text):
    lines = source_text.splitlines()
    contact_pattern = re.compile(r"\b(name|email|phone|location|linkedin)\b|@|\+?\d[\d\s().-]{6,}", re.IGNORECASE)
    contact_lines = [line.strip() for line in lines if contact_pattern.search(line)]
    if not contact_lines and lines:
        contact_lines.append(lines[0].strip())
    return _prompt_excerpt("\n".join(contact_lines), 1000)


def _supported_claim(value, evidence):
    cleaned = _clean_text(value, 700)
    if not cleaned:
        return ""
    evidence_words = set(re.findall(r"[a-z0-9+#.]+", evidence.casefold()))
    claim_words = re.findall(r"[a-z0-9+#.]+", cleaned.casefold())
    for word in claim_words:
        if word in CLAIM_STOP_WORDS or word in SAFE_REWRITE_WORDS:
            continue
        normalized = word[:-1] if word.endswith("s") and len(word) > 4 else word
        if normalized not in evidence_words and word not in evidence_words:
            return ""
    return cleaned


def _prompt_excerpt(value, limit):
    compact = re.sub(r"\s+", " ", value if isinstance(value, str) else "").strip()
    if len(compact) <= limit:
        return compact
    marker = " [middle omitted to fit local context] "
    available = limit - len(marker)
    head_length = available * 2 // 3
    tail_length = available - head_length
    head = compact[:head_length].rsplit(" ", 1)[0]
    tail = compact[-tail_length:].lstrip()
    return head + marker + tail


def _valid_resume_payload(data):
    if not isinstance(data, dict):
        return False
    contact_fields = ("name", "email", "phone", "location", "linkedin")
    if not isinstance(data.get("contact"), dict) or any(
        not isinstance(data["contact"].get(field), str) for field in contact_fields
    ):
        return False
    if not isinstance(data.get("summary"), str):
        return False
    for field in ("skills", "certifications", "achievements"):
        if not isinstance(data.get(field), list) or any(not isinstance(item, str) for item in data[field]):
            return False
    entry_fields = {
        "experience": {"title": str, "company": str, "dates": str, "bullets": list},
        "projects": {"name": str, "description": list, "technologies": list},
        "education": {"qualification": str, "institution": str, "dates": str},
    }
    for field, required in entry_fields.items():
        entries = data.get(field)
        if not isinstance(entries, list):
            return False
        for entry in entries:
            if not isinstance(entry, dict) or any(not isinstance(entry.get(key), value_type) for key, value_type in required.items()):
                return False
            for key, value_type in required.items():
                if value_type is list and any(not isinstance(item, str) for item in entry[key]):
                    return False
    return True


def _validate_generated_resume(data, source_sections, source_text, known_skills):
    if not isinstance(data, dict):
        raise ResumeBuilderError("The local AI returned an invalid resume. Please try again.")
    contact_data = data.get("contact") if isinstance(data.get("contact"), dict) else {}
    contact = {
        field: _supported_contact(contact_data.get(field), source_text) or _source_contact(field, source_text)
        for field in ("name", "email", "phone", "location", "linkedin")
    }
    result = {
        "contact": contact,
        "summary": "",
        "skills": [],
        "experience": [],
        "projects": [],
        "education": [],
        "certifications": [],
        "achievements": [],
    }
    if any(source_sections.values()):
        result["summary"] = _supported_claim(data.get("summary"), source_text)
    known = {skill.casefold(): skill for skill in known_skills}
    result["skills"] = [
        known[skill.casefold()]
        for skill in _clean_list(data.get("skills"), limit=40, text_limit=100)
        if skill.casefold() in known
    ]
    entry_shapes = {
        "experience": (("title", "company", "dates"), ("bullets",)),
        "projects": (("name",), ("description", "technologies")),
        "education": (("qualification", "institution", "dates"), ()),
    }
    for field, (keys, list_fields) in entry_shapes.items():
        if source_sections.get(field):
            result[field] = _clean_entries(data.get(field), keys, list_fields, evidence=source_sections[field], known_skills=known)
    for field in ("certifications", "achievements"):
        if source_sections.get(field):
            evidence = source_sections[field].casefold()
            result[field] = [
                item for item in _clean_list(data.get(field), limit=20, text_limit=400)
                if item.casefold() in evidence
            ]
    return result


def generate_resume(source_text, source_sections, source_skills, job_description, job_title, extra_information, resume_format):
    if resume_format not in RESUME_FORMATS:
        raise ResumeBuilderError("Choose Professional, Modern, or Minimal format.")
    recorded_skills = [skill for skill in source_skills if isinstance(skill, str)]
    known_skills = sorted({
        skill.lower()
        for skill in detect_skills(source_text + "\n" + extra_information) + recorded_skills
    })
    available_sections = [name for name in RESUME_FIELDS if source_sections.get(name, "").strip()]
    section_evidence = "\n".join(
        f"{field.title()}: {_prompt_excerpt(source_sections.get(field, ''), PROMPT_SECTION_LIMITS[field])}"
        for field in RESUME_FIELDS
        if source_sections.get(field, "").strip()
    )
    prompt = f"""Write a concise, ATS-friendly {resume_format} resume for {job_title}, tailored to the job description.
Use only the supplied resume evidence and additional verified details. Do not invent qualifications, dates, employers, duties, achievements, metrics, or skills. Keep contact details exact; only use skills from the allowed list. Omit sections without evidence.
Keep the summary under 50 words. Include at most 8 relevant skills, 3 experience/project entries, and 3 short bullets per entry. Return one JSON object only, with no Markdown:
{{"contact":{{"name":"","email":"","phone":"","location":"","linkedin":""}},"summary":"","skills":[],"experience":[{{"title":"","company":"","dates":"","bullets":[]}}],"projects":[{{"name":"","description":[],"technologies":[]}}],"education":[{{"qualification":"","institution":"","dates":""}}],"certifications":[],"achievements":[]}}

Job description:
{_prompt_excerpt(job_description, 10000)}
Contact details from source:
{_contact_context(source_text) or 'None'}
Resume sections with evidence ({', '.join(available_sections) or 'none'}):
{section_evidence or 'None'}
Additional verified details:
{_prompt_excerpt(extra_information or 'None', 1000)}
Allowed skills: {', '.join(known_skills)}"""
    generated = None
    for attempt in range(2):
        try:
            candidate = generate_json(
                prompt,
                timeout=(5, 450),
                raise_errors=True,
                response_format=RESUME_JSON_SCHEMA,
                options={
                    "num_ctx": 8192,
                    "num_predict": 1200 if attempt == 0 else 1800,
                    "temperature": 0.2,
                },
            )
        except OllamaGenerationError as exc:
            if attempt == 0 and exc.retryable:
                continue
            if exc.retryable:
                raise ResumeBuilderError(f"Ollama returned incomplete or invalid JSON after one retry. {exc}") from exc
            raise ResumeBuilderError(str(exc)) from exc
        if _valid_resume_payload(candidate):
            generated = candidate
            break
        if attempt == 1:
            raise ResumeBuilderError("Ollama returned incomplete resume data after one retry. No draft was generated.")
    if generated is None:
        raise ResumeBuilderError("Ollama did not return valid resume data. Please try again.")
    resume = _validate_generated_resume(
        generated,
        source_sections,
        source_text + "\n" + extra_information,
        known_skills,
    )
    return {
        "resume": resume,
        "ats": build_ats_report(job_description, known_skills, resume_format),
        "model": MODEL,
        "resume_format": resume_format,
    }


def generate_resume_pdf(resume_text):
    document = pymupdf.open()
    page = document.new_page(width=595, height=842)
    y = 52
    headings = {
        "professional summary",
        "technical skills",
        "work experience",
        "projects",
        "education",
        "certifications",
        "achievements",
    }

    for index, original_line in enumerate(resume_text.splitlines()):
        line = original_line.strip()
        if not line:
            y += 7
            continue
        line = line.translate(str.maketrans({"•": "-", "–": "-", "—": "-", "’": "'", "“": '"', "”": '"'}))
        line = line.encode("latin-1", "replace").decode("latin-1")
        is_heading = line.casefold() in headings
        font_size = 20 if index == 0 else 12 if is_heading else 10
        line_height = font_size + 5
        if is_heading:
            y += 7
        wrapped_lines = textwrap.wrap(line, width=82, break_long_words=True) or [""]
        for wrapped_line in wrapped_lines:
            if y + line_height > 790:
                page = document.new_page(width=595, height=842)
                y = 52
            page.insert_text(
                (52, y),
                wrapped_line,
                fontname="hebo" if is_heading or index == 0 else "helv",
                fontsize=font_size,
                color=(0.12, 0.2, 0.34) if is_heading or index == 0 else (0.18, 0.22, 0.29),
            )
            y += line_height

    pdf = document.tobytes()
    document.close()
    return pdf
