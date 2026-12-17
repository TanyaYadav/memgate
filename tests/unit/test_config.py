from memgate.core.config import PROJECT_ROOT


def test_project_root_is_the_repo_root():
    # .env is looked up relative to this, so moving config.py must not break it
    assert (PROJECT_ROOT / "pyproject.toml").exists()
