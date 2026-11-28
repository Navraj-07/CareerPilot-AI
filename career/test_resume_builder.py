import json
from unittest.mock import patch

import pymupdf
import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import ResumeAnalysis
from .services.ollama import MODEL, OLLAMA_URL, OllamaGenerationError, generate_json
from .services.resume_builder import (
    ResumeBuilderError,
    build_ats_report,
    generate_resume,
)


class OllamaIntegrationTests(TestCase):
    @patch("career.services.ollama.requests.post")
    def test_generate_json_uses_expected_endpoint_and_extracts_response(self, post):
        post.return_value.json.return_value = {"response": '{"summary": "Python developer"}'}

        result = generate_json("create a resume", timeout=17, raise_errors=True)

        self.assertEqual(result, {"summary": "Python developer"})
        post.assert_called_once_with(
            OLLAMA_URL,
            json={"model": MODEL, "prompt": "create a resume", "format": "json", "stream": False},
            timeout=17,
        )

    @patch("career.services.ollama.requests.post")
    def test_generate_json_forwards_resume_generation_options(self, post):
        post.return_value.json.return_value = {"response": '{"summary": "Python developer"}'}
        options = {"num_ctx": 8192, "num_predict": 750, "temperature": 0.2}
        schema = {"type": "object", "properties": {"summary": {"type": "string"}}}

        generate_json(
            "create a resume",
            timeout=(5, 300),
            raise_errors=True,
            options=options,
            response_format=schema,
        )

        post.assert_called_once_with(
            OLLAMA_URL,
            json={
                "model": MODEL,
                "prompt": "create a resume",
                "format": schema,
                "stream": False,
                "options": options,
            },
            timeout=(5, 300),
        )

    @patch("career.services.ollama.requests.post")
    def test_missing_model_has_a_specific_error(self, post):
        response = post.return_value
        response.raise_for_status.side_effect = requests.HTTPError("not found", response=response)
        response.json.return_value = {"error": f"model '{MODEL}' not found"}

        with self.assertRaisesRegex(OllamaGenerationError, f"ollama pull {MODEL}"):
            generate_json("create a resume", raise_errors=True)

    @patch("career.services.ollama.requests.post", side_effect=requests.ReadTimeout("generation timed out"))
    def test_read_timeout_is_reported_as_generation_still_processing(self, _post):
        with self.assertRaisesRegex(OllamaGenerationError, "still processing"):
            generate_json("create a resume", timeout=(5, 300), raise_errors=True)

    @patch("career.services.ollama.requests.post")
    def test_generate_json_preserves_escaped_and_unicode_response_text(self, post):
        response_text = 'Experience with "quoted" data\\nBuilt café analytics.'
        post.return_value.json.return_value = {
            "response": json.dumps({"summary": response_text}),
            "done": True,
            "done_reason": "stop",
        }

        result = generate_json("create a resume", raise_errors=True)

        self.assertEqual(result["summary"], response_text)

    @patch("career.services.ollama.requests.post")
    def test_generate_json_rejects_token_truncated_response(self, post):
        post.return_value.json.return_value = {
            "response": '{"summary":"incomplete but parseable"}',
            "done": True,
            "done_reason": "length",
        }

        with self.assertRaisesRegex(OllamaGenerationError, "finish reason: length") as raised:
            generate_json("create a resume", raise_errors=True)

        self.assertTrue(raised.exception.retryable)


