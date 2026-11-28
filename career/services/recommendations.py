import json
import re

from .matching import ROLE_PROFILES
from .ollama import MODEL, generate_json

RESOURCE_TYPES = ("course", "tutorial", "documentation")
DIFFICULTIES = ("Beginner", "Intermediate", "Advanced")

# Curated free courses, tutorials, and official documentation per skill.
# Every URL is a verified canonical learning destination so AI personalization
# never invents broken links.
SKILL_RESOURCE_CATALOG = {
    "python": [
        {
            "type": "course",
            "title": "CS50's Introduction to Programming with Python",
            "provider": "Harvard CS50",
            "url": "https://cs50.harvard.edu/python/",
            "duration": "6h+",
            "difficulty": "Beginner",
            "tags": ["python", "functions", "oop", "testing"],
            "description": "Structured video lectures and hands-on problem sets covering core Python syntax, libraries, and unit tests.",
        },
        {
            "type": "tutorial",
            "title": "The Official Python Tutorial",
            "provider": "Python.org",
            "url": "https://docs.python.org/3/tutorial/",
            "duration": "2h",
            "difficulty": "Beginner",
            "tags": ["python", "data-structures", "modules"],
            "description": "Guided walkthrough of Python control flow, built-in data structures, modules, and standard library tools.",
        },
        {
            "type": "documentation",
            "title": "Python 3 Standard Library Reference",
            "provider": "Python Docs",
            "url": "https://docs.python.org/3/library/",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["python", "stdlib", "reference"],
            "description": "Authoritative documentation for Python built-in types, pathlib, json, typing, and concurrency modules.",
        },
    ],
    "django": [
        {
            "type": "course",
            "title": "Django for Everybody (DJ4E)",
            "provider": "DJ4E / Free",
            "url": "https://www.dj4e.com/",
            "duration": "6h+",
            "difficulty": "Beginner",
            "tags": ["django", "orm", "templates", "auth"],
            "description": "Full free course teaching Django models, views, templates, forms, authentication, and deployment.",
        },
        {
            "type": "tutorial",
            "title": "Writing Your First Django App",
            "provider": "Django Project",
            "url": "https://docs.djangoproject.com/en/stable/intro/tutorial01/",
            "duration": "1h 30m",
            "difficulty": "Beginner",
            "tags": ["django", "mvc", "migrations"],
            "description": "Official step-by-step tutorial building a poll application with models, admin, views, and automated tests.",
        },
        {
            "type": "documentation",
            "title": "Django Official Documentation",
            "provider": "Django Project",
            "url": "https://docs.djangoproject.com/en/stable/",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["django", "queryset", "security"],
            "description": "Complete reference for Django ORM queries, class-based views, CSRF protection, and testing tools.",
        },
    ],
    "flask": [
        {
            "type": "course",
            "title": "Flask Mega-Tutorial Series",
            "provider": "Miguel Grinberg",
            "url": "https://blog.miguelgrinberg.com/post/the-flask-mega-tutorial-part-i-hello-world",
            "duration": "5h",
            "difficulty": "Intermediate",
            "tags": ["flask", "python", "blueprints"],
            "description": "Practical multi-part curriculum building a complete web application with Flask, forms, databases, and APIs.",
        },
        {
            "type": "tutorial",
            "title": "Official Flask Quickstart & Tutorial",
            "provider": "Pallets",
            "url": "https://flask.palletsprojects.com/en/stable/tutorial/",
            "duration": "1h 15m",
            "difficulty": "Beginner",
            "tags": ["flask", "routing", "sqlite"],
            "description": "Hands-on official guide to creating a Flask project with blueprints, templates, and unit tests.",
        },
        {
            "type": "documentation",
            "title": "Flask Framework Documentation",
            "provider": "Pallets",
            "url": "https://flask.palletsprojects.com/en/stable/",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["flask", "api", "extensions"],
            "description": "Core documentation covering application context, request handling, error handlers, and testing clients.",
        },
    ],
    "fastapi": [
        {
            "type": "course",
            "title": "freeCodeCamp FastAPI Full Course",
            "provider": "freeCodeCamp",
            "url": "https://www.freecodecamp.org/news/fastapi-quickstart/",
            "duration": "2h 30m",
            "difficulty": "Intermediate",
            "tags": ["fastapi", "pydantic", "async"],
            "description": "Guided introduction to building typed, high-performance Python REST APIs with FastAPI and Pydantic.",
        },
        {
            "type": "tutorial",
            "title": "FastAPI User Guide & Tutorial",
            "provider": "FastAPI",
            "url": "https://fastapi.tiangolo.com/tutorial/",
            "duration": "1h 45m",
            "difficulty": "Beginner",
            "tags": ["fastapi", "openapi", "validation"],
            "description": "Interactive official tutorial covering path parameters, request bodies, dependency injection, and OAuth2.",
        },
        {
            "type": "documentation",
            "title": "FastAPI Reference & Advanced User Guide",
            "provider": "FastAPI",
            "url": "https://fastapi.tiangolo.com/reference/",
            "duration": "40m",
            "difficulty": "Advanced",
            "tags": ["fastapi", "security", "testing"],
            "description": "Detailed API reference for FastAPI routers, middleware, background tasks, and lifespan events.",
        },
    ],
    "rest api": [
        {
            "type": "course",
            "title": "APIs and Microservices Curriculum",
            "provider": "freeCodeCamp",
            "url": "https://www.freecodecamp.org/learn/back-end-development-and-apis/",
            "duration": "5h",
            "difficulty": "Intermediate",
            "tags": ["rest-api", "http", "json"],
            "description": "Project-based course covering HTTP methods, status codes, JSON payloads, and backend API endpoints.",
        },
        {
            "type": "tutorial",
            "title": "Django REST Framework Quickstart",
            "provider": "DRF",
            "url": "https://www.django-rest-framework.org/tutorial/quickstart/",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["rest-api", "serializers", "auth"],
            "description": "Concise tutorial showing how to design clean RESTful endpoints, serializers, and permissions.",
        },
        {
            "type": "documentation",
            "title": "HTTP Methods & Status Codes Reference",
            "provider": "MDN Web Docs",
            "url": "https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Methods",
            "duration": "30m",
            "difficulty": "Beginner",
            "tags": ["http", "rest-api", "standards"],
            "description": "Essential reference for REST semantics, idempotency, headers, and standard HTTP status responses.",
        },
    ],
    "sql": [
        {
            "type": "course",
            "title": "Intro to SQL & Advanced SQL",
            "provider": "Kaggle Learn",
            "url": "https://www.kaggle.com/learn/intro-to-sql",
            "duration": "3h",
            "difficulty": "Beginner",
            "tags": ["sql", "joins", "aggregations"],
            "description": "Interactive notebooks teaching SELECT queries, GROUP BY, JOINs, and analytic window functions.",
        },
        {
            "type": "tutorial",
            "title": "SQLBolt Interactive SQL Lessons",
            "provider": "SQLBolt",
            "url": "https://sqlbolt.com/",
            "duration": "1h 30m",
            "difficulty": "Beginner",
            "tags": ["sql", "filtering", "queries"],
            "description": "Browser-based interactive exercises practicing filtering, joins, subqueries, and table updates.",
        },
        {
            "type": "documentation",
            "title": "PostgreSQL SQL Language Reference",
            "provider": "PostgreSQL Docs",
            "url": "https://www.postgresql.org/docs/current/sql.html",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["sql", "cte", "indexes"],
            "description": "Comprehensive SQL syntax, window functions, CTEs, and query optimization reference.",
        },
    ],
    "postgresql": [
        {
            "type": "course",
            "title": "PostgreSQL Exercises & Practice",
            "provider": "PGExercises",
            "url": "https://pgexercises.com/",
            "duration": "3h",
            "difficulty": "Intermediate",
            "tags": ["postgresql", "joins", "aggregates"],
            "description": "Hands-on problem set focused on real-world PostgreSQL queries, date handling, and recursive CTEs.",
        },
        {
            "type": "tutorial",
            "title": "PostgreSQL Tutorial: Getting Started",
            "provider": "PostgreSQL Docs",
            "url": "https://www.postgresql.org/docs/current/tutorial.html",
            "duration": "1h",
            "difficulty": "Beginner",
            "tags": ["postgresql", "schemas", "transactions"],
            "description": "Official introductory guide covering databases, tables, foreign keys, views, and transactions.",
        },
        {
            "type": "documentation",
            "title": "PostgreSQL Official Documentation",
            "provider": "PostgreSQL Global Development Group",
            "url": "https://www.postgresql.org/docs/current/",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["postgresql", "indexing", "jsonb"],
            "description": "Authoritative manuals on PostgreSQL indexing, EXPLAIN plans, JSONB, and concurrency control.",
        },
    ],
    "git": [
        {
            "type": "course",
            "title": "Introduction to Git and GitHub",
            "provider": "GitHub Skills",
            "url": "https://skills.github.com/",
            "duration": "2h",
            "difficulty": "Beginner",
            "tags": ["git", "pull-requests", "branching"],
            "description": "Interactive repository-based courses covering commits, branches, pull requests, and merge conflicts.",
        },
        {
            "type": "tutorial",
            "title": "Learn Git Branching",
            "provider": "LearnGitBranching",
            "url": "https://learngitbranching.js.org/",
            "duration": "1h",
            "difficulty": "Beginner",
            "tags": ["git", "rebase", "merge"],
            "description": "Visual sandbox tutorial for mastering branching, merging, rebasing, and resetting commits.",
        },
        {
            "type": "documentation",
            "title": "Pro Git Book (Official Reference)",
            "provider": "Git SCM",
            "url": "https://git-scm.com/book/en/v2",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["git", "workflows", "internals"],
            "description": "Complete official reference covering Git internals, staging, branching workflows, and debugging.",
        },
    ],
    "oop": [
        {
            "type": "course",
            "title": "Object-Oriented Programming in Python",
            "provider": "Real Python",
            "url": "https://realpython.com/python3-object-oriented-programming/",
            "duration": "1h 30m",
            "difficulty": "Beginner",
            "tags": ["oop", "classes", "inheritance"],
            "description": "Deep dive into classes, instances, inheritance, composition, and dunder methods with examples.",
        },
        {
            "type": "tutorial",
            "title": "Refactoring Guru: Design Patterns & OOP",
            "provider": "Refactoring.Guru",
            "url": "https://refactoring.guru/design-patterns",
            "duration": "1h 15m",
            "difficulty": "Intermediate",
            "tags": ["oop", "solid", "patterns"],
            "description": "Clear visual explanations of encapsulation, polymorphism, SOLID principles, and common patterns.",
        },
        {
            "type": "documentation",
            "title": "Python Classes & Data Model Docs",
            "provider": "Python Docs",
            "url": "https://docs.python.org/3/tutorial/classes.html",
            "duration": "35m",
            "difficulty": "Beginner",
            "tags": ["oop", "dataclasses", "methods"],
            "description": "Official documentation on scopes, class objects, inheritance, and special methods in Python.",
        },
    ],
    "data structures": [
        {
            "type": "course",
            "title": "Data Structures Easy to Advanced",
            "provider": "freeCodeCamp",
            "url": "https://www.freecodecamp.org/news/learn-data-structures-from-a-google-engineer/",
            "duration": "5h",
            "difficulty": "Intermediate",
            "tags": ["arrays", "trees", "hash-tables"],
            "description": "Comprehensive course covering arrays, linked lists, stacks, queues, trees, heaps, and hash maps.",
        },
        {
            "type": "tutorial",
            "title": "VisuAlgo Data Structures Visualizer",
            "provider": "VisuAlgo",
            "url": "https://visualgo.net/en",
            "duration": "1h",
            "difficulty": "Beginner",
            "tags": ["trees", "graphs", "visualization"],
            "description": "Interactive animations showing step-by-step operations on linked lists, BSTs, heaps, and graphs.",
        },
        {
            "type": "documentation",
            "title": "Python Built-in Data Structures & Collections",
            "provider": "Python Docs",
            "url": "https://docs.python.org/3/tutorial/datastructures.html",
            "duration": "30m",
            "difficulty": "Beginner",
            "tags": ["lists", "dicts", "sets"],
            "description": "Official guide to list comprehensions, sets, dictionaries, and complexity trade-offs.",
        },
    ],
    "algorithms": [
        {
            "type": "course",
            "title": "Algorithms and Data Structures (JavaScript / Core)",
            "provider": "freeCodeCamp",
            "url": "https://www.freecodecamp.org/learn/javascript-algorithms-and-data-structures-v8/",
            "duration": "6h+",
            "difficulty": "Intermediate",
            "tags": ["algorithms", "recursion", "sorting"],
            "description": "Structured coding challenges practicing recursion, sorting, searching, and complexity analysis.",
        },
        {
            "type": "tutorial",
            "title": "NeetCode Roadmap & Algorithm Patterns",
            "provider": "NeetCode",
            "url": "https://neetcode.io/roadmap",
            "duration": "2h",
            "difficulty": "Intermediate",
            "tags": ["two-pointers", "dp", "graphs"],
            "description": "Pattern-organized guide to mastering sliding window, binary search, trees, and dynamic programming.",
        },
        {
            "type": "documentation",
            "title": "Big-O Cheat Sheet & Time Complexity Guide",
            "provider": "BigO Cheat Sheet",
            "url": "https://www.bigocheatsheet.com/",
            "duration": "25m",
            "difficulty": "Beginner",
            "tags": ["big-o", "complexity", "reference"],
            "description": "Quick-reference chart comparing time and space complexity for standard sorting and graph algorithms.",
        },
    ],
    "docker": [
        {
            "type": "course",
            "title": "Docker Curriculum for Beginners",
            "provider": "Docker Curriculum",
            "url": "https://docker-curriculum.com/",
            "duration": "2h 30m",
            "difficulty": "Beginner",
            "tags": ["docker", "containers", "compose"],
            "description": "Practical walkthrough from running your first container to building multi-container web apps.",
        },
        {
            "type": "tutorial",
            "title": "Docker Official Getting Started Workshop",
            "provider": "Docker Docs",
            "url": "https://docs.docker.com/get-started/workshop/",
            "duration": "1h 15m",
            "difficulty": "Beginner",
            "tags": ["dockerfile", "volumes", "networking"],
            "description": "Hands-on official tutorial containerizing a sample app with Dockerfiles, volumes, and Compose.",
        },
        {
            "type": "documentation",
            "title": "Dockerfile & Compose Reference",
            "provider": "Docker Docs",
            "url": "https://docs.docker.com/reference/dockerfile/",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["docker", "multi-stage", "reference"],
            "description": "Official syntax reference for writing minimal, secure Dockerfiles and service definitions.",
        },
    ],
    "pytest": [
        {
            "type": "course",
            "title": "Effective Python Testing With pytest",
            "provider": "Real Python",
            "url": "https://realpython.com/pytest-python-testing/",
            "duration": "1h 30m",
            "difficulty": "Intermediate",
            "tags": ["pytest", "fixtures", "mocking"],
            "description": "Complete guide to writing clean unit tests, reusable fixtures, parametrization, and test marks.",
        },
        {
            "type": "tutorial",
            "title": "pytest Getting Started Guide",
            "provider": "pytest Docs",
            "url": "https://docs.pytest.org/en/stable/getting-started.html",
            "duration": "40m",
            "difficulty": "Beginner",
            "tags": ["pytest", "assertions", "testing"],
            "description": "Official 30-minute tutorial covering test discovery, assertions, temporary paths, and raising checks.",
        },
        {
            "type": "documentation",
            "title": "pytest Fixtures & API Documentation",
            "provider": "pytest Docs",
            "url": "https://docs.pytest.org/en/stable/contents.html",
            "duration": "40m",
            "difficulty": "Intermediate",
            "tags": ["pytest", "monkeypatch", "plugins"],
            "description": "Official reference for fixture scopes, monkeypatching, parametrize, and configuration options.",
        },
    ],
    "excel": [
        {
            "type": "course",
            "title": "Excel Data Analysis Fundamentals",
            "provider": "Microsoft Support",
            "url": "https://support.microsoft.com/en-us/excel",
            "duration": "2h",
            "difficulty": "Beginner",
            "tags": ["excel", "formulas", "pivots"],
            "description": "Structured modules covering lookup formulas, PivotTables, Power Query, and clean chart formatting.",
        },
        {
            "type": "tutorial",
            "title": "XLOOKUP, PivotTables & Data Cleaning Guide",
            "provider": "ExcelJet",
            "url": "https://exceljet.net/formulas",
            "duration": "1h",
            "difficulty": "Beginner",
            "tags": ["xlookup", "pivot-tables", "cleaning"],
            "description": "Concise examples of essential analytical formulas including XLOOKUP, INDEX/MATCH, and SUMIFS.",
        },
        {
            "type": "documentation",
            "title": "Microsoft Excel Functions Reference",
            "provider": "Microsoft Docs",
            "url": "https://support.microsoft.com/en-us/office/excel-functions-alphabetical-b3944572-255d-4efb-bb96-c6d90033e188",
            "duration": "30m",
            "difficulty": "Intermediate",
            "tags": ["excel", "functions", "reference"],
            "description": "Official alphabetical reference of Excel statistical, logical, lookup, and text functions.",
        },
    ],
    "power bi": [
        {
            "type": "course",
            "title": "Get Started Building with Power BI",
            "provider": "Microsoft Learn",
            "url": "https://learn.microsoft.com/en-us/training/powerplatform/power-bi",
            "duration": "4h",
            "difficulty": "Beginner",
            "tags": ["power-bi", "dax", "dashboards"],
            "description": "Official Microsoft Learn path covering data modeling, Power Query transforms, DAX, and reports.",
        },
        {
            "type": "tutorial",
            "title": "Create a Power BI Report Tutorial",
            "provider": "Microsoft Learn",
            "url": "https://learn.microsoft.com/en-us/power-bi/fundamentals/desktop-getting-started",
            "duration": "1h",
            "difficulty": "Beginner",
            "tags": ["power-bi", "power-query", "visuals"],
            "description": "Step-by-step guide importing datasets, shaping columns, and building interactive report visuals.",
        },
        {
            "type": "documentation",
            "title": "DAX & Power BI Official Documentation",
            "provider": "Microsoft Learn",
            "url": "https://learn.microsoft.com/en-us/power-bi/",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["dax", "modeling", "reference"],
            "description": "Technical documentation for DAX measures, row-level security, and semantic model best practices.",
        },
    ],
    "tableau": [
        {
            "type": "course",
            "title": "Tableau Free Training Videos",
            "provider": "Tableau",
            "url": "https://www.tableau.com/learn/training",
            "duration": "3h",
            "difficulty": "Beginner",
            "tags": ["tableau", "charts", "storytelling"],
            "description": "Official video lessons on connecting data sources, calculated fields, and interactive dashboards.",
        },
        {
            "type": "tutorial",
            "title": "Get Started with Tableau Desktop / Public",
            "provider": "Tableau Help",
            "url": "https://help.tableau.com/current/guides/get-started-tutorial/en-us/get-started-tutorial-home.htm",
            "duration": "1h 15m",
            "difficulty": "Beginner",
            "tags": ["tableau", "filters", "dashboards"],
            "description": "Hands-on tutorial building views, combining sheets into a dashboard, and publishing insights.",
        },
        {
            "type": "documentation",
            "title": "Tableau Calculations & Functions Reference",
            "provider": "Tableau Help",
            "url": "https://help.tableau.com/current/pro/desktop/en-us/functions.htm",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["tableau", "lod", "calculations"],
            "description": "Official syntax reference for Tableau calculated fields, table calculations, and LOD expressions.",
        },
    ],
    "pandas": [
        {
            "type": "course",
            "title": "Pandas Micro-Course",
            "provider": "Kaggle Learn",
            "url": "https://www.kaggle.com/learn/pandas",
            "duration": "4h",
            "difficulty": "Beginner",
            "tags": ["pandas", "dataframes", "groupby"],
            "description": "Interactive notebooks teaching DataFrame indexing, grouping, missing values, and merging datasets.",
        },
        {
            "type": "tutorial",
            "title": "10 Minutes to pandas",
            "provider": "pandas Docs",
            "url": "https://pandas.pydata.org/docs/user_guide/10min.html",
            "duration": "45m",
            "difficulty": "Beginner",
            "tags": ["pandas", "cleaning", "timeseries"],
            "description": "Official fast-track introduction to Series, DataFrames, selection, reshaping, and plotting.",
        },
        {
            "type": "documentation",
            "title": "pandas User Guide & API Reference",
            "provider": "pandas Docs",
            "url": "https://pandas.pydata.org/docs/user_guide/index.html",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["pandas", "merge", "performance"],
            "description": "Authoritative user guide for vectorized operations, MultiIndex, merging, and I/O connectors.",
        },
    ],
    "numpy": [
        {
            "type": "course",
            "title": "Data Analysis with Python (NumPy & Pandas)",
            "provider": "freeCodeCamp",
            "url": "https://www.freecodecamp.org/learn/data-analysis-with-python/",
            "duration": "5h",
            "difficulty": "Beginner",
            "tags": ["numpy", "arrays", "vectorization"],
            "description": "Course covering NumPy arrays, broadcasting, linear algebra, and numerical data processing.",
        },
        {
            "type": "tutorial",
            "title": "NumPy: The Absolute Basics for Beginners",
            "provider": "NumPy Docs",
            "url": "https://numpy.org/doc/stable/user/absolute_beginners.html",
            "duration": "50m",
            "difficulty": "Beginner",
            "tags": ["numpy", "ndarray", "slicing"],
            "description": "Official hands-on guide to creating arrays, reshaping, broadcasting, and basic math operations.",
        },
        {
            "type": "documentation",
            "title": "NumPy User Guide & Array Reference",
            "provider": "NumPy Docs",
            "url": "https://numpy.org/doc/stable/user/index.html",
            "duration": "40m",
            "difficulty": "Intermediate",
            "tags": ["numpy", "broadcasting", "linalg"],
            "description": "Reference documentation for NumPy broadcasting rules, random generation, and structured arrays.",
        },
    ],
    "matplotlib": [
        {
            "type": "course",
            "title": "Data Visualization Micro-Course",
            "provider": "Kaggle Learn",
            "url": "https://www.kaggle.com/learn/data-visualization",
            "duration": "3h",
            "difficulty": "Beginner",
            "tags": ["matplotlib", "seaborn", "charts"],
            "description": "Practical exercises creating line, bar, scatter, and distribution charts to communicate insights.",
        },
        {
            "type": "tutorial",
            "title": "Matplotlib Quick Start & Pyplot Tutorial",
            "provider": "Matplotlib Docs",
            "url": "https://matplotlib.org/stable/tutorials/pyplot.html",
            "duration": "45m",
            "difficulty": "Beginner",
            "tags": ["matplotlib", "subplots", "styling"],
            "description": "Official walkthrough of Figure/Axes anatomy, subplots, annotations, and clean chart styling.",
        },
        {
            "type": "documentation",
            "title": "Matplotlib Plot Types & Gallery",
            "provider": "Matplotlib Docs",
            "url": "https://matplotlib.org/stable/gallery/index.html",
            "duration": "30m",
            "difficulty": "Intermediate",
            "tags": ["matplotlib", "visualization", "examples"],
            "description": "Searchable gallery of reproducible chart patterns and API usage for analytical figures.",
        },
    ],
    "statistics": [
        {
            "type": "course",
            "title": "Statistics and Probability",
            "provider": "Khan Academy",
            "url": "https://www.khanacademy.org/math/statistics-probability",
            "duration": "6h+",
            "difficulty": "Beginner",
            "tags": ["statistics", "probability", "hypothesis-testing"],
            "description": "Free structured lessons on distributions, confidence intervals, p-values, and regression.",
        },
        {
            "type": "tutorial",
            "title": "Seeing Theory: Visual Introduction to Probability",
            "provider": "Brown University",
            "url": "https://seeing-theory.brown.edu/",
            "duration": "1h 30m",
            "difficulty": "Beginner",
            "tags": ["probability", "bayes", "distributions"],
            "description": "Interactive visual explanations of probability distributions, central limit theorem, and inference.",
        },
        {
            "type": "documentation",
            "title": "SciPy Statistical Functions Reference",
            "provider": "SciPy Docs",
            "url": "https://docs.scipy.org/doc/scipy/reference/stats.html",
            "duration": "40m",
            "difficulty": "Intermediate",
            "tags": ["scipy", "tests", "distributions"],
            "description": "Python reference for t-tests, chi-square tests, correlation coefficients, and probability distributions.",
        },
    ],
    "data analysis": [
        {
            "type": "course",
            "title": "Data Cleaning & Exploratory Data Analysis",
            "provider": "Kaggle Learn",
            "url": "https://www.kaggle.com/learn/data-cleaning",
            "duration": "3h",
            "difficulty": "Beginner",
            "tags": ["eda", "data-cleaning", "outliers"],
            "description": "Practical course covering missing values, scaling, parsing dates, and inconsistent categories.",
        },
        {
            "type": "tutorial",
            "title": "Exploratory Data Analysis Workflow in Python",
            "provider": "scikit-learn / Kaggle",
            "url": "https://www.kaggle.com/code/pmarcelino/comprehensive-data-exploration-with-python",
            "duration": "1h 15m",
            "difficulty": "Intermediate",
            "tags": ["eda", "correlation", "insights"],
            "description": "Guided notebook demonstrating structured exploratory analysis from raw columns to business insights.",
        },
        {
            "type": "documentation",
            "title": "pandas Data Cleaning & Missing Data Guide",
            "provider": "pandas Docs",
            "url": "https://pandas.pydata.org/docs/user_guide/missing_data.html",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["data-analysis", "imputation", "pandas"],
            "description": "Official documentation on handling NA values, deduplication, and type normalization.",
        },
    ],
    "machine learning": [
        {
            "type": "course",
            "title": "Intro to Machine Learning & Intermediate ML",
            "provider": "Kaggle Learn",
            "url": "https://www.kaggle.com/learn/intro-to-machine-learning",
            "duration": "4h",
            "difficulty": "Beginner",
            "tags": ["ml", "validation", "pipelines"],
            "description": "Hands-on course covering decision trees, cross-validation, data leakage prevention, and XGBoost.",
        },
        {
            "type": "tutorial",
            "title": "Machine Learning Crash Course",
            "provider": "Google for Developers",
            "url": "https://developers.google.com/machine-learning/crash-course",
            "duration": "4h",
            "difficulty": "Intermediate",
            "tags": ["ml", "loss", "generalization"],
            "description": "Interactive Google guide to gradient descent, feature engineering, classification metrics, and fairness.",
        },
        {
            "type": "documentation",
            "title": "scikit-learn User Guide: Supervised Learning",
            "provider": "scikit-learn Docs",
            "url": "https://scikit-learn.org/stable/supervised_learning.html",
            "duration": "45m",
            "difficulty": "Intermediate",
            "tags": ["ml", "models", "metrics"],
            "description": "Reference covering linear models, ensembles, SVMs, and model evaluation metrics.",
        },
    ],
    "deep learning": [
        {
            "type": "course",
            "title": "Practical Deep Learning for Coders",
            "provider": "fast.ai",
            "url": "https://course.fast.ai/",
            "duration": "6h+",
            "difficulty": "Intermediate",
            "tags": ["deep-learning", "neural-nets", "vision"],
            "description": "Top-down free course teaching neural networks, transfer learning, and model deployment.",
        },
        {
            "type": "tutorial",
            "title": "Intro to Deep Learning",
            "provider": "Kaggle Learn",
            "url": "https://www.kaggle.com/learn/intro-to-deep-learning",
            "duration": "3h",
            "difficulty": "Beginner",
            "tags": ["neural-networks", "sgd", "dropout"],
            "description": "Notebook-based tutorial explaining layers, activation functions, batch normalization, and overfitting.",
        },
        {
            "type": "documentation",
            "title": "PyTorch Neural Networks Reference (torch.nn)",
            "provider": "PyTorch Docs",
            "url": "https://pytorch.org/docs/stable/nn.html",
            "duration": "45m",
            "difficulty": "Advanced",
            "tags": ["deep-learning", "layers", "loss"],
            "description": "Official documentation for neural network layers, optimizers, and loss functions.",
        },
    ],
    "scikit-learn": [
        {
            "type": "course",
            "title": "Machine Learning in Python with scikit-learn (MOOC)",
            "provider": "Inria / FUN",
            "url": "https://inria.github.io/scikit-learn-mooc/",
            "duration": "6h+",
            "difficulty": "Intermediate",
            "tags": ["scikit-learn", "pipelines", "cv"],
            "description": "Open textbook and notebooks created by scikit-learn core maintainers on pipelines and tuning.",
        },
        {
            "type": "tutorial",
            "title": "An Introduction to Machine Learning with scikit-learn",
            "provider": "scikit-learn Docs",
            "url": "https://scikit-learn.org/stable/tutorial/basic/tutorial.html",
            "duration": "50m",
            "difficulty": "Beginner",
            "tags": ["scikit-learn", "estimators", "fit-predict"],
            "description": "Official tutorial introducing estimators, train/test splits, model persistence, and conventions.",
        },
        {
            "type": "documentation",
            "title": "scikit-learn Pipelines & ColumnTransformer Docs",
            "provider": "scikit-learn Docs",
            "url": "https://scikit-learn.org/stable/modules/compose.html",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["pipelines", "preprocessing", "ml"],
            "description": "Documentation for chaining preprocessing steps and estimators cleanly without data leakage.",
        },
    ],
    "pytorch": [
        {
            "type": "course",
            "title": "Learn PyTorch for Deep Learning",
            "provider": "Zero to Mastery / Open Book",
            "url": "https://www.learnpytorch.io/",
            "duration": "6h+",
            "difficulty": "Intermediate",
            "tags": ["pytorch", "tensors", "training-loop"],
            "description": "Free open-source book and code notebooks walking through tensors, autograd, CNNs, and evaluation.",
        },
        {
            "type": "tutorial",
            "title": "Learn the Basics — Official PyTorch Tutorial",
            "provider": "PyTorch Docs",
            "url": "https://pytorch.org/tutorials/beginner/basics/intro.html",
            "duration": "1h 30m",
            "difficulty": "Beginner",
            "tags": ["pytorch", "datasets", "autograd"],
            "description": "Official 7-part tutorial covering Tensors, DataLoaders, nn.Module, autograd, and saving models.",
        },
        {
            "type": "documentation",
            "title": "PyTorch Core Documentation",
            "provider": "PyTorch Docs",
            "url": "https://pytorch.org/docs/stable/index.html",
            "duration": "40m",
            "difficulty": "Intermediate",
            "tags": ["pytorch", "cuda", "reference"],
            "description": "Full API reference for tensors, automatic differentiation, optimizers, and TorchScript.",
        },
    ],
    "tensorflow": [
        {
            "type": "course",
            "title": "TensorFlow 2 Quickstart & Keras Guides",
            "provider": "TensorFlow",
            "url": "https://www.tensorflow.org/tutorials",
            "duration": "3h",
            "difficulty": "Beginner",
            "tags": ["tensorflow", "keras", "training"],
            "description": "Structured official guides for image classification, tabular data, and custom training loops.",
        },
        {
            "type": "tutorial",
            "title": "TensorFlow 2 Quickstart for Beginners",
            "provider": "TensorFlow Docs",
            "url": "https://www.tensorflow.org/tutorials/quickstart/beginner",
            "duration": "45m",
            "difficulty": "Beginner",
            "tags": ["tensorflow", "sequential", "mnist"],
            "description": "Concise official notebook building, training, and evaluating a Keras neural network.",
        },
        {
            "type": "documentation",
            "title": "Keras & TensorFlow API Documentation",
            "provider": "TensorFlow Docs",
            "url": "https://www.tensorflow.org/api_docs/python/tf",
            "duration": "40m",
            "difficulty": "Intermediate",
            "tags": ["tensorflow", "tf-data", "savedmodel"],
            "description": "Official API reference for tf.keras layers, tf.data pipelines, and SavedModel export.",
        },
    ],
    "nlp": [
        {
            "type": "course",
            "title": "Hugging Face NLP Course",
            "provider": "Hugging Face",
            "url": "https://huggingface.co/learn/nlp-course/chapter1/1",
            "duration": "6h+",
            "difficulty": "Intermediate",
            "tags": ["nlp", "transformers", "tokenizers"],
            "description": "Free interactive course on transformers, tokenization, fine-tuning, and text classification.",
        },
        {
            "type": "tutorial",
            "title": "Kaggle Natural Language Processing Guide",
            "provider": "Kaggle Learn",
            "url": "https://www.kaggle.com/learn/natural-language-processing",
            "duration": "2h",
            "difficulty": "Beginner",
            "tags": ["nlp", "embeddings", "text"],
            "description": "Hands-on introduction to text normalization, word vectors, and document classification.",
        },
        {
            "type": "documentation",
            "title": "spaCy 101 & NLP Architecture Docs",
            "provider": "spaCy Docs",
            "url": "https://spacy.io/usage/spacy-101",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["nlp", "ner", "pipelines"],
            "description": "Reference for tokenization, named entity recognition, and production NLP pipelines.",
        },
    ],
    "html": [
        {
            "type": "course",
            "title": "Responsive Web Design Certification",
            "provider": "freeCodeCamp",
            "url": "https://www.freecodecamp.org/learn/2022/responsive-web-design/",
            "duration": "5h",
            "difficulty": "Beginner",
            "tags": ["html", "semantics", "forms"],
            "description": "Interactive project-based curriculum teaching semantic HTML5, forms, tables, and accessibility.",
        },
        {
            "type": "tutorial",
            "title": "Learn HTML — Structured Guide",
            "provider": "web.dev",
            "url": "https://web.dev/learn/html",
            "duration": "1h 30m",
            "difficulty": "Beginner",
            "tags": ["html5", "accessibility", "landmarks"],
            "description": "Modern guide to semantic elements, ARIA basics, document structure, and media tags.",
        },
        {
            "type": "documentation",
            "title": "HTML Elements Reference",
            "provider": "MDN Web Docs",
            "url": "https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements",
            "duration": "30m",
            "difficulty": "Beginner",
            "tags": ["html", "attributes", "reference"],
            "description": "Authoritative reference for every HTML element, input type, and accessibility attribute.",
        },
    ],
    "css": [
        {
            "type": "course",
            "title": "Learn CSS — Modern Layout & Styling",
            "provider": "web.dev",
            "url": "https://web.dev/learn/css",
            "duration": "4h",
            "difficulty": "Beginner",
            "tags": ["css", "flexbox", "grid"],
            "description": "Structured course covering box model, specificity, Flexbox, CSS Grid, and responsive design.",
        },
        {
            "type": "tutorial",
            "title": "A Complete Guide to Flexbox & Grid",
            "provider": "CSS-Tricks",
            "url": "https://css-tricks.com/snippets/css/a-guide-to-flexbox/",
            "duration": "45m",
            "difficulty": "Beginner",
            "tags": ["flexbox", "layout", "responsive"],
            "description": "Visual cheat sheet and examples for aligning responsive layouts with CSS Flexbox.",
        },
        {
            "type": "documentation",
            "title": "CSS Reference & Layout Guides",
            "provider": "MDN Web Docs",
            "url": "https://developer.mozilla.org/en-US/docs/Web/CSS",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["css", "grid", "custom-properties"],
            "description": "Comprehensive documentation for CSS Grid, custom properties, selectors, and media queries.",
        },
    ],
    "javascript": [
        {
            "type": "course",
            "title": "The Modern JavaScript Tutorial",
            "provider": "javascript.info",
            "url": "https://javascript.info/",
            "duration": "6h+",
            "difficulty": "Beginner",
            "tags": ["javascript", "async", "dom"],
            "description": "Clear end-to-end guide from core language fundamentals and closures to Promises and DOM events.",
        },
        {
            "type": "tutorial",
            "title": "Asynchronous JavaScript & Fetch Guide",
            "provider": "MDN Web Docs",
            "url": "https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Async_JS",
            "duration": "1h 15m",
            "difficulty": "Intermediate",
            "tags": ["promises", "async-await", "fetch"],
            "description": "Practical tutorial explaining callbacks, Promises, async/await, and error handling with Fetch.",
        },
        {
            "type": "documentation",
            "title": "JavaScript Standard Reference",
            "provider": "MDN Web Docs",
            "url": "https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference",
            "duration": "40m",
            "difficulty": "Intermediate",
            "tags": ["es6", "arrays", "reference"],
            "description": "Official reference for Array methods, Map/Set, destructuring, modules, and Web APIs.",
        },
    ],
    "typescript": [
        {
            "type": "course",
            "title": "TypeScript for Beginners (Total TypeScript)",
            "provider": "Total TypeScript",
            "url": "https://www.totaltypescript.com/tutorials/beginners-typescript",
            "duration": "3h",
            "difficulty": "Beginner",
            "tags": ["typescript", "interfaces", "generics"],
            "description": "Interactive exercises fixing real type errors across objects, unions, functions, and generics.",
        },
        {
            "type": "tutorial",
            "title": "TypeScript for JavaScript Programmers",
            "provider": "TypeScript Docs",
            "url": "https://www.typescriptlang.org/docs/handbook/typescript-in-5-minutes.html",
            "duration": "45m",
            "difficulty": "Beginner",
            "tags": ["typescript", "types", "narrowing"],
            "description": "Official quickstart introducing structural typing, interfaces, unions, and compiler configuration.",
        },
        {
            "type": "documentation",
            "title": "The TypeScript Handbook",
            "provider": "TypeScript Docs",
            "url": "https://www.typescriptlang.org/docs/handbook/intro.html",
            "duration": "50m",
            "difficulty": "Intermediate",
            "tags": ["typescript", "utility-types", "generics"],
            "description": "Authoritative handbook covering type narrowing, generics, mapped types, and tsconfig options.",
        },
    ],
    "react": [
        {
            "type": "course",
            "title": "Full Stack Open: Introduction to React",
            "provider": "University of Helsinki",
            "url": "https://fullstackopen.com/en/part1",
            "duration": "5h",
            "difficulty": "Beginner",
            "tags": ["react", "hooks", "components"],
            "description": "University-grade free curriculum covering JSX, component state, effects, and API integration.",
        },
        {
            "type": "tutorial",
            "title": "Learn React — Official Interactive Guide",
            "provider": "React Docs",
            "url": "https://react.dev/learn",
            "duration": "2h",
            "difficulty": "Beginner",
            "tags": ["react", "state", "props"],
            "description": "Official React tutorial teaching thinking in React, state management, and escaping effects.",
        },
        {
            "type": "documentation",
            "title": "React Hooks & API Reference",
            "provider": "React Docs",
            "url": "https://react.dev/reference/react",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["useState", "useEffect", "reference"],
            "description": "Official documentation for built-in React hooks, components, and rendering rules.",
        },
    ],
    "bootstrap": [
        {
            "type": "course",
            "title": "Bootstrap 5 Responsive Design Guide",
            "provider": "freeCodeCamp",
            "url": "https://www.freecodecamp.org/news/bootstrap-5-crash-course/",
            "duration": "1h 30m",
            "difficulty": "Beginner",
            "tags": ["bootstrap", "grid", "components"],
            "description": "Practical overview of the Bootstrap 5 grid system, utility classes, cards, and responsive navbars.",
        },
        {
            "type": "tutorial",
            "title": "Bootstrap 5 Getting Started & Grid Tutorial",
            "provider": "Bootstrap Docs",
            "url": "https://getbootstrap.com/docs/5.3/layout/grid/",
            "duration": "40m",
            "difficulty": "Beginner",
            "tags": ["bootstrap", "breakpoints", "layout"],
            "description": "Official walkthrough of 12-column responsive breakpoints, gutters, and utility spacing.",
        },
        {
            "type": "documentation",
            "title": "Bootstrap 5.3 Components & Utilities Docs",
            "provider": "Bootstrap Docs",
            "url": "https://getbootstrap.com/docs/5.3/getting-started/introduction/",
            "duration": "30m",
            "difficulty": "Beginner",
            "tags": ["bootstrap", "forms", "utilities"],
            "description": "Official reference for Bootstrap forms, modals, alerts, and CSS variables.",
        },
    ],
    "node.js": [
        {
            "type": "course",
            "title": "The Odin Project: NodeJS Path",
            "provider": "The Odin Project",
            "url": "https://www.theodinproject.com/paths/full-stack-javascript/courses/nodejs",
            "duration": "6h+",
            "difficulty": "Intermediate",
            "tags": ["node.js", "express", "auth"],
            "description": "Project-driven curriculum covering Node runtime, Express APIs, middleware, and authentication.",
        },
        {
            "type": "tutorial",
            "title": "Introduction to Node.js",
            "provider": "Node.js Docs",
            "url": "https://nodejs.org/en/learn/getting-started/introduction-to-nodejs",
            "duration": "1h",
            "difficulty": "Beginner",
            "tags": ["node.js", "event-loop", "npm"],
            "description": "Official learning guide explaining the event loop, async I/O, modules, and npm scripts.",
        },
        {
            "type": "documentation",
            "title": "Node.js Official API Documentation",
            "provider": "Node.js Docs",
            "url": "https://nodejs.org/docs/latest/api/",
            "duration": "40m",
            "difficulty": "Intermediate",
            "tags": ["node.js", "fs", "http"],
            "description": "Reference manual for Node.js core modules including fs, path, http, and test runner.",
        },
    ],
    "firebase": [
        {
            "type": "course",
            "title": "Firebase Fundamentals Codelabs",
            "provider": "Google Codelabs",
            "url": "https://firebase.google.com/codelabs",
            "duration": "2h",
            "difficulty": "Beginner",
            "tags": ["firebase", "auth", "firestore"],
            "description": "Guided Google codelabs integrating Firebase Authentication, Firestore, and Hosting in web apps.",
        },
        {
            "type": "tutorial",
            "title": "Get Started with Cloud Firestore",
            "provider": "Firebase Docs",
            "url": "https://firebase.google.com/docs/firestore/quickstart",
            "duration": "45m",
            "difficulty": "Beginner",
            "tags": ["firestore", "nosql", "security-rules"],
            "description": "Official quickstart reading, writing, and securing real-time document collections.",
        },
        {
            "type": "documentation",
            "title": "Firebase Web SDK & Rules Documentation",
            "provider": "Firebase Docs",
            "url": "https://firebase.google.com/docs/web/setup",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": ["firebase", "sdk", "auth"],
            "description": "Official documentation for modular Firebase v9+ web SDK setup and security rules.",
        },
    ],
    "aws": [
        {
            "type": "course",
            "title": "AWS Cloud Practitioner Essentials",
            "provider": "AWS Skill Builder",
            "url": "https://explore.skillbuilder.aws/learn",
            "duration": "6h+",
            "difficulty": "Beginner",
            "tags": ["aws", "iam", "s3", "ec2"],
            "description": "Free AWS foundational training covering IAM, EC2, S3, RDS, networking, and cloud security.",
        },
        {
            "type": "tutorial",
            "title": "AWS Getting Started Hands-On Tutorials",
            "provider": "AWS Docs",
            "url": "https://aws.amazon.com/getting-started/hands-on/",
            "duration": "1h",
            "difficulty": "Beginner",
            "tags": ["aws", "deployment", "lambda"],
            "description": "Step-by-step cloud labs for hosting static sites, deploying containers, and serverless APIs.",
        },
        {
            "type": "documentation",
            "title": "AWS Official Service Documentation",
            "provider": "AWS Docs",
            "url": "https://docs.aws.amazon.com/",
            "duration": "40m",
            "difficulty": "Intermediate",
            "tags": ["aws", "iam", "architecture"],
            "description": "Official architecture guides and CLI/SDK references across core AWS compute and storage services.",
        },
    ],
}

