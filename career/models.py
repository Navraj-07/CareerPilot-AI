from django.conf import settings
from django.db import models


class StudentProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="career_profile")
    target_role = models.CharField(max_length=80, blank=True)
    github_username = models.CharField(max_length=39, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Career profile for {self.user.username}"


class ResumeAnalysis(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="resume_analyses")
    role = models.CharField(max_length=80)
    resume_name = models.CharField(max_length=255)
    skills = models.JSONField(default=list)
    sections = models.JSONField(default=dict)
    match_data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.role} resume analysis for {self.user.username}"


class GitHubAnalysis(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="github_analyses")
    username = models.CharField(max_length=39)
    profile_data = models.JSONField(default=dict)
    analysis_data = models.JSONField(default=dict, blank=True)
    authenticity_score = models.PositiveSmallIntegerField(null=True, blank=True)
    ai_summary = models.JSONField(default=dict, blank=True)
    interview_questions = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class GitHubSkillEvidence(models.Model):
    analysis = models.ForeignKey(GitHubAnalysis, on_delete=models.CASCADE, related_name="skill_evidence")
    skill = models.CharField(max_length=80)
    source = models.CharField(max_length=32)
    confidence = models.PositiveSmallIntegerField(default=0)
    evidence = models.JSONField(default=list)

    class Meta:
        ordering = ["-confidence", "skill"]
        constraints = [
            models.UniqueConstraint(fields=["analysis", "skill", "source"], name="unique_github_skill_evidence")
        ]


class ProjectOriginalityScan(models.Model):
    STATUS_CHOICES = [("COMPLETED", "Completed"), ("PARTIAL", "Partial"), ("FAILED", "Failed")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="github_originality_scans")
    github_analysis = models.ForeignKey(GitHubAnalysis, on_delete=models.CASCADE, related_name="originality_scans")
    repository_name = models.CharField(max_length=255)
    repository_url = models.URLField(blank=True)
    origin_data = models.JSONField(default=dict)
    similarity_data = models.JSONField(default=dict)
    development_data = models.JSONField(default=dict)
    assessment = models.JSONField(default=dict)
    ai_explanation = models.JSONField(default=dict, blank=True)
    coverage = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="COMPLETED")
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ProjectSimilarityMatch(models.Model):
    scan = models.ForeignKey(ProjectOriginalityScan, on_delete=models.CASCADE, related_name="matches")
    source_kind = models.CharField(max_length=32, default="local_scan")
    source_name = models.CharField(max_length=255, blank=True)
    source_url = models.URLField(blank=True)
    source_created_at = models.DateTimeField(null=True, blank=True)
    candidate_file = models.CharField(max_length=500)
    source_file = models.CharField(max_length=500, blank=True)
    match_type = models.CharField(max_length=40)
    similarity_score = models.FloatField(null=True, blank=True)
    evidence = models.JSONField(default=list)

    class Meta:
        ordering = ["-similarity_score", "candidate_file"]


class Roadmap(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="roadmaps")
    resume_analysis = models.ForeignKey(ResumeAnalysis, on_delete=models.SET_NULL, null=True, blank=True, related_name="roadmaps")
    role = models.CharField(max_length=80)
    content = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class RoadmapTask(models.Model):
    roadmap = models.ForeignKey(Roadmap, on_delete=models.CASCADE, related_name="tasks")
    week = models.PositiveSmallIntegerField()
    position = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=240)
    completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["week", "position"]
        constraints = [
            models.UniqueConstraint(fields=["roadmap", "week", "position"], name="unique_roadmap_task_position")
        ]


class InterviewSession(models.Model):
    STATUS_CHOICES = [("active", "Active"), ("completed", "Completed")]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="interview_sessions")
    role = models.CharField(max_length=80)
    attempt_number = models.PositiveIntegerField(default=1)
    questions = models.JSONField(default=list)
    question_index = models.PositiveSmallIntegerField(default=0)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="active")
    summary = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class InterviewAnswer(models.Model):
    session = models.ForeignKey(InterviewSession, on_delete=models.CASCADE, related_name="answers")
    question_index = models.PositiveSmallIntegerField()
    question = models.TextField()
    answer = models.TextField()
    feedback = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["question_index"]
        constraints = [
            models.UniqueConstraint(fields=["session", "question_index"], name="unique_interview_answer_question")
        ]
