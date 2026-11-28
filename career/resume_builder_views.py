from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from .models import ResumeAnalysis
from .services.resume import extract_pdf_text
from .services.resume_builder import (
    RESUME_FORMATS,
    ResumeBuilderError,
    extract_builder_sections,
    generate_resume_pdf,
    generate_resume,
)

MAX_UPLOAD_SIZE = 5 * 1024 * 1024
MAX_JOB_DESCRIPTION = 20000
MAX_EXTRA_INFORMATION = 3000
MAX_RESUME_TEXT = 40000


def _builder_page(request, *, generated=None, selected_analysis=None, source_sections=None, form_values=None):
    return render(request, "career/resume_builder.html", {
        "resume_history": request.user.resume_analyses.all()[:20],
        "selected_analysis": selected_analysis,
        "source_sections": source_sections or {},
        "generated": generated,
        "form_values": form_values or {},
        "resume_formats": ("professional", "modern", "minimal"),
    })


@login_required
@require_http_methods(["GET", "POST"])
def resume_builder(request):
    if request.method == "GET":
        return _builder_page(request, selected_analysis=request.user.resume_analyses.first())

    form_values = {
        "analysis_id": request.POST.get("analysis_id", "").strip(),
        "student_name": request.POST.get("student_name", "").strip(),
        "email": request.POST.get("email", "").strip(),
        "phone": request.POST.get("phone", "").strip(),
        "summary": request.POST.get("summary", "").strip(),
        "skills": request.POST.get("skills", "").strip(),
        "education": request.POST.get("education", "").strip(),
        "projects_experience": request.POST.get("projects_experience", "").strip(),
        "job_title": request.POST.get("job_title", "").strip(),
        "job_description": request.POST.get("job_description", "").strip(),
        "extra_information": request.POST.get("extra_information", "").strip(),
        "resume_format": request.POST.get("resume_format", "professional").strip().lower(),
    }
    field_limits = {
        "student_name": 120,
        "email": 254,
        "phone": 40,
        "summary": 3000,
        "skills": 2000,
        "education": 6000,
        "projects_experience": 12000,
    }
    for field, limit in field_limits.items():
        if len(form_values[field]) > limit:
            messages.error(request, f"{field.replace('_', ' ').title()} must be {limit:,} characters or fewer.")
            return _builder_page(request, form_values=form_values)

    selected_analysis = None
    uploaded = request.FILES.get("resume")
    if uploaded:
        if not uploaded.name.lower().endswith(".pdf") or uploaded.size > MAX_UPLOAD_SIZE:
            messages.error(request, "Upload a PDF resume smaller than 5 MB.")
            return _builder_page(request, form_values=form_values)
        try:
            file_bytes = uploaded.read()
            if not file_bytes.startswith(b"%PDF-"):
                raise ValueError("Invalid PDF signature")
            source_text = extract_pdf_text(file_bytes)
            if len(source_text.strip()) < 30:
                raise ValueError("No readable resume text")
            if len(source_text) > MAX_RESUME_TEXT:
                raise ValueError("Resume text exceeds the supported length")
            source_sections = extract_builder_sections(source_text)
            source_skills = []
        except (ValueError, OSError):
            messages.error(request, "Could not read this PDF. Use a readable, text-based PDF smaller than 5 MB.")
            return _builder_page(request, form_values=form_values)
    else:
        analysis_id = form_values["analysis_id"]
        if analysis_id:
            selected_analysis = (
                request.user.resume_analyses.filter(pk=int(analysis_id)).first()
                if analysis_id.isdecimal() and len(analysis_id) <= 19
                else None
            )
        if analysis_id and not selected_analysis:
            messages.error(request, "Select one of your analyzed resumes or upload a PDF resume.")
            return _builder_page(request, form_values=form_values)
        if selected_analysis:
            raw_sections = selected_analysis.sections if isinstance(selected_analysis.sections, dict) else {}
            source_sections = {
                key: raw_sections.get(key, "") if isinstance(raw_sections.get(key, ""), str) else ""
                for key in ("summary", "experience", "projects", "education", "certifications", "achievements")
            }
            source_text = "\n".join(value for value in source_sections.values() if value)
            source_skills = selected_analysis.skills if isinstance(selected_analysis.skills, list) else []
        else:
            source_sections = {key: "" for key in ("summary", "experience", "projects", "education", "certifications", "achievements")}
            source_text = ""
            source_skills = []

    manual_sections = {
        "summary": form_values["summary"],
        "experience": form_values["projects_experience"],
        "education": form_values["education"],
    }
    for field, value in manual_sections.items():
        if value:
            existing = source_sections.get(field, "")
            source_sections[field] = "\n".join(part for part in (existing, value) if part)
    manual_skills = [
        skill.strip()
        for skill in form_values["skills"].replace(",", "\n").splitlines()
        if skill.strip()
    ]
    source_skills = [*source_skills, *manual_skills]
    contact_details = [
        f"Name: {form_values['student_name']}" if form_values["student_name"] else "",
        f"Email: {form_values['email']}" if form_values["email"] else "",
        f"Phone: {form_values['phone']}" if form_values["phone"] else "",
    ]
    source_text = "\n".join(
        part for part in (
            source_text,
            *manual_sections.values(),
            "Technical Skills: " + ", ".join(manual_skills) if manual_skills else "",
            *contact_details,
        ) if part
    )

    job_title = form_values["job_title"]
    job_description = form_values["job_description"]
    extra_information = form_values["extra_information"]
    if not 2 <= len(job_title) <= 120:
        messages.error(request, "Enter a job title between 2 and 120 characters.")
        return _builder_page(request, selected_analysis=selected_analysis, source_sections=source_sections, form_values=form_values)
    if not 30 <= len(job_description) <= MAX_JOB_DESCRIPTION:
        messages.error(request, "Enter a job description between 30 and 20,000 characters.")
        return _builder_page(request, selected_analysis=selected_analysis, source_sections=source_sections, form_values=form_values)
    if len(extra_information) > MAX_EXTRA_INFORMATION:
        messages.error(request, "Additional information must be 3,000 characters or fewer.")
        return _builder_page(request, selected_analysis=selected_analysis, source_sections=source_sections, form_values=form_values)
    if form_values["resume_format"] not in RESUME_FORMATS:
        messages.error(request, "Choose Professional, Modern, or Minimal format.")
        return _builder_page(request, selected_analysis=selected_analysis, source_sections=source_sections, form_values=form_values)
    if len(source_text.strip()) < 20:
        messages.error(request, "This resume has too little readable information. Add more resume details or upload a PDF.")
        return _builder_page(request, selected_analysis=selected_analysis, source_sections=source_sections, form_values=form_values)
    if len(source_text) > MAX_RESUME_TEXT:
        messages.error(request, "This resume has too much extracted text. Use a PDF with no more than 40,000 readable characters.")
        return _builder_page(request, selected_analysis=selected_analysis, source_sections=source_sections, form_values=form_values)

    try:
        generated = generate_resume(
            source_text,
            source_sections,
            source_skills,
            job_description,
            job_title,
            extra_information,
            form_values["resume_format"],
        )
    except ResumeBuilderError as exc:
        messages.error(request, str(exc))
        return _builder_page(request, selected_analysis=selected_analysis, source_sections=source_sections, form_values=form_values)
    messages.success(request, "Resume draft generated. Review and edit every detail before exporting.")
    return _builder_page(
        request,
        generated=generated,
        selected_analysis=selected_analysis,
        source_sections=source_sections,
        form_values=form_values,
    )


@login_required
@require_http_methods(["POST"])
def download_resume_pdf(request):
    resume_text = request.POST.get("resume_text", "").strip()
    if not resume_text or len(resume_text) > MAX_RESUME_TEXT:
        messages.error(request, "The resume is empty or too long to download.")
        return redirect(reverse("resume_builder"))
    pdf = generate_resume_pdf(resume_text)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="CareerPilot-Resume.pdf"'
    return response