ROLE_MASTERY_FALLBACK = {
    "Python Developer": ["docker", "pytest", "fastapi", "postgresql"],
    "Data Analyst": ["postgresql", "matplotlib", "statistics", "sql"],
    "Machine Learning Engineer": ["pytorch", "docker", "nlp", "scikit-learn"],
    "Frontend Developer": ["typescript", "react", "javascript", "css"],
    "Full Stack Developer": ["react", "docker", "postgresql", "aws"],
}


def _slug_tag(text):
    return re.sub(r"[^a-z0-9.+-]+", "-", text.lower()).strip("-")


def _catalog_entries_for_skill(skill):
    key = skill.lower().strip()
    if key in SKILL_RESOURCE_CATALOG:
        return [
            {
                "skill": key,
                "type": item["type"],
                "title": item["title"],
                "provider": item["provider"],
                "url": item["url"],
                "duration": item["duration"],
                "difficulty": item["difficulty"],
                "tags": list(item["tags"]),
                "description": item["description"],
            }
            for item in SKILL_RESOURCE_CATALOG[key]
        ]

    query = key.replace(" ", "+")
    slug = _slug_tag(key) or "skill"
    return [
        {
            "skill": key,
            "type": "course",
            "title": f"{skill.title()} Guided Learning Path",
            "provider": "freeCodeCamp Search",
            "url": f"https://www.freecodecamp.org/news/search/?query={query}",
            "duration": "2h",
            "difficulty": "Beginner",
            "tags": [slug, "fundamentals", "practice"],
            "description": f"Curated free lessons and structured exercises to build core competence in {skill}.",
        },
        {
            "type": "tutorial",
            "skill": key,
            "title": f"Hands-on {skill.title()} Practice Guide",
            "provider": "roadmap.sh",
            "url": "https://roadmap.sh/",
            "duration": "1h",
            "difficulty": "Intermediate",
            "tags": [slug, "tutorial", "projects"],
            "description": f"Topic-by-topic learning guide and practical checkpoints for applying {skill} in projects.",
        },
        {
            "skill": key,
            "type": "documentation",
            "title": f"{skill.title()} Developer Reference",
            "provider": "MDN / DevDocs",
            "url": f"https://devdocs.io/#q={query}",
            "duration": "35m",
            "difficulty": "Intermediate",
            "tags": [slug, "docs", "reference"],
            "description": f"Fast technical documentation lookup for {skill} concepts, APIs, and standard patterns.",
        },
    ]


