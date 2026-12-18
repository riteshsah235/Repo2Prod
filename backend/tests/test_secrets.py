from app.analyzers.secrets import mask, redact, scan_repo, scan_text, shannon_entropy
from tests.sample_repos import FAKE_OPENAI_KEY

GITHUB_PAT = "github_pat_" + "11ABCDEFG0" * 7
AWS = "AKIA" + "Z7QH4K2M9XW3PL5N"


def test_detects_current_key_formats():
    text = f'openai = "{FAKE_OPENAI_KEY}"\ngh = "{GITHUB_PAT}"\naws = "{AWS}"\n'
    rules = {f.rule for f in scan_text(text, "x.py")}
    assert {"OPENAI_API_KEY", "GITHUB_TOKEN", "AWS_ACCESS_KEY_ID"} <= rules


def test_connection_string_with_password():
    findings = scan_text('DB = "postgres://admin:hunter2pass@db.example.com:5432/app"', "c.py")
    assert [f.rule for f in findings] == ["DATABASE_URL"]


def test_generic_assignment_needs_entropy_and_ignores_placeholders():
    assert scan_text('api_key = "your_api_key_here"', "a.py") == []
    assert scan_text('password = "aaaaaaaaaa"', "a.py") == []
    # enum members and labels that only look like credentials by name
    assert scan_text('AUTH_FAILED = "AUTH_FAILED"', "a.py") == []
    assert scan_text('token_kind = "refresh_token"', "a.py") == []
    assert scan_text('authMode = "passwordReset"', "a.py") == []
    found = scan_text('SERVICE_TOKEN = "q8Zr2LmX9vB4nT7w"', "a.py")
    assert found and found[0].env_name == "SERVICE_TOKEN"


def test_masking_and_redaction_never_expose_value():
    finding = scan_text(f'k = "{FAKE_OPENAI_KEY}"', "a.py")[0]
    assert FAKE_OPENAI_KEY not in finding.masked
    assert FAKE_OPENAI_KEY not in str(finding.public())
    assert redact(f"key={FAKE_OPENAI_KEY}", [finding]) == "key=<REDACTED:OPENAI_API_KEY>"
    assert mask("short") == "****"


def test_scan_repo_dedupes_env_names(tmp_path):
    other = FAKE_OPENAI_KEY[:-4] + "WXYZ"
    (tmp_path / "a.py").write_text(
        f'A = "{FAKE_OPENAI_KEY}"\nB = "{other}"\nC = "{FAKE_OPENAI_KEY}"\n'
    )
    names = sorted({f.env_name for f in scan_repo(tmp_path)})
    assert names == ["OPENAI_API_KEY", "OPENAI_API_KEY_2"]


def test_entropy():
    assert shannon_entropy("aaaa") == 0
    assert shannon_entropy("abcd") == 2


def test_build_template_tokens_are_not_secrets():
    """Ant, Maven and CI templates (gson's `<replace token="$next-version$">`) are not keys."""
    for line in (
        '<replace token="$next-version$" value="${project.version}">',
        'auth_token = "@AUTH_TOKEN_VALUE@"',
        'api_key: "{{ secrets.API_KEY_X }}"',
        'secret = "%MY_SECRET_9%"',
        'token = "$(cat /run/secrets/tok)"',
    ):
        assert scan_text(line, "build.xml") == [], line
    assert scan_text('api_key = "q8ZtR4nW2vLx9Kp3"', "a.py")  # a real-looking value still counts
