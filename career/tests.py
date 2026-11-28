import json
from unittest.mock import Mock, patch

import pymupdf
import requests
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import GitHubAnalysis, InterviewSession, ProjectOriginalityScan, ResumeAnalysis, Roadmap, RoadmapTask
from .services.github import GitHubRateLimitError, analyze_repositories, calculate_authenticity_evidence, extract_skill_evidence, fetch_github_profile, get_github_rate_limit, normalize_username
from .services.interview import evaluate_answer, interview_questions, generate_interview_questions, summarize_interview
from .services.matching import ROLE_PROFILES, analyze_match, recommend_alternative_roles
from .services.ollama import create_roadmap, generate_json, normalize_repository_items, understand_repository
from .services.originality import compare_sources, scan_repository
from .services.resume import detect_skills, extract_pdf_text, extract_resume_sections


class ResumeServiceTests(TestCase):
    def test_repository_item_normalization_does_not_split_strings_into_characters(self):
        value = "Clarify the README.\n- Add tests.\n2. Document the API."
        self.assertEqual(normalize_repository_items(value), ["Clarify the README.", "Add tests.", "Document the API."])

    def test_repository_item_normalization_preserves_lists_and_handles_malformed_values(self):
        self.assertEqual(normalize_repository_items(["Python", "Django"]), ["Python", "Django"])
        self.assertEqual(normalize_repository_items({"items": ["One", "Two"]}), ["One", "Two"])
        self.assertEqual(normalize_repository_items(None), [])
        self.assertEqual(normalize_repository_items(42), [])

    @patch("career.services.ollama.generate_json")
    def test_ollama_summary_normalizes_string_fields(self, generate):
        generate.return_value = {
            "purpose": "A project", "architecture": "Layered", "technologies": "Python, Django",
            "important_parts": "- settings.py\n- urls.py", "placeholders": [], "mismatches": [],
            "improvements": "Clarify the README.\n- Add tests.", "questions": [],
        }
        result = understand_repository({"name": "demo", "evidence": [], "source_files": []})
        self.assertEqual(result["technologies"], ["Python", "Django"])
        self.assertEqual(result["important_parts"], ["settings.py", "urls.py"])
        self.assertEqual(result["improvements"], ["Clarify the README.", "Add tests."])

    def test_phrase_matching_avoids_substrings_and_keeps_punctuation(self):
        self.assertEqual(detect_skills("Capital city and reactions"), [])
        self.assertEqual(
            detect_skills("React, REST API, C++, and Python"),
            ["c++", "python", "react", "rest api"],
        )

    def test_extracts_pdf_text_and_named_sections(self):
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text((72, 72), "EDUCATION\nBSc Computer Science\nPROJECTS\nBuilt a Django REST API using Python")
        pdf_bytes = document.tobytes()
        document.close()

        text = extract_pdf_text(pdf_bytes)
        sections = extract_resume_sections(text)

        self.assertIn("Django", text)
        self.assertIn("BSc Computer Science", sections["education"])
        self.assertIn("Django REST API", sections["projects"])

    def test_rejects_unreadable_pdf(self):
        with self.assertRaises(ValueError):
            extract_pdf_text(b"not a pdf")