def _default_reason(skill, priority, role, matched_skills):
    anchor = matched_skills[0] if matched_skills else None
    if priority == "required":
        if anchor:
            return f"Closes a required {skill} gap for {role} by building directly on your {anchor} background."
        return f"Closes a required {skill} gap in your {role} skill profile."
    if priority == "preferred":
        return f"Strengthens your {role} readiness with a preferred skill employers value alongside core skills."
    return f"Deepens your {role} expertise and helps turn {skill} into portfolio-ready proof."


def _collect_candidates(analysis):
    role = analysis.get("role") or "Python Developer"
    if role not in ROLE_PROFILES:
        role = "Python Developer"
    missing_required = list(analysis.get("missing_skills") or [])
    missing_preferred = list(analysis.get("missing_preferred_skills") or [])
    matched_skills = list(analysis.get("matched_skills") or [])

    skill_queue = []
    seen_skills = set()
    for skill in missing_required:
        lowered = skill.lower().strip()
        if lowered and lowered not in seen_skills:
            seen_skills.add(lowered)
            skill_queue.append((lowered, "required"))
    for skill in missing_preferred:
        lowered = skill.lower().strip()
        if lowered and lowered not in seen_skills:
            seen_skills.add(lowered)
            skill_queue.append((lowered, "preferred"))

    if not skill_queue:
        for skill in ROLE_MASTERY_FALLBACK.get(role, ["git", "docker", "pytest"]):
            if skill not in seen_skills:
                seen_skills.add(skill)
                skill_queue.append((skill, "mastery"))

    candidates = []
    # Order so top missing skills get a balanced mix of course, tutorial, and documentation
    for skill, priority in skill_queue:
        for entry in _catalog_entries_for_skill(skill):
            candidates.append({
                **entry,
                "priority": priority,
                "reason": _default_reason(skill, priority, role, matched_skills),
            })
    return role, skill_queue, candidates