class ResumeBuilderServiceTests(TestCase):
    @patch("career.services.resume_builder.generate_json", return_value={
        "contact": {"name": "", "email": "", "phone": "", "location": "", "linkedin": ""},
        "summary": "",
        "skills": [],
        "experience": [],
        "projects": [],
        "education": [],
        "certifications": [],
        "achievements": [],
    })
    def test_generation_bounds_long_prompt_and_keeps_job_and_resume_edges(self, generate_json):
        source_text = "Contact and first experience. " + ("source evidence " * 800) + "Final resume detail."
        job_description = "Opening job requirement. " + ("job requirement " * 700) + "Final required qualification."

        generate_resume(
            source_text,
            {"summary": "Python developer.", "experience": "Built Django applications."},
            ["python", "django"],
            job_description,
            "Python Developer",
            "",
            "professional",
        )

        prompt = generate_json.call_args.args[0]
        self.assertIn("Opening job requirement.", prompt)
        self.assertIn("Final required qualification.", prompt)
        self.assertIn("Contact and first experience.", prompt)
        self.assertIn("Final resume detail.", prompt)
        self.assertIn("middle omitted to fit local context", prompt)
        self.assertEqual(generate_json.call_args.kwargs["timeout"], (5, 450))
        self.assertEqual(generate_json.call_args.kwargs["options"]["num_ctx"], 8192)
        self.assertEqual(generate_json.call_args.kwargs["options"]["num_predict"], 1200)
        self.assertIsInstance(generate_json.call_args.kwargs["response_format"], dict)

    def test_ats_report_matches_and_flags_only_job_skills(self):
        report = build_ats_report(
            "We need Python, Django, and React experience.",
            ["python", "django"],
            "professional",
        )

        self.assertEqual(report["matches"], ["django", "python"])
        self.assertEqual(report["missing"], ["react"])
        self.assertEqual(report["score"], 67)
        self.assertIn("not an ATS result", report["score_note"])

    @patch("career.services.resume_builder.generate_json")
    def test_generation_drops_unprovided_skills_and_sections_without_evidence(self, generate_json):
        generate_json.return_value = {
            "contact": {"name": "Alex Example", "email": "alex@example.test", "phone": "", "location": "", "linkedin": ""},
            "summary": "Python developer.",
            "skills": ["python", "invented-skill"],
            "experience": [{"title": "Developer", "company": "Example Co", "dates": "2024", "bullets": ["Built an API"]}],
            "projects": [{"name": "Unprovided project", "description": ["New claim"], "technologies": []}],
            "education": [],
            "certifications": ["Invented certification"],
            "achievements": [],
        }

        result = generate_resume(
            "alex@example.test\nExperience\nDeveloper at Example Co, 2024\nBuilt an API with Python.",
            {"experience": "Developer at Example Co, 2024\nBuilt an API with Python.", "projects": "", "education": ""},
            ["python"],
            "Python developer role requires Python and React.",
            "Python Developer",
            "",
            "professional",
        )

        self.assertEqual(result["resume"]["contact"]["email"], "alex@example.test")
        self.assertEqual(result["resume"]["skills"], ["python"])
        self.assertTrue(result["resume"]["experience"])
        self.assertEqual(result["resume"]["projects"], [])
        self.assertEqual(result["resume"]["certifications"], [])

    @patch("career.services.resume_builder.generate_json")
    def test_generation_rejects_unverified_resume_claims_and_keeps_source_contact(self, generate_json):
        generate_json.return_value = {
            "contact": {"name": "", "email": "jordan@example.test", "phone": "", "location": "", "linkedin": ""},
            "summary": "Computer science graduate focused on Python web development.",
            "skills": ["python"],
            "experience": [{
                "title": "Junior Python Developer",
                "company": "Example Tech",
                "dates": "2022-2026",
                "bullets": [
                    "Built a Django inventory API with PostgreSQL",
                    "Worked on Django REST APIs",
                ],
            }],
            "projects": [],
            "education": [],
            "certifications": [],
            "achievements": [],
        }

        result = generate_resume(
            "Name: Jordan Example\nEmail: jordan@example.test\nExperience: Built a Django inventory API with PostgreSQL and wrote unit tests.",
            {"summary": "Computer science graduate focused on Python web development.", "experience": "Built a Django inventory API with PostgreSQL and wrote unit tests."},
            ["python", "django", "postgresql"],
            "A junior Python role requiring REST APIs.",
            "Junior Python Developer",
            "",
            "professional",
        )

        self.assertEqual(result["resume"]["contact"]["name"], "Jordan Example")
        self.assertEqual(result["resume"]["experience"][0]["title"], "")
        self.assertEqual(result["resume"]["experience"][0]["company"], "")
        self.assertEqual(result["resume"]["experience"][0]["dates"], "")
        self.assertEqual(result["resume"]["experience"][0]["bullets"], ["Built a Django inventory API with PostgreSQL"])

    @patch("career.services.resume_builder.generate_json")
    def test_generation_retries_invalid_json_once_with_a_higher_output_limit(self, generate_json):
        generate_json.side_effect = [
            OllamaGenerationError("response truncated", retryable=True),
            {
                "contact": {"name": "", "email": "", "phone": "", "location": "", "linkedin": ""},
                "summary": "Python developer with Django project experience.",
                "skills": ["python"],
                "experience": [],
                "projects": [],
                "education": [],
                "certifications": [],
                "achievements": [],
            },
        ]

        result = generate_resume(
            "Python developer with Django project experience.",
            {"summary": "Python developer with Django project experience."},
            ["python"],
            "A junior Python developer role that needs practical experience.",
            "Python Developer",
            "",
            "professional",
        )

        self.assertEqual(result["resume"]["summary"], "Python developer with Django project experience.")
        self.assertEqual(generate_json.call_count, 2)
        self.assertEqual(generate_json.call_args_list[0].kwargs["options"]["num_predict"], 1200)
        self.assertEqual(generate_json.call_args_list[1].kwargs["options"]["num_predict"], 1800)

    @patch("career.services.resume_builder.generate_json", return_value=None)
    def test_ollama_failure_is_reported(self, _generate_json):
        with self.assertRaisesRegex(ResumeBuilderError, "incomplete resume data after one retry"):
            generate_resume(
                "Python experience",
                {"experience": "Python experience"},
                ["python"],
                "A role seeking Python development experience.",
                "Python Developer",
                "",
                "modern",
            )
        self.assertEqual(_generate_json.call_count, 2)

    @patch(
        "career.services.resume_builder.generate_json",
        side_effect=OllamaGenerationError(f"Ollama model '{MODEL}' is not installed. Run `ollama pull {MODEL}` and try again."),
    )
    def test_missing_model_error_is_preserved_for_the_user(self, _generate_json):
        with self.assertRaisesRegex(ResumeBuilderError, f"ollama pull {MODEL}"):
            generate_resume(
                "Python developer with project experience.",
                {"summary": "Python developer with project experience."},
                ["python"],
                "A role seeking Python development experience.",
                "Python Developer",
                "",
                "professional",
            )
        _generate_json.assert_called_once()


class ResumeBuilderViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="builder-user", password="safe-password")
        self.other_user = get_user_model().objects.create_user(username="other-user", password="safe-password")

    def test_page_requires_authentication(self):
        response = self.client.get(reverse("resume_builder"))

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_builder_shows_specific_loading_feedback(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("resume_builder"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'action="/resume-builder/"')
        self.assertContains(response, "Generating resume with local AI")

    @patch("career.services.resume_builder.generate_json")
    def test_manual_details_generate_without_an_uploaded_resume(self, generate_json):
        generate_json.return_value = {
            "contact": {"name": "Maya Rao", "email": "maya@example.test", "phone": "555-0100", "location": "", "linkedin": ""},
            "summary": "Computer science student with Python project experience.",
            "skills": ["python"],
            "experience": [{"title": "Portfolio API", "company": "", "dates": "", "bullets": ["Built a REST API"]}],
            "projects": [],
            "education": [{"qualification": "BSc Computer Science", "institution": "Example University", "dates": "2022-2026"}],
            "certifications": [],
            "achievements": [],
        }
        self.client.force_login(self.user)

        response = self.client.post(reverse("resume_builder"), {
            "student_name": "Maya Rao",
            "email": "maya@example.test",
            "phone": "555-0100",
            "summary": "Computer science student with Python project experience.",
            "skills": "Python",
            "education": "BSc Computer Science, Example University, 2022-2026",
            "projects_experience": "Portfolio API: Built a REST API using Python.",
            "job_title": "Junior Python Developer",
            "job_description": "A junior Python developer role building reliable web applications.",
            "resume_format": "professional",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Maya Rao")
        self.assertContains(response, "BSc Computer Science")
        self.assertIn("maya@example.test", generate_json.call_args.args[0])

    def test_builder_lists_only_signed_in_users_analyses(self):
        own = ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="my-resume.pdf",
            skills=["python"], sections={"experience": "Built Python tools"},
        )
        ResumeAnalysis.objects.create(
            user=self.other_user, role="Python Developer", resume_name="private.pdf",
            skills=["python"], sections={"experience": "Private details"},
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("resume_builder"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "my-resume.pdf")
        self.assertNotContains(response, "private.pdf")
        self.assertEqual(response.context["selected_analysis"], own)

    def test_workspace_sidebar_links_to_resume_builder(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("workspace"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("resume_builder"))

    @patch("career.services.resume_builder.generate_json")
    def test_generation_uses_only_an_own_resume_analysis(self, generate_json):
        own = ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="my-resume.pdf",
            skills=["python"], sections={"experience": "Built Python tools"},
        )
        foreign = ResumeAnalysis.objects.create(
            user=self.other_user, role="Python Developer", resume_name="private.pdf",
            skills=["python"], sections={"experience": "Private details"},
        )
        self.client.force_login(self.user)
        response = self.client.post(reverse("resume_builder"), {
            "analysis_id": str(foreign.pk),
            "job_title": "Python Developer",
            "job_description": "A Python developer role that needs practical experience.",
            "resume_format": "professional",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Select one of your analyzed resumes")
        generate_json.assert_not_called()
        self.assertNotEqual(own.user_id, foreign.user_id)

    @patch("career.services.resume_builder.generate_json")
    def test_uploaded_pdf_generates_a_temporary_draft(self, generate_json):
        generate_json.return_value = {
            "contact": {"name": "", "email": "", "phone": "", "location": "", "linkedin": ""},
            "summary": "Python developer with project experience.",
            "skills": ["python"],
            "experience": [],
            "projects": [{"name": "Portfolio API", "description": ["Built with Python"], "technologies": ["Python"]}],
            "education": [],
            "certifications": [],
            "achievements": [],
        }
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text(
            (72, 72),
            "SUMMARY\nPython developer with project experience.\nPROJECTS\nPortfolio API built with Python.",
        )
        file_bytes = document.tobytes()
        document.close()
        self.client.force_login(self.user)

        response = self.client.post(reverse("resume_builder"), {
            "resume": SimpleUploadedFile("resume.pdf", file_bytes, content_type="application/pdf"),
            "job_title": "Python Developer",
            "job_description": "A Python developer role that needs practical experience.",
            "resume_format": "modern",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Portfolio API")
        self.assertEqual(ResumeAnalysis.objects.count(), 0)

    def test_pdf_download_requires_authentication(self):
        response = self.client.post(reverse("resume_builder_pdf"), {"resume_text": "Maya Rao"})

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_pdf_download_returns_a_pdf_attachment(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("resume_builder_pdf"), {
            "resume_text": "Maya Rao\nmaya@example.test\n\nProfessional Summary\nPython developer.",
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertTrue(response.content.startswith(b"%PDF-"))
        with pymupdf.open(stream=response.content, filetype="pdf") as document:
            self.assertIn("Maya Rao", document[0].get_text())