class MatchingServiceTests(TestCase):
    def test_weighted_score_and_breakdown(self):
        profile = ROLE_PROFILES["Python Developer"]
        result = analyze_match(profile["required"][:4] + profile["preferred"][:2], "Python Developer")

        self.assertEqual(result["score"], round(100 * (0.80 * 4 / len(profile["required"]) + 0.20 * 2 / len(profile["preferred"]))))
        self.assertEqual(len(result["skill_breakdown"]), len(profile["required"]) + len(profile["preferred"]))
        self.assertEqual(len(result["missing_skills"]), len(profile["required"]) - 4)
        self.assertIn("not a hiring probability", result["score_explanation"])

    def test_unknown_role_falls_back_to_supported_profile(self):
        self.assertEqual(analyze_match([], "Other")['role'], "Python Developer")

    def test_all_mandatory_skills_are_a_perfect_match_but_optional_skills_remain_optional(self):
        profile = ROLE_PROFILES["Python Developer"]
        result = analyze_match(profile["required"], "Python Developer")

        self.assertTrue(result["perfect_match"])
        self.assertEqual(result["match_category"], "Perfect Match")
        self.assertEqual(result["score"], 80)
        self.assertEqual(result["readiness_status"], "NO MANDATORY SKILL ENHANCEMENT REQUIRED")
        self.assertLess(result["score"], 100)
        self.assertFalse(result["missing_skills"])
        self.assertTrue(result["missing_preferred_skills"])

    def test_one_hundred_percent_requires_all_mandatory_and_preferred_skills(self):
        profile = ROLE_PROFILES["Python Developer"]
        result = analyze_match(
            profile["required"] + profile["preferred"],
            "Python Developer",
        )

        self.assertTrue(result["perfect_match"])
        self.assertTrue(result["all_defined_requirements_satisfied"])
        self.assertEqual(result["score"], 100)

    def test_rounding_never_displays_one_hundred_with_an_unmet_requirement(self):
        profile = {
            "required": [f"skill-{index}" for index in range(170)],
            "preferred": ["optional-skill"],
            "tools": [], "projects": [], "interview_topics": [],
        }
        with patch.dict(ROLE_PROFILES, {"Rounding Test": profile}):
            result = analyze_match(
                profile["required"][:-1] + profile["preferred"],
                "Rounding Test",
            )

        self.assertFalse(result["perfect_match"])
        self.assertFalse(result["all_defined_requirements_satisfied"])
        self.assertEqual(result["score"], 99)

    def test_one_missing_mandatory_skill_is_a_partial_match_with_minimum_enhancement(self):
        profile = ROLE_PROFILES["Python Developer"]
        skills = profile["required"][:-1] + profile["preferred"][:1]
        result = analyze_match(skills, "Python Developer")

        self.assertFalse(result["perfect_match"])
        self.assertEqual(result["match_category"], "Strong Match")
        self.assertEqual(result["missing_skills"], [profile["required"][-1]])
        self.assertEqual(
            [item["skill"] for item in result["enhancement_recommendations"]],
            result["missing_skills"],
        )
        self.assertGreater(result["expected_score_after_mandatory_skills"], result["score"])
        self.assertIn("does not predict hiring outcomes", result["expected_score_note"])

    def test_duplicate_skills_and_github_skill_evidence_do_not_inflate_coverage(self):
        result = analyze_match(["python", "Python", " SQL "], "Python Developer", ["django", "django"])

        self.assertEqual(result["student_skills"].count("python"), 1)
        self.assertEqual(result["student_skills"].count("django"), 1)
        self.assertEqual(result["github_matched_skills"], ["django"])

    def test_missing_github_data_does_not_change_resume_match(self):
        skills = ["python", "sql"]
        without_github = analyze_match(skills, "Python Developer")
        with_empty_github = analyze_match(skills, "Python Developer", [])

        self.assertEqual(without_github["score"], with_empty_github["score"])
        self.assertEqual(without_github["missing_skills"], with_empty_github["missing_skills"])

    def test_optional_skills_affect_score_but_not_readiness(self):
        profile = ROLE_PROFILES["Python Developer"]
        result = analyze_match(profile["required"], "Python Developer")

        self.assertTrue(result["ready_for_role"])
        self.assertEqual(result["mandatory_coverage"], 100)
        self.assertEqual(result["optional_coverage"], 0)
        self.assertEqual(result["score"], 80)

    def test_zero_optional_requirements_are_handled_safely(self):
        profile = {
            "required": ["python", "sql"],
            "preferred": [],
            "tools": [], "projects": [], "interview_topics": [],
        }
        with patch.dict(ROLE_PROFILES, {"No Optional Role": profile}):
            result = analyze_match(["python"], "No Optional Role")

        self.assertFalse(result["ready_for_role"])
        self.assertIsNone(result["optional_coverage"])
        self.assertEqual(result["score"], 50)

        with patch.dict(ROLE_PROFILES, {"No Optional Role": profile}):
            ready = analyze_match(["python", "sql"], "No Optional Role")
        self.assertTrue(ready["ready_for_role"])
        self.assertEqual(ready["score"], 100)

    def test_recommends_multiple_roles_ready_now_and_excludes_selected_role(self):
        skills = ROLE_PROFILES["Frontend Developer"]["required"] + ["node.js", "python", "django", "sql"]
        result = recommend_alternative_roles(skills, "Python Developer")

        roles = [item["role"] for item in result["ready"]]
        self.assertIn("Frontend Developer", roles)
        self.assertIn("Full Stack Developer", roles)
        self.assertNotIn("Python Developer", roles)
        self.assertEqual(len(roles), len(set(roles)))

    def test_recommends_only_roles_with_enough_mandatory_overlap(self):
        skills = ROLE_PROFILES["Frontend Developer"]["required"]
        result = recommend_alternative_roles(skills, "Data Analyst")

        self.assertEqual([item["role"] for item in result["ready"]], ["Frontend Developer"])
        self.assertNotIn("Machine Learning Engineer", [item["role"] for item in result["enhancement"]])

    def test_no_immediately_applicable_roles_is_an_empty_ready_group(self):
        result = recommend_alternative_roles(["python", "sql", "git"], "Python Developer")

        self.assertEqual(result["ready"], [])
        self.assertEqual(result["enhancement"], [])

    def test_missing_optional_skills_does_not_block_ready_recommendation(self):
        result = recommend_alternative_roles(ROLE_PROFILES["Frontend Developer"]["required"], "Python Developer")
        frontend = next(item for item in result["ready"] if item["role"] == "Frontend Developer")

        self.assertTrue(frontend["ready_for_role"])
        self.assertEqual(frontend["missing_mandatory_skills"], [])
        self.assertEqual(frontend["missing_optional_skills"], ROLE_PROFILES["Frontend Developer"]["preferred"])

    def test_missing_mandatory_skills_are_explained_for_enhancement_roles(self):
        profile = ROLE_PROFILES["Frontend Developer"]
        result = recommend_alternative_roles(profile["required"][:5], "Python Developer")
        frontend = next(item for item in result["enhancement"] if item["role"] == "Frontend Developer")

        self.assertFalse(frontend["ready_for_role"])
        self.assertEqual(frontend["missing_mandatory_skills"], profile["required"][5:])
        self.assertIn("mandatory", frontend["explanation"])

    def test_missing_github_profile_is_supported_without_penalty(self):
        skills = ROLE_PROFILES["Frontend Developer"]["required"]
        without_github = recommend_alternative_roles(skills, "Python Developer")
        with_empty_github = recommend_alternative_roles(skills, "Python Developer", [])

        self.assertEqual(without_github, with_empty_github)

    def test_github_explicit_skills_can_complete_an_alternative_role(self):
        profile = ROLE_PROFILES["Frontend Developer"]
        result = recommend_alternative_roles(profile["required"][:-1], "Python Developer", ["rest api"])
        frontend = next(item for item in result["ready"] if item["role"] == "Frontend Developer")

        self.assertIn("rest api", frontend["github_matched_skills"])
        self.assertIn("explicit public project descriptions", frontend["explanation"])