def _select_balanced_recommendations(candidates, limit=12):
    """Order recommendations so top missing skills span courses, tutorials, and docs."""
    # Group by (priority rank, skill insertion order) and interleave resource types cleanly.
    by_skill = {}
    skill_order = []
    for item in candidates:
        skill = item["skill"]
        if skill not in by_skill:
            by_skill[skill] = {}
            skill_order.append(skill)
        by_skill[skill][item["type"]] = item

    selected = []
    # First pass: take 1 item per skill rotating course -> tutorial -> documentation
    # so the top 6 cards on Overview cover multiple missing skills AND all 3 formats.
    for index, skill in enumerate(skill_order):
        preferred_type = RESOURCE_TYPES[index % len(RESOURCE_TYPES)]
        pool = by_skill[skill]
        pick = pool.get(preferred_type) or next(iter(pool.values()))
        selected.append(pick)

    # Second pass: add remaining resource types for the highest-priority skills so users
    # filtering by Courses / Tutorials / Documentation in View All have full coverage.
    seen_keys = {(item["skill"], item["type"]) for item in selected}
    for skill in skill_order:
        for rtype in RESOURCE_TYPES:
            if len(selected) >= limit:
                return selected
            item = by_skill[skill].get(rtype)
            if item and (item["skill"], item["type"]) not in seen_keys:
                selected.append(item)
                seen_keys.add((item["skill"], item["type"]))

    return selected[:limit]


