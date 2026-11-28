import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('career', '0002_interviewsession_attempt_number'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RecommendationSet',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(max_length=80)),
                ('source', models.CharField(max_length=160)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('resume_analysis', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='recommendation_sets', to='career.resumeanalysis')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='recommendation_sets', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
        migrations.CreateModel(
            name='RecommendationItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('position', models.PositiveSmallIntegerField()),
                ('skill', models.CharField(max_length=80)),
                ('priority', models.CharField(default='required', max_length=20)),
                ('resource_type', models.CharField(max_length=20)),
                ('title', models.CharField(max_length=200)),
                ('provider', models.CharField(blank=True, max_length=120)),
                ('description', models.TextField()),
                ('reason', models.TextField(blank=True)),
                ('url', models.URLField(max_length=500)),
                ('duration', models.CharField(blank=True, max_length=40)),
                ('difficulty', models.CharField(default='Beginner', max_length=20)),
                ('tags', models.JSONField(default=list)),
                ('status', models.CharField(choices=[('pending', 'Recommended'), ('in_progress', 'In Progress'), ('completed', 'Completed')], default='pending', max_length=20)),
                ('completed_at', models.DateTimeField(blank=True, null=True)),
                ('recommendation_set', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='items', to='career.recommendationset')),
            ],
            options={
                'ordering': ['position'],
                'constraints': [models.UniqueConstraint(fields=('recommendation_set', 'position'), name='unique_recommendation_item_position')],
            },
        ),
    ]