class GitHubServiceTests(TestCase):
    @staticmethod
    def response(data):
        response = Mock(status_code=200, headers={}, json=lambda: data)
        response.raise_for_status.return_value = None
        return response

    @patch("career.services.github.requests.get")
    def test_returns_role_ranked_public_repository_metadata(self, get):
        get.side_effect = [
            self.response({"name": "Dev", "public_repos": 1, "followers": 2, "html_url": "https://github.com/dev"}),
            self.response([{
                "name": "django-api", "description": "REST API with Django", "language": "Python",
                "stargazers_count": 4, "forks_count": 2, "updated_at": "2026-01-01T00:00:00Z",
                "html_url": "https://github.com/dev/django-api",
            }]),
        ]

        result = fetch_github_profile("dev", "Python Developer")

        self.assertEqual(result["repository_count"], 1)
        self.assertEqual(result["total_forks"], 2)
        self.assertGreater(result["top_repos"][0]["relevance"], 0)
        self.assertEqual(set(result["portfolio_skills"]), {"django", "rest api"})
        self.assertEqual(get.call_count, 2)

    @patch("career.services.github.requests.get")
    def test_repository_language_alone_is_not_counted_as_a_skill(self, get):
        get.side_effect = [
            self.response({"name": "Dev", "public_repos": 1}),
            self.response([{
                "name": "python-project", "description": "A starter repository",
                "language": "Python", "html_url": "https://github.com/dev/python-project",
            }]),
        ]

        result = fetch_github_profile("dev", "Python Developer")

        self.assertNotIn("python", result["portfolio_skills"])
        self.assertEqual(result["languages"], {"Python": 1})

    @patch("career.services.github.requests.get")
    def test_rejects_invalid_username_before_network_call(self, get):
        with self.assertRaises(ValueError):
            fetch_github_profile("bad/name")
        get.assert_not_called()

    @patch("career.services.github.requests.get")
    def test_rate_limit_response_has_a_specific_exception(self, get):
        get.return_value = Mock(status_code=403, headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "123"})
        with self.assertRaises(GitHubRateLimitError):
            fetch_github_profile("dev")

    @override_settings(GITHUB_TOKEN="test-token-never-logged")
    @patch("career.services.github.requests.get")
    def test_all_profile_requests_use_configured_bearer_token(self, get):
        get.side_effect = [
            self.response({"name": "Dev", "public_repos": 0}),
            self.response([]),
        ]
        fetch_github_profile("dev")
        self.assertEqual(get.call_count, 2)
        for call in get.call_args_list:
            self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer test-token-never-logged")

    @patch("career.services.github.requests.get")
    def test_invalid_token_response_is_specific(self, get):
        get.return_value = Mock(status_code=401, headers={})
        with self.assertRaisesMessage(ValueError, "invalid or expired"):
            fetch_github_profile("dev")

    @override_settings(GITHUB_TOKEN="test-token-never-logged")
    @patch("career.services.github.requests.get")
    def test_rate_limit_diagnostic_reports_quota_without_token(self, get):
        get.return_value = self.response({"resources": {"core": {"limit": 5000, "remaining": 4999, "reset": 123}}})
        result = get_github_rate_limit()
        self.assertTrue(result["token_configured"])
        self.assertTrue(result["token_recognized"])
        self.assertEqual(result["remaining"], 4999)
        self.assertNotIn("test-token-never-logged", repr(result))

    @patch("career.services.github.requests.get")
    def test_rate_limit_diagnostic_still_reports_all_buckets_when_core_is_exhausted(self, get):
        response = self.response({"resources": {"core": {"limit": 60, "remaining": 0, "reset": 1795864799}, "search": {"limit": 10, "remaining": 10, "reset": 1795864323}}})
        response.headers = {"X-RateLimit-Limit": "60", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1795864799", "X-RateLimit-Resource": "core"}
        get.return_value = response
        result = get_github_rate_limit()
        self.assertEqual(result["remaining"], 0)
        self.assertEqual(result["resources"]["search"]["remaining"], 10)


class OllamaServiceTests(TestCase):
    def test_generate_json_handles_local_model_response(self):
        response = Mock()
        response.json.return_value = {"response": json.dumps({"ok": True})}
        response.raise_for_status.return_value = None
        with patch("career.services.ollama.requests.post", return_value=response):
            self.assertEqual(generate_json("Return JSON"), {"ok": True})

    @patch("career.services.ollama.requests.post", side_effect=requests.ConnectionError)
    def test_unavailable_ollama_uses_the_built_in_roadmap_fallback(self, _post):
        result = create_roadmap({"role": "Python Developer", "missing_skills": ["django"]})

        self.assertTrue(result["source"].startswith("Built-in"))
        self.assertEqual(len(result["weeks"]), 4)

    @patch("career.services.ollama.generate_json", return_value=None)
    def test_roadmap_fallback_is_four_weeks(self, _generate):
        result = create_roadmap({"role": "Python Developer", "missing_skills": ["django"]})
        self.assertTrue(result["source"].startswith("Built-in"))
        self.assertEqual(len(result["weeks"]), 4)
        self.assertTrue(all(week["tasks"] and week["resources"] for week in result["weeks"]))

    @patch("career.services.ollama.generate_json")
    def test_roadmap_replaces_unverified_resource_names(self, generate):
        generate.return_value = {"weeks": [{
            "objective": "Learn", "topics": ["Python"], "tasks": ["Build", "Test"],
            "outcome": "A small API", "resources": ["unverified title"],
        } for _ in range(4)]}
        result = create_roadmap({"role": "Python Developer", "missing_skills": ["django"]})
        self.assertEqual(result["weeks"][0]["resources"], ["Official Python tutorial", "Exercism Python track"])


class InterviewServiceTests(TestCase):
    def test_questions_are_role_specific(self):
        questions = interview_questions("Data Analyst")
        self.assertEqual(len(questions), 4)
        self.assertIn("SQL", questions[0])

    @patch("career.services.interview.generate_json", return_value=None)
    def test_generated_frontend_questions_are_frontend_specific(self, _generate):
        questions = generate_interview_questions("Frontend Developer")
        self.assertEqual(len(questions), 4)
        self.assertTrue(any("React" in question or "CSS" in question or "DOM" in question for question in questions))

    @patch("career.services.interview.generate_json", return_value=None)
    def test_offline_answer_feedback_is_bounded_and_structured(self, _generate):
        feedback = evaluate_answer("Python Developer", "How would you test an API?", "For example, I would test invalid inputs and measure response behavior.")
        self.assertTrue(0 <= feedback["score"] <= 100)
        self.assertTrue(feedback["strengths"])
        self.assertTrue(feedback["improvements"])
        self.assertEqual(feedback["source"], "Built-in practice rubric (local AI unavailable)")

    @patch("career.services.interview.generate_json", return_value={"score": 120, "feedback": "", "strengths": [], "improvements": []})
    def test_invalid_ai_feedback_uses_fallback(self, _generate):
        feedback = evaluate_answer("Python Developer", "Explain SQL joins", "I would compare examples and test the output.")
        self.assertTrue(feedback["source"].startswith("Built-in"))

    @patch("career.services.interview.generate_json", return_value=None)
    def test_irrelevant_answer_receives_low_fallback_score(self, _generate):
        feedback = evaluate_answer("Python Developer", "How would you test an API?", "I enjoy cooking pizza and watching movies.")
        self.assertLess(feedback["score"], 20)
        self.assertIn("unrelated", feedback["feedback"].lower())

    @patch("career.services.interview.generate_json", return_value=None)
    def test_empty_answer_receives_zero_fallback_score(self, _generate):
        feedback = evaluate_answer("Python Developer", "How would you test an API?", "")
        self.assertEqual(feedback["score"], 0)
        self.assertEqual(feedback["strengths"], [])

    @patch("career.services.interview.generate_json", return_value=None)
    def test_partial_answer_receives_partial_fallback_score(self, _generate):
        feedback = evaluate_answer("Python Developer", "Explain SQL joins", "A join combines tables using a related on key.")
        self.assertGreater(feedback["score"], 0)
        self.assertLess(feedback["score"], 70)

    @patch("career.services.interview.generate_json", return_value=None)
    def test_complete_answer_scores_higher_than_incomplete_answer(self, _generate):
        incomplete = evaluate_answer("Python Developer", "How would you test an API?", "Use unit test assertions for invalid input.")
        complete = evaluate_answer(
            "Python Developer",
            "How would you test an API?",
            "I would use pytest unit tests and integration tests to call each endpoint. "
            "I would assert successful status codes and JSON responses, and test invalid input, authentication, edge cases, and mocks.",
        )
        self.assertLess(incomplete["score"], complete["score"])
        self.assertGreaterEqual(complete["score"], 70)

    @patch("career.services.interview.generate_json", return_value={"response": "not-json"})
    def test_invalid_ollama_json_shape_uses_fallback(self, _generate):
        feedback = evaluate_answer("Python Developer", "How would you test an API?", "I would use unit tests and pytest.")
        self.assertTrue(feedback["source"].startswith("Built-in"))

    @patch("career.services.interview.generate_json", return_value={
        "rubric": {
            "relevance": 90,
            "technical_correctness": 80,
            "completeness": 75,
            "practical_understanding": 85,
            "clarity": 90,
        },
        "feedback": "The answer gave a clear API testing approach.",
        "strengths": ["Described endpoint testing."],
        "improvements": ["Add authentication edge cases."],
    })
    def test_ollama_rubric_dimensions_calculate_weighted_score(self, _generate):
        feedback = evaluate_answer("Python Developer", "How would you test an API?", "I would test endpoints with pytest.")
        self.assertEqual(feedback["score"], 83)
        self.assertTrue(feedback["source"].startswith("Local AI"))

    def test_overall_score_is_average_of_individual_scores(self):
        records = [
            Mock(feedback={"score": 10, "strengths": [], "improvements": [], "source": "Test"}),
            Mock(feedback={"score": 20, "strengths": [], "improvements": [], "source": "Test"}),
            Mock(feedback={"score": 0, "strengths": [], "improvements": [], "source": "Test"}),
            Mock(feedback={"score": 30, "strengths": [], "improvements": [], "source": "Test"}),
        ]
        summary = summarize_interview(records)
        self.assertEqual(summary["score"], 15)


class CareerViewTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="career-user", password="Strong-test-password-52")
        self.other_user = get_user_model().objects.create_user(username="other-user", password="Strong-test-password-53")

    def test_authentication_required_for_workspace_and_resume_upload(self):
        response = self.client.get(reverse("workspace"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('workspace')}")
        response = self.client.post(reverse("analyze_resume"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_resume_upload_saves_analysis_without_saving_pdf(self):
        document = pymupdf.open()
        page = document.new_page()
        page.insert_text((72, 72), "EDUCATION\nComputer Science\nSKILLS\nPython Django SQL REST API Git\nPROJECTS\nBuilt a Django REST API project with Python and SQL")
        pdf_bytes = document.tobytes()
        document.close()
        self.client.force_login(self.user)
        upload = SimpleUploadedFile("resume.pdf", pdf_bytes, content_type="application/pdf")

        response = self.client.post(reverse("analyze_resume"), {"resume": upload, "role": "Python Developer"})

        self.assertEqual(response.status_code, 302)
        analysis = ResumeAnalysis.objects.get(user=self.user)
        self.assertIn("python", analysis.skills)
        self.assertIn("Django", analysis.sections["projects"])
        self.assertFalse(hasattr(analysis, "file"))

    def test_missing_github_profile_still_renders_a_resume_match(self):
        profile = ROLE_PROFILES["Python Developer"]
        ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=["python"], sections={}, match_data={},
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("workspace_section", kwargs={"section": "match"}))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["result"]["score"],
            round(100 * (0.80 / len(profile["required"]) + 0.20 * 0)),
        )
        self.assertContains(response, "Missing GitHub information does not count against your match.")

    def test_dashboard_renders_alternative_role_recommendations(self):
        ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=ROLE_PROFILES["Frontend Developer"]["required"], sections={}, match_data={},
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("workspace"))

        self.assertContains(response, "YOUR CAREER OPPORTUNITIES")
        self.assertContains(response, "Ready to Apply")
        self.assertContains(response, "Frontend Developer")
        self.assertContains(response, "NO MANDATORY SKILL ENHANCEMENT REQUIRED")

    def test_alternative_role_link_opens_that_role_analysis(self):
        ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=["html"], sections={}, match_data={},
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("workspace_section", kwargs={"section": "match"}),
            {"role": "Frontend Developer"},
        )

        self.assertEqual(response.context["result"]["role"], "Frontend Developer")

    def test_role_navigation_reuses_resume_and_github_profile_for_selected_role(self):
        ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=["html"], sections={"projects": ["Frontend project"]}, match_data={},
        )
        GitHubAnalysis.objects.create(
            user=self.user, username="dev", profile_data={"portfolio_skills": ["javascript"]},
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("workspace_section", kwargs={"section": "match"}),
            {"role": "Frontend Developer"},
        )

        self.assertEqual(response.context["result"]["role"], "Frontend Developer")
        self.assertIn("html", response.context["result"]["resume_skills"])
        self.assertIn("javascript", response.context["result"]["github_skills"])
        self.assertEqual(response.context["result"]["sections"]["projects"], ["Frontend project"])
        self.assertContains(response, "Back to Career Opportunities")
        self.assertContains(response, f'href="{reverse("workspace")}"')
        self.assertContains(response, f'href="{reverse("workspace_section", kwargs={"section": "match"})}"')
        self.assertEqual(ResumeAnalysis.objects.filter(user=self.user).count(), 1)

    def test_different_alternative_roles_render_different_role_specific_results(self):
        ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=["html", "css", "javascript", "react", "git", "rest api"],
            sections={}, match_data={},
        )
        self.client.force_login(self.user)

        frontend = self.client.get(
            reverse("workspace_section", kwargs={"section": "match"}),
            {"role": "Frontend Developer"},
        )
        full_stack = self.client.get(
            reverse("workspace_section", kwargs={"section": "match"}),
            {"role": "Full Stack Developer"},
        )

        self.assertEqual(frontend.context["result"]["role"], "Frontend Developer")
        self.assertEqual(full_stack.context["result"]["role"], "Full Stack Developer")
        self.assertNotEqual(frontend.context["result"]["required_skills"], full_stack.context["result"]["required_skills"])

    def test_returning_to_career_opportunities_preserves_saved_analysis(self):
        analysis = ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=["html"], sections={}, match_data={},
        )
        self.client.force_login(self.user)

        self.client.get(
            reverse("workspace_section", kwargs={"section": "match"}),
            {"role": "Frontend Developer"},
        )
        response = self.client.get(reverse("workspace"))

        self.assertEqual(response.context["result"]["role"], "Python Developer")
        self.assertEqual(response.context["resume_history"][0].pk, analysis.pk)

    def test_missing_analysis_shows_resume_analyzer_link(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("workspace_section", kwargs={"section": "match"}))

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["result"])
        self.assertContains(response, "Start with a resume analysis.")
        self.assertContains(response, f'href="{reverse("workspace_section", kwargs={"section": "resume"})}"')

    def test_invalid_role_does_not_fall_back_or_redirect_to_resume(self):
        ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=["python"], sections={}, match_data={},
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("workspace_section", kwargs={"section": "match"}),
            {"role": "Not A Supported Role"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["invalid_role"])
        self.assertIsNone(response.context["result"])
        self.assertContains(response, "That job role is not supported.")
        self.assertNotContains(response, "Start with a resume analysis.")

    def test_workspace_uses_only_the_authenticated_users_analysis(self):
        ResumeAnalysis.objects.create(
            user=self.other_user, role="Frontend Developer", resume_name="other.pdf",
            skills=ROLE_PROFILES["Frontend Developer"]["required"], sections={}, match_data={},
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("workspace_section", kwargs={"section": "match"}))

        self.assertIsNone(response.context["result"])

    @patch("career.views.fetch_github_profile")
    def test_explicit_github_description_skills_are_included_in_the_match(self, fetch_profile):
        fetch_profile.return_value = {
            "username": "dev", "portfolio_skills": ["django"],
            "languages": {"Python": 1},
        }
        ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=["python"], sections={}, match_data={},
        )
        self.client.force_login(self.user)

        self.client.post(reverse("analyze_github"), {"username": "dev"})

        github = GitHubAnalysis.objects.get(user=self.user)
        self.assertEqual(github.profile_data["portfolio_skills"], ["django"])
        self.assertIn("django", self.user.resume_analyses.first().match_data["matched_skills"])

    @patch("career.views.create_roadmap")
    def test_perfect_match_does_not_allow_unnecessary_roadmap_generation(self, create_roadmap):
        profile = ROLE_PROFILES["Python Developer"]
        ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="resume.pdf",
            skills=profile["required"], sections={}, match_data={},
        )
        self.client.force_login(self.user)

        response = self.client.get(reverse("workspace_section", kwargs={"section": "match"}))
        self.assertContains(response, "YOU ARE READY FOR THIS ROLE!")
        self.assertContains(response, "Explore Another Job Role")
        self.assertNotContains(response, "Generate a personalized learning roadmap")

        response = self.client.post(reverse("generate_roadmap"))
        self.assertRedirects(response, reverse("workspace_section", kwargs={"section": "match"}))
        create_roadmap.assert_not_called()

    def test_user_cannot_see_or_change_another_users_records(self):
        analysis = ResumeAnalysis.objects.create(
            user=self.user, role="Python Developer", resume_name="private-resume.pdf",
            skills=["python"], sections={}, match_data={"role": "Python Developer", "score": 80},
        )
        roadmap = Roadmap.objects.create(user=self.user, resume_analysis=analysis, role=analysis.role, content={"weeks": []})
        task = RoadmapTask.objects.create(roadmap=roadmap, week=1, position=1, title="Private task")
        self.client.force_login(self.other_user)

        response = self.client.get(reverse("workspace_section", kwargs={"section": "resume"}))
        self.assertIsNone(response.context["result"])
        response = self.client.post(reverse("toggle_roadmap_task", kwargs={"task_id": task.id}))
        self.assertEqual(response.status_code, 404)
        task.refresh_from_db()
        self.assertFalse(task.completed)

    def test_all_workspace_sections_render_for_authenticated_users(self):
        self.client.force_login(self.user)
        for section in ("overview", "resume", "github", "match", "roadmap", "interview", "progress"):
            with self.subTest(section=section):
                response = self.client.get(reverse("workspace_section", kwargs={"section": section}))
                self.assertEqual(response.status_code, 200)

    def test_resume_page_renders_drop_upload_and_role_profile_counts(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("workspace_section", kwargs={"section": "resume"}))

        self.assertContains(response, 'id="resume-dropzone"')
        self.assertContains(response, 'id="resume-file-name"')
        self.assertContains(response, 'id="role-summary"')
        for role in ROLE_PROFILES:
            with self.subTest(role=role):
                self.assertContains(response, f'data-required="{len(ROLE_PROFILES[role]["required"])}"')

    @patch("career.views.create_roadmap")
    def test_roadmap_tasks_persist_and_progress_updates(self, create_roadmap):
        self.client.force_login(self.user)
        analysis = ResumeAnalysis.objects.create(
            user=self.user,
            role="Python Developer",
            resume_name="resume.pdf",
            skills=["python"],
            sections={"projects": "Portfolio API"},
            match_data={"role": "Python Developer", "score": 30, "matched_skills": ["python"], "missing_skills": ["django"]},
        )
        weeks = [{
            "objective": f"Week {number}", "topics": ["Django"], "tasks": [f"Task {number}"],
            "outcome": f"Outcome {number}", "resources": ["Official Python tutorial"],
        } for number in range(1, 5)]
        create_roadmap.return_value = {"source": "Test fallback", "weeks": weeks}

        response = self.client.post(reverse("generate_roadmap"))

        self.assertRedirects(response, reverse("workspace_section", kwargs={"section": "roadmap"}))
        roadmap = Roadmap.objects.get(user=self.user, resume_analysis=analysis)
        self.assertEqual(roadmap.tasks.count(), 4)
        task = roadmap.tasks.first()
        self.client.post(reverse("toggle_roadmap_task", kwargs={"task_id": task.id}))
        task.refresh_from_db()
        self.assertTrue(task.completed)
        response = self.client.get(reverse("workspace_section", kwargs={"section": "roadmap"}))
        self.assertEqual(response.context["metrics"]["roadmap_progress"], 25)

    @patch("career.views.evaluate_answer", return_value={
        "score": 75, "feedback": "Clear answer.", "strengths": ["Reasoned"], "improvements": ["Add tests"], "source": "Test",
    })
    def test_interview_session_advances_and_completes(self, _evaluate):
        self.client.force_login(self.user)
        self.client.post(reverse("start_interview"), {"role": "Python Developer"})
        session = InterviewSession.objects.get(user=self.user)
        for _ in range(len(session.questions)):
            self.client.post(reverse("submit_interview_answer", kwargs={"session_id": session.id}), {"answer": "A careful example answer with test results."})
            session.refresh_from_db()
            if session.status == "active":
                self.assertContains(self.client.get(reverse("workspace_section", kwargs={"section": "interview"})), "FEEDBACK ON YOUR LAST ANSWER")
        self.assertEqual(session.status, "completed")
        self.assertEqual(session.summary["score"], 75)
        self.assertEqual(session.answers.count(), 4)
        results = self.client.get(f"{reverse('workspace_section', kwargs={'section': 'interview'})}?session={session.id}")
        self.assertContains(results, f'href="{reverse("interview_roles")}"')
        self.assertContains(results, "Retake This Role")

    @patch("career.views.generate_interview_questions", side_effect=[
        ["Python question 1", "Python question 2", "Python question 3", "Python question 4"],
        ["Python retake 1", "Python retake 2", "Python retake 3", "Python retake 4"],
        ["Frontend question 1", "Frontend question 2", "Frontend question 3", "Frontend question 4"],
    ])
    def test_multiple_attempts_retake_and_role_switch_are_separate(self, _questions):
        self.client.force_login(self.user)
        first = self.client.post(reverse("start_interview"), {"role": "Python Developer"})
        python_first = InterviewSession.objects.filter(user=self.user, role="Python Developer").latest("id")
        self.assertEqual(python_first.attempt_number, 1)
        second = self.client.post(reverse("start_interview"), {"role": "Python Developer"})
        python_second = InterviewSession.objects.filter(user=self.user, role="Python Developer").latest("id")
        self.assertNotEqual(python_first.id, python_second.id)
        self.assertEqual(python_second.attempt_number, 2)
        frontend = self.client.post(reverse("start_interview"), {"role": "Frontend Developer"})
        frontend_session = InterviewSession.objects.filter(user=self.user, role="Frontend Developer").get()
        self.assertEqual(frontend_session.attempt_number, 1)
        self.assertTrue(frontend_session.questions[0].startswith("Frontend"))
        self.assertTrue(python_second.questions[0].startswith("Python retake"))
        self.assertEqual(first.status_code, 302)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(frontend.status_code, 302)

    def test_user_cannot_open_another_users_interview_result(self):
        own = InterviewSession.objects.create(
            user=self.user, role="Python Developer", questions=["Question"], status="completed",
            summary={"score": 80},
        )
        other = InterviewSession.objects.create(
            user=self.other_user, role="Frontend Developer", questions=["Question"], status="completed",
            summary={"score": 90},
        )
        self.client.force_login(self.user)
        allowed = self.client.get(reverse("interview_result", kwargs={"session_id": own.id}))
        denied = self.client.get(reverse("interview_result", kwargs={"session_id": other.id}))
        self.assertEqual(allowed.status_code, 302)
        self.assertEqual(denied.status_code, 404)

    def test_completed_attempt_cannot_be_submitted_again(self):
        self.client.force_login(self.user)
        session = InterviewSession.objects.create(
            user=self.user,
            role="Python Developer",
            questions=["Question"],
            status="completed",
            summary={"score": 70},
        )
        before_answers = session.answers.count()
        response = self.client.post(
            reverse("submit_interview_answer", kwargs={"session_id": session.id}),
            {"answer": "This must not overwrite the result."},
        )
        session.refresh_from_db()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(session.answers.count(), before_answers)
        self.assertEqual(session.summary["score"], 70)

    def test_interview_history_lists_attempt_ids_and_roles(self):
        self.client.force_login(self.user)
        InterviewSession.objects.create(
            user=self.user, role="Python Developer", attempt_number=1,
            questions=["Question"], status="completed", summary={"score": 55},
        )
        InterviewSession.objects.create(
            user=self.user, role="Frontend Developer", attempt_number=1,
            questions=["Question"], status="completed", summary={"score": 65},
        )
        response = self.client.get(reverse("interview_history"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Python Developer")
        self.assertContains(response, "Frontend Developer")

    def test_role_selection_uses_only_supported_roles_and_shows_attempt_info(self):
        self.client.force_login(self.user)
        InterviewSession.objects.create(
            user=self.user, role="Python Developer", attempt_number=1,
            questions=["Question"], status="completed", summary={"score": 72},
        )
        response = self.client.get(reverse("interview_roles"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [card["name"] for card in response.context["role_cards"]],
            list(ROLE_PROFILES),
        )
        self.assertContains(response, "Python Developer")
        self.assertContains(response, "Latest score")
        self.assertContains(response, "72%")
        self.assertContains(response, reverse("start_interview"))
        self.assertNotContains(response, "Backend Developer")

    @patch("career.views.generate_interview_questions", return_value=[
        "Frontend HTML question", "Frontend CSS question",
        "Frontend React question", "Frontend DOM question",
    ])
    def test_role_selection_starts_fresh_role_specific_session(self, _questions):
        self.client.force_login(self.user)
        old_session = InterviewSession.objects.create(
            user=self.user, role="Python Developer", attempt_number=1,
            questions=["Old question"], status="completed", summary={"score": 72},
        )
        chooser = self.client.get(reverse("interview_roles"))
        self.assertEqual(chooser.status_code, 200)
        response = self.client.post(reverse("start_interview"), {"role": "Frontend Developer"})
        new_session = InterviewSession.objects.exclude(pk=old_session.pk).get(user=self.user)
        self.assertEqual(new_session.role, "Frontend Developer")
        self.assertEqual(new_session.attempt_number, 1)
        self.assertNotEqual(new_session.id, old_session.id)
        self.assertEqual(new_session.questions[0], "Frontend HTML question")
        self.assertEqual(old_session.questions, ["Old question"])
        self.assertIn(f"session={new_session.id}", response.url)
        active = self.client.get(response.url)
        self.assertContains(active, "Frontend HTML question")


class GitHubEvidenceTests(TestCase):
    def test_authenticity_calculation_handles_missing_and_empty_dimensions(self):
        missing = calculate_authenticity_evidence({})
        empty_commit = calculate_authenticity_evidence({"dimensions": {"commit_history": {"available": False, "score": None}}})
        self.assertIsNone(missing["score"])
        self.assertIsNone(empty_commit["score"])
        self.assertEqual(missing["category"], "Unavailable")

    @patch("career.services.github._cached_json", side_effect=ConnectionError("GitHub unavailable"))
    def test_repository_api_failure_emits_consistent_unavailable_dimensions(self, _get_json):
        result = analyze_repositories("owner", [{"name": "demo", "language": "Python"}], {})["repositories"][0]
        self.assertEqual(set(result["dimensions"]), {"commit_history", "code_quality", "implementation_depth", "documentation", "testing", "ownership"})
        self.assertFalse(result["dimensions"]["commit_history"]["available"])
        self.assertIsNone(result["dimensions"]["commit_history"]["score"])
        self.assertEqual(result["authenticity"]["category"], "Unavailable")

    @patch("career.services.github._cached_json")
    def test_empty_commit_history_is_unavailable_not_zero_evidence(self, get_json):
        get_json.side_effect = [[], []]
        result = analyze_repositories("owner", [{"name": "demo", "language": "Python"}], {})["repositories"][0]
        self.assertFalse(result["dimensions"]["commit_history"]["available"])
        self.assertIsNone(result["dimensions"]["commit_history"]["score"])
        self.assertIn("empty public commit history", result["dimensions"]["commit_history"]["evidence"][0])

    def test_originality_exact_and_near_similarity_are_evidence_categories(self):
        exact = compare_sources("def greet():\n    return 'hello'", "def greet():\n    return 'hello'", "app.py", "source.py", "Python")
        near = compare_sources("def greet():\n    return 'hello'\n\ndef extra():\n    return 1", "def greet():\n    return 'hello'", "app.py", "source.py", "Python")
        self.assertEqual(exact["match_type"], "exact_duplicate")
        self.assertTrue(near["match"])
        self.assertIn(near["match_type"], {"high_similarity", "moderate_similarity"})

    def test_originality_excludes_dependencies_and_reports_insufficient_without_source_corpus(self):
        result = scan_repository({"fork": False, "source_contents": [
            {"path": "node_modules/pkg/index.js", "content": "same", "size": 4},
            {"path": "app.py", "content": "print('hello')", "size": 14},
        ]})
        self.assertEqual(result["assessment"], "Insufficient Evidence")
        self.assertEqual(result["coverage"]["files_considered"], 1)
        self.assertFalse(result["coverage"]["public_comparison_performed"])

    def test_originality_scan_is_persisted_to_analysis_owner(self):
        user = get_user_model().objects.create_user(username="scan-owner", password="password123")
        record = GitHubAnalysis.objects.create(user=user, username="owner", profile_data={}, analysis_data={})
        scan = ProjectOriginalityScan.objects.create(user=user, github_analysis=record, repository_name="demo", assessment={"category": "Insufficient evidence"})
        self.assertEqual(ProjectOriginalityScan.objects.filter(user=user).get().pk, scan.pk)

    def test_repository_detail_and_compare_routes_are_owner_scoped(self):
        user = get_user_model().objects.create_user(username="owner", password="password123")
        other = get_user_model().objects.create_user(username="other", password="password123")
        GitHubAnalysis.objects.create(user=user, username="owner", profile_data={}, analysis_data={"repositories": [{
            "name": "demo", "description": "demo", "language": "Python", "stars": 0, "forks": 0,
            "authenticity": {"score": 50, "category": "Limited development evidence", "calculation": "weighted", "disclaimer": "not authorship"},
            "dimensions": {}, "technologies": [], "source_files": [], "code_quality_observations": [], "positive_evidence": [], "areas_for_improvement": [],
            "ai_summary": {"source": "test", "ai_status": "success", "model": "test", "purpose": "A demo", "architecture": "Layered", "technologies": "Python, Django", "important_parts": "- settings.py", "improvements": "Clarify the README and add tests.", "mismatches": []},
        }]})
        self.client.force_login(user)
        detail = self.client.get(reverse("github_repository_detail", kwargs={"repository": "demo"}))
        compare = self.client.get(reverse("github_compare"), {"repo": "demo"})
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "Clarify the README and add tests.")
        self.assertNotContains(detail, ">C</li>")
        self.assertEqual(compare.status_code, 200)
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("github_repository_detail", kwargs={"repository": "demo"})).status_code, 302)

    @patch("career.views.explain_originality", return_value={"ai_status": "fallback", "model": "test", "summary": "bounded evidence"})
    @patch("career.views.scan_repository")
    @patch("career.views.discover_public_matches")
    @patch("career.views.fetch_repository_for_originality")
    def test_public_source_scan_saves_complete_result(self, fetch, discover, scan, _explain):
        user = get_user_model().objects.create_user(username="scan-user", password="password123")
        record = GitHubAnalysis.objects.create(user=user, username="owner", profile_data={}, analysis_data={"repositories": [{"name": "demo", "url": "https://github.com/owner/demo"}]})
        snapshot = {"name": "demo", "source_contents": [{"path": "app.py", "content": "print('hello')", "size": 14}], "comparison_contents": []}
        fetch.return_value = snapshot
        discover.return_value = {"matches": [], "sources": [], "coverage": {"status": "searched", "searched": True}}
        scan.return_value = {"origin": {}, "matches": [{"source_kind": "github_code_search", "source_name": "public/source", "source_url": "https://github.com/public/source", "candidate_file": "app.py", "source_file": "main.py", "match_type": "high_similarity", "score": 88.0, "evidence": ["Shared normalized code sections."]}], "potential_sources": [], "assessment": "Possible Copied Content", "development": {}, "coverage": {"files_considered": 1, "search": {"status": "searched"}}}
        self.client.force_login(user)
        response = self.client.post(reverse("github_repository_detail", kwargs={"repository": "demo"}))
        saved = ProjectOriginalityScan.objects.get(github_analysis=record, repository_name="demo")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(saved.assessment["category"], "Possible Copied Content")
        self.assertEqual(saved.matches.count(), 1)

    @patch("career.views.fetch_repository_for_originality", side_effect=GitHubRateLimitError("quota exhausted", resource="search", limit="30", remaining="0", reset="123"))
    def test_rate_limited_scan_is_saved_as_failed_without_replacing_history(self, _fetch):
        user = get_user_model().objects.create_user(username="rate-user", password="password123")
        record = GitHubAnalysis.objects.create(user=user, username="owner", profile_data={}, analysis_data={"repositories": [{"name": "demo", "url": "https://github.com/owner/demo"}]})
        previous = ProjectOriginalityScan.objects.create(user=user, github_analysis=record, repository_name="demo", status="COMPLETED", assessment={"category": "Originality Evidence Found"})
        self.client.force_login(user)
        response = self.client.post(reverse("github_repository_detail", kwargs={"repository": "demo"}), {"fresh_scan": "1"})
        failed = ProjectOriginalityScan.objects.exclude(pk=previous.pk).get(repository_name="demo")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(failed.status, "FAILED")
        self.assertEqual(failed.coverage["resource"], "search")
        self.assertTrue(ProjectOriginalityScan.objects.filter(pk=previous.pk, status="COMPLETED").exists())

    def test_profile_url_is_normalized_and_invalid_path_rejected(self):
        self.assertEqual(normalize_username("https://github.com/octocat"), "octocat")
        with self.assertRaises(ValueError):
            normalize_username("github.com/octocat/project")

    def test_source_code_evidence_is_separate_from_self_declared_evidence(self):
        evidence = extract_skill_evidence([{"evidence": [
            {"skill": "django", "source": "self_declared", "evidence": [{"file": "README.md"}]},
            {"skill": "django", "source": "source_code", "evidence": [{"file": "settings.py"}]},
        ]}])
        self.assertEqual({item["source"] for item in evidence}, {"self_declared", "source_code"})

    def test_authenticity_score_discloses_that_it_is_evidence_not_authorship(self):
        result = calculate_authenticity_evidence({"dimensions": {
            "commit_history": {"score": 80}, "code_quality": {"score": 80}, "implementation_depth": {"score": 80},
            "documentation": {"score": 80}, "testing": {"score": 80}, "ownership": {"score": 80},
        }})
        self.assertEqual(result["score"], 80)
        self.assertIn("not proof of human authorship", result["disclaimer"])