def _apply_ai_personalization(analysis, github, selected):
    role = analysis.get("role") or "Python Developer"
    matched = ", ".join(analysis.get("matched_skills") or []) or "None detected"
    missing_req = ", ".join(analysis.get("missing_skills") or []) or "None"
    missing_pref = ", ".join(analysis.get("missing_preferred_skills") or []) or "None"
    github_langs = ", ".join(list((github or {}).get("languages", {}).keys())[:5]) or "Not connected"

    catalog_summary = [
        {
            "id": idx,
            "skill": item["skill"],
            "type": item["type"],
            "title": item["title"],
            "priority": item["priority"],
        }
        for idx, item in enumerate(selected)
    ]

    prompt = (
        f"Personalize learning recommendations for a student targeting {role}.\n"
        f"Matched skills: {matched}.\n"
        f"Missing required skills: {missing_req}.\n"
        f"Missing preferred skills: {missing_pref}.\n"
        f"GitHub languages: {github_langs}.\n"
        f"Candidate resources: {json.dumps(catalog_summary)}\n"
        'Return JSON only with exact shape: {"items":[{"id":0,"reason":"1 concise sentence explaining why this resource helps close the gap"}]}.\n'
        "Order items from highest to lowest impact for the missing skills. Keep every reason practical, encouraging, and grounded only in the listed skills."
    )

    ai_result = generate_json(prompt, timeout=25)
    if not _valid_ai_payload(ai_result, len(selected)):
        return None

    by_id = {idx: item for idx, item in enumerate(selected)}
    ordered = []
    used = set()
    for entry in ai_result["items"]:
        idx = entry["id"]
        if idx in by_id and idx not in used:
            used.add(idx)
            updated = dict(by_id[idx])
            updated["reason"] = entry["reason"].strip()[:280]
            ordered.append(updated)
    for idx, item in by_id.items():
        if idx not in used:
            ordered.append(dict(item))
    return ordered


def _valid_ai_payload(payload, candidate_count):
    if not isinstance(payload, dict):
        return False
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        return False
    for item in items:
        if not isinstance(item, dict):
            return False
        if type(item.get("id")) is not int or not (0 <= item["id"] < candidate_count):
            return False
        if not isinstance(item.get("reason"), str) or not item["reason"].strip():
            return False
    return True


def create_recommendations(analysis, github=None, *, use_ai=True, limit=12):
    """Build personalized course, tutorial, and documentation recommendations for missing skills."""
    if not analysis:
        return {"source": "Built-in skill recommender", "items": []}

    role, _skill_queue, candidates = _collect_candidates(analysis)
    selected = _select_balanced_recommendations(candidates, limit=limit)
    source = "Built-in skill recommender (local AI unavailable)"

    if use_ai and selected:
        ai_ordered = _apply_ai_personalization(analysis, github, selected)
        if ai_ordered:
            selected = ai_ordered
            source = f"Ollama · {MODEL}"

    return {
        "role": role,
        "source": source,
        "items": selected,
    }
