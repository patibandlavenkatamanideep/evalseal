"""The contract documents quote numbers and names; this keeps them true.

docs/operations.md, docs/statistical-contract.md, docs/compatibility.md and
docs/verification-policy.md state limits, defaults, schema versions and command names.
Prose that has drifted from the code teaches the wrong thing confidently, and these four
pages are the ones a reviewer is told to act on.

Only checkable claims are asserted. The judgement in the prose is not testable and
should not be faked into a test.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from evalseal.adapters.recording import FORMAT_VERSION, SUPPORTED_FORMATS
from evalseal.adapters.scorer import RegexScorer
from evalseal.adapters.target import backoff_seconds
from evalseal.analyze import wilson_ci
from evalseal.evidence import case_evidence
from evalseal.ledger import FINGERPRINT_SCHEME, SUPPORTED_SCHEMAS
from evalseal.models import SCHEMA_VERSION, CaseResult
from evalseal.paired import _BOOTSTRAP_ITERS, exact_mcnemar
from evalseal.power import min_discordant_items
from evalseal.signing import PRIVATE_KEY_MODE
from evalseal.transport import (
    ACCEPT_ENCODING,
    MAX_RESPONSE_BYTES,
    MAX_TSA_RESPONSE_BYTES,
    Budget,
)

DOCS = Path(__file__).resolve().parent.parent / "docs"
OPERATIONS = DOCS / "operations.md"
STATISTICAL = DOCS / "statistical-contract.md"
COMPATIBILITY = DOCS / "compatibility.md"
VERIFICATION = DOCS / "verification-policy.md"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", [OPERATIONS, STATISTICAL, COMPATIBILITY, VERIFICATION])
def test_the_document_exists_and_is_not_a_stub(path):
    assert path.is_file(), path
    assert len(_text(path)) > 2000, f"{path.name} is too short to be the page it claims"


# --- docs/operations.md --------------------------------------------------------------

def test_the_documented_response_limits_are_the_code_s():
    text = _text(OPERATIONS)
    assert f"{MAX_RESPONSE_BYTES // 1024 // 1024} MiB" in text
    assert f"{MAX_TSA_RESPONSE_BYTES // 1024 // 1024} MiB" in text
    assert f"`{ACCEPT_ENCODING}`" in text


def test_the_documented_derived_deadline_is_the_derived_deadline():
    derived = Budget().total_deadline(lambda i: backoff_seconds(i))
    assert f"{derived:.0f} s at the defaults" in _text(OPERATIONS)


def test_the_documented_in_flight_bound_matches_the_defaults():
    """concurrency x max_response_bytes, the worst-case transfer memory."""
    bound = 4 * MAX_RESPONSE_BYTES // 1024 // 1024
    assert f"{bound} MiB at the defaults" in _text(OPERATIONS)


def test_the_documented_private_key_mode_is_the_code_s():
    assert f"`{PRIVATE_KEY_MODE:04o}`".replace("0o", "0") in _text(OPERATIONS) or \
        f"`{PRIVATE_KEY_MODE:o}`" in _text(OPERATIONS)


def test_the_largest_committed_cassette_response_is_under_the_quoted_figure():
    """operations.md says "under 40 KB", and calls it 0.5% of the default."""
    import json

    cassettes = Path(__file__).resolve().parent / "cassettes"
    largest = 0
    for path in cassettes.glob("*.json"):
        entries = json.loads(path.read_text(encoding="utf-8")).get("entries", {})
        for entry in entries.values():
            largest = max(largest, len(json.dumps(entry).encode()))
    assert largest < 40 * 1024, largest
    assert "under 40 KB" in _text(OPERATIONS)


def test_every_troubleshooting_symptom_is_a_message_the_code_can_print():
    """Each row quotes a real string, so the table cannot describe a message that moved."""
    text = _text(OPERATIONS)
    from evalseal.ledger import IncompleteFinalRecord
    from evalseal.patterns import UnsafePattern, check_pattern
    from evalseal.transport import ResponseTooLarge, _Clock, read_bounded

    for fragment in (
        "is already being written by another evalseal process",
        "ends with an incomplete record",
        "TAMPER DETECTED at record",
        "carries no hash at all",
        "nests an unbounded quantifier",
        "UNSCORABLE OBSERVATIONS",
        "ran out of time",
    ):
        assert fragment in text, fragment

    # And three of them, produced for real.
    with pytest.raises(UnsafePattern, match="nests an unbounded quantifier"):
        check_pattern("(a+)+")
    with pytest.raises(ResponseTooLarge):
        read_bounded([b"xx"], 1, "x")
    with pytest.raises(Exception, match="ran out of time"):
        _Clock(0.0).check("x")
    assert issubclass(IncompleteFinalRecord, ValueError)


def test_the_recovery_and_rotation_procedures_name_real_flags():
    text = _text(OPERATIONS)
    for flag in ("--overwrite-public", "--max-response-bytes", "--deadline",
                 "--max-retries", "--cassette", "evalseal recover", "--yes"):
        assert flag in text, flag


# --- docs/statistical-contract.md ----------------------------------------------------

def test_the_six_item_floor_is_the_floor():
    text = _text(STATISTICAL)
    assert min_discordant_items(0.05) == 6
    assert exact_mcnemar(6, 0) == pytest.approx(0.03125)
    assert "**six**" in text and "2 × 0.5^n" in text


def test_the_documented_bootstrap_resample_count_is_the_code_s():
    assert f"{_BOOTSTRAP_ITERS:,}".replace(",", " ") in _text(STATISTICAL)


def test_the_quoted_wilson_half_width_at_five_of_five():
    lo, hi = wilson_ci(5, 5)
    assert round((hi - lo) / 2, 3) == 0.217
    assert "0.217" in _text(STATISTICAL)


def test_the_quoted_pass_and_flip_margins_at_three_of_five():
    case = CaseResult(case_id="a", scores=[1.0] * 3 + [0.0] * 2, mean=0.6,
                      ci95=wilson_ci(3, 5), flip_rate=0.4, stability="UNSTABLE",
                      majority_verdict=1, pass_count=3, fail_count=2, flip_count=2)
    evidence = case_evidence(case)
    assert evidence.pass_rate_margin == pytest.approx(0.326, abs=5e-4)
    assert evidence.flip_rate_margin == pytest.approx(0.191, abs=5e-4)
    assert "0.326 against\n0.191" in _text(STATISTICAL) or \
        "0.326 against 0.191" in _text(STATISTICAL)


def test_the_three_budget_states_are_named_by_their_real_values():
    from evalseal.policy import (
        EVIDENCE_OF_REGRESSION,
        EVIDENCE_WITHIN_BUDGET,
        INSUFFICIENT_EVIDENCE,
    )

    text = _text(STATISTICAL)
    for value in (EVIDENCE_OF_REGRESSION, EVIDENCE_WITHIN_BUDGET,
                  INSUFFICIENT_EVIDENCE):
        assert f"`{value}`" in text, value
    assert "require_evidence_within_budget" in text
    assert "fail_on_evidence_of_regression" in text


def test_every_drift_kind_is_in_the_grounds_table():
    from evalseal import drift as drift_module

    text = _text(STATISTICAL)
    kinds = {drift_module.EVALUATOR_DRIFT, drift_module.TARGET_CHANGE,
             drift_module.TARGET_VARIANCE, drift_module.JUDGE_VARIANCE,
             drift_module.CANNOT_ISOLATE, drift_module.STABLE}
    for kind in kinds:
        assert f"`{kind}`" in text, kind


# --- docs/compatibility.md -----------------------------------------------------------

def test_the_documented_versions_are_the_current_ones():
    text = _text(COMPATIBILITY)
    assert f"`{SCHEMA_VERSION}`" in text
    assert f"1.0 … {SUPPORTED_SCHEMAS[-1]}" in text
    assert f"evalseal-fp/{FINGERPRINT_SCHEME}" in text
    assert f"| **cassette format** | `{FORMAT_VERSION}` |" in text
    readable = " and ".join(str(v) for v in SUPPORTED_FORMATS)
    assert readable in text


def test_every_supported_schema_has_a_row_in_the_table():
    text = _text(COMPATIBILITY)
    for version in SUPPORTED_SCHEMAS:
        assert f"| {version} |" in text, version


def test_the_field_counts_in_the_table_match_the_strip_table():
    from evalseal.ledger import _FIELDS_ADDED_IN

    text = _text(COMPATIBILITY)
    for version, paths in _FIELDS_ADDED_IN.items():
        if len(paths) > 1:
            assert f"({len(paths)} paths)" in text, (version, len(paths))


def test_the_runtime_dependencies_quoted_are_the_declared_ones():
    import tomllib

    project = tomllib.loads(
        (Path(__file__).resolve().parent.parent / "pyproject.toml")
        .read_text(encoding="utf-8"))["project"]
    text = _text(COMPATIBILITY)
    for spec in project["dependencies"]:
        bare = spec.split("#")[0].strip()
        assert f"`{bare}`" in text, bare


def test_the_migration_notes_name_the_new_commands():
    text = _text(COMPATIBILITY)
    assert "evalseal evidence" in text and "evalseal recover" in text


def test_a_pattern_the_migration_note_promises_still_loads():
    """compatibility.md says fifteen real patterns are tested to still load."""
    for pattern in (r"^yes$", r"(abc)+", r"[+*]+", r"(a+){2}", r"PASS|FAIL"):
        RegexScorer(pattern)


# --- docs/verification-policy.md -----------------------------------------------------

def test_the_assurance_levels_are_all_described():
    text = _text(VERIFICATION)
    for level in ("L0", "L1", "L2", "L3", "L4"):
        assert f"**{level}" in text, level


def test_the_fail_closed_table_names_real_check_rules():
    text = _text(VERIFICATION)
    for rule in ("prereg.require_signature", "prereg.require_anchor",
                 "prereg.require_external_anchor", "drift.max_score_regression",
                 "run.require_independent_repeats"):
        assert rule in text, rule


def test_the_phrases_it_promises_not_to_print_are_not_printed():
    """Each one has a test elsewhere; this asserts the promise names real behaviour."""
    from evalseal.decompose import CaseDecomposition, Decomposition
    from evalseal.decompose import render as render_decomposition
    from evalseal.paired import INCONCLUSIVE, PairedComparison

    comparison = PairedComparison(n_items=5, delta=0.0, ci=(-0.2, 0.2), p_value=1.0,
                                  test="exact_mcnemar", verdict=INCONCLUSIVE)
    assert "no difference" not in comparison.summary().lower()

    decomposition = Decomposition(n_repeats=5, cases=[CaseDecomposition(
        "a", judge_only_verdicts=[1, 0, 0, 1, 1], full_verdicts=[1, 1, 1, 1, 0])])
    rendered = render_decomposition(decomposition)
    # It names apportioning as the thing it does *not* do, and never prints the
    # clipped "100%" that used to stand for a contradiction.
    assert "does not support apportioning variance" in rendered
    assert "no number here is a share of one" in rendered
    assert "100%" not in rendered


def test_the_ci_claim_is_described_as_a_claim():
    text = _text(VERIFICATION)
    assert "GITHUB_ACTIONS=true evalseal run" in text
    assert "CIProvenance.claimed" in text


# --- the documents point at each other ----------------------------------------------

@pytest.mark.parametrize("path", [OPERATIONS, STATISTICAL, COMPATIBILITY, VERIFICATION])
def test_every_relative_link_resolves(path):
    import re

    for target in re.findall(r"\]\(([^)#]+\.md)(?:#[^)]*)?\)", _text(path)):
        assert (path.parent / target).resolve().is_file(), f"{path.name} -> {target}"


# --- SECURITY.md ---------------------------------------------------------------------

def test_security_md_does_not_claim_signing_is_unimplemented():
    """It said "There is no signing yet" while `evalseal sign` had shipped."""
    security = (Path(__file__).resolve().parent.parent / "SECURITY.md"
                ).read_text(encoding="utf-8")
    assert "no signing yet" not in security
    assert "Signing the head closes that gap" in security
    # And it says what a signature does not establish, which is the part that matters.
    assert "that the run happened as described" in security


def test_security_md_describes_the_key_handling_the_code_does():
    security = (Path(__file__).resolve().parent.parent / "SECURITY.md"
                ).read_text(encoding="utf-8")
    assert "O_CREAT|O_EXCL|O_NOFOLLOW" in security
    assert f"`{PRIVATE_KEY_MODE:o}`".replace("600", "0600") in security
    assert "--overwrite-public" in security


# --- the delivery documents ----------------------------------------------------------

READINESS = DOCS / "readiness.md"
RELEASE_NOTES = DOCS / "release-notes-2.3.0-draft.md"
REVIEWER = DOCS / "reviewer-checklist.md"


@pytest.mark.parametrize("path", [READINESS, RELEASE_NOTES, REVIEWER])
def test_the_delivery_document_exists_and_links_resolve(path):
    import re

    assert path.is_file(), path
    text = path.read_text(encoding="utf-8")
    assert len(text) > 1500, f"{path.name} is too short to be the page it claims"
    for target in re.findall(r"\]\(([^)#:]+\.md)(?:#[^)]*)?\)", text):
        assert (path.parent / target).resolve().is_file(), f"{path.name} -> {target}"


def test_the_readiness_matrix_covers_every_command():
    """A capability with no row is a capability nobody decided about."""

    from evalseal.cli import app

    text = READINESS.read_text(encoding="utf-8")
    commands = {c.name or c.callback.__name__ for c in app.registered_commands}
    # The ones whose readiness is a judgement rather than a given.
    for name in ("import", "diff", "drift", "power", "evidence", "decompose",
                 "recover", "verify", "anchor", "sign"):
        assert name in commands
        assert name in text, f"readiness.md says nothing about `{name}`"


def test_the_readiness_matrix_does_not_claim_adoption():
    text = READINESS.read_text(encoding="utf-8")
    assert "Nobody outside this repository has used it" in text
    assert "the maintainer's demo is not adoption" in text


def test_the_readiness_matrix_keeps_the_open_items_open():
    """Each is a known gap documented elsewhere; none may quietly disappear."""
    text = READINESS.read_text(encoding="utf-8")
    for gap in ("Overlapping alternation is not", "NFS or SMB",
                "passes on `insufficient_evidence`", "reports `unknown`",
                "TSA signature NOT verified by EvalSeal"):
        assert gap in text, gap


def test_the_release_notes_are_marked_as_a_draft_and_the_version_is_unchanged():
    import tomllib

    text = RELEASE_NOTES.read_text(encoding="utf-8")
    assert "Nothing is tagged, built or published" in text
    project = tomllib.loads(
        (DOCS.parent / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["version"] == "2.2.0"
    assert "still reports `2.2.0`" in text


def test_the_quickstart_says_the_importer_is_not_in_the_published_release():
    """`pip install evalseal` gets 2.2.0, which has no `import` command.

    The promptfoo page is the one a second person is handed, and its pilot checklist
    used to open with "pip install evalseal in a fresh virtual environment". Following
    that, the page's own first command answers *No such command 'import'*. The label
    stays until the version that ships the importer is the declared one.
    """
    import tomllib

    project = tomllib.loads(
        (DOCS.parent / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["version"] == "2.2.0", \
        "the version moved: say which release has the importer, or drop the label"
    page = _flat(_text(QUICKSTART))
    assert "`evalseal import` is not in a release yet" in page
    assert "the published package is **2.2.0**" in page.lower()


def test_the_release_notes_lead_with_the_two_upgrade_consequences():
    text = " ".join(RELEASE_NOTES.read_text(encoding="utf-8").split())
    assert "scores from `answer_match` may change" in text
    assert "evaluator pin on such a suite will fail" in text
    assert "49 are read differently" in text
    assert "No independent adoption" in text


def test_the_reviewer_checklist_is_short_enough_to_finish():
    text = REVIEWER.read_text(encoding="utf-8")
    assert len(text.splitlines()) < 100, "a checklist nobody finishes is unused"
    assert text.count("- [ ]") <= 6


# --- the counts the delivery documents quote ------------------------------------------
#
# Each of these was wrong or unbacked when it was written. A count in prose has to be
# derived from the thing it counts, or it is a number maintained by remembering to.

QUICKSTART = (DOCS.parent / "examples" / "integrations" / "promptfoo" / "README.md")
FRONT_PAGE = DOCS.parent / "README.md"
RESULTS = DOCS.parent / "examples" / "gsm8k_compare" / "RESULTS.md"

_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven",
          8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve"}


def _flat(text: str) -> str:
    """Whitespace-insensitive, so a wrapped line and a padded column still match."""
    return " ".join(text.split())


def _fence(text: str, containing: str) -> str:
    """The fenced block of a markdown page that holds `containing`, without its tag."""
    blocks = text.split("```")[1::2]
    found = [b for b in blocks if containing in b]
    assert len(found) == 1, f"{containing!r} is in {len(found)} fenced blocks, want 1"
    head, _, rest = found[0].partition("\n")
    return rest if head.strip().isalpha() else found[0]


def test_the_schema_count_in_the_delivery_docs_is_the_real_count():
    """It said "nine" while ten were supported, in two documents."""
    word = _WORDS[len(SUPPORTED_SCHEMAS)]
    assert f"{word} supported schema versions" in _text(READINESS)
    assert f"{word} versions still verify" in _text(REVIEWER)
    first, last = SUPPORTED_SCHEMAS[0], SUPPORTED_SCHEMAS[-1]
    assert f"({first} … {last})" in _text(READINESS), "the range drifted from the set"


def test_the_documented_oracle_sweep_is_the_sweep_that_runs():
    """readiness.md claimed an exhaustive cross-check; six pairs were checked."""
    from test_paired import ORACLE_LIMIT

    assert f"up to {ORACLE_LIMIT} each way" in _text(READINESS)
    assert "exhaustively" in _text(READINESS)


def test_the_quoted_ci_lane_count_is_what_the_matrix_expands_to():
    import yaml

    workflow = yaml.safe_load(
        (DOCS.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    lanes = 0
    for job in workflow["jobs"].values():
        matrix = job.get("strategy", {}).get("matrix", {})
        axes = [v for k, v in matrix.items()
                if k not in ("include", "exclude") and isinstance(v, list)]
        combos = 1
        for axis in axes:
            combos *= len(axis)
        lanes += (combos if axes else 1) + len(matrix.get("include", []))
    word = _WORDS[lanes]
    assert f"the {word} CI lanes" in _text(READINESS), lanes
    assert f"{word} lanes" in _text(REVIEWER), lanes

    # The same line names the platforms and the Python range. Drop 3.11 from the matrix
    # and the page would go on claiming it.
    pythons, oses = set(), set()
    for job in workflow["jobs"].values():
        matrix = job.get("strategy", {}).get("matrix", {})
        entries = [matrix, *matrix.get("include", [])]
        for entry in entries:
            if isinstance(entry.get("python-version"), list):
                pythons.update(entry["python-version"])
            elif isinstance(entry.get("python-version"), str):
                pythons.add(entry["python-version"])
            value = entry.get("os")
            oses.update(value if isinstance(value, list) else [value] if value else [])
    low, high = min(pythons, key=_as_version), max(pythons, key=_as_version)
    assert f"Python {low}\u2013{high}" in _flat(_text(READINESS)), sorted(pythons)
    names = {"ubuntu": "Linux", "macos": "macOS", "windows": "Windows"}
    for runner_os in oses:
        name = names[runner_os.split("-")[0]]
        assert name in _text(READINESS), f"{runner_os} is in the matrix, not on the page"


def _as_version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def test_the_regrade_figure_is_the_same_on_both_pages():
    """The release note quotes 49; RESULTS.md splits it 12 and 37."""
    results = _flat(_text(RESULTS))
    assert "**49 of those replies are now read differently**: 12 of flash's and 37 of "\
           "gemma's" in results
    assert "49 are read differently" in _flat(_text(RELEASE_NOTES))


def test_the_quickstart_transcript_is_what_the_commands_print(tmp_path, monkeypatch):
    """The page a second person follows, run as written.

    It quoted `Chain intact: 2 record(s)` from the gate, which the four commands on the
    page cannot produce - the gate appends nothing, so the ledger holds one record.
    """
    import json
    import shutil

    from typer.testing import CliRunner

    from evalseal.cli import app

    page = _text(QUICKSTART)
    export = (DOCS.parent / "tests" / "fixtures" / "importers" / "promptfoo"
              / "arithmetic-export.json")
    monkeypatch.chdir(tmp_path)
    shutil.copy(export, tmp_path / "your-export.json")
    runner = CliRunner()

    # 1. Import.
    result = runner.invoke(app, ["import", "your-export.json",
                                 "--ledger", ".evalseal/promptfoo.jsonl"])
    assert result.exit_code == 0, result.output
    for line in _fence(page, "Imported promptfoo").strip().splitlines():
        assert _flat(line) in _flat(result.output), line

    # 2. Read the receipt. This step had no check at all, and its block was not what
    # the command prints: the wrong bullet, two columns short, the rows in an order the
    # report does not use. The width of the rendering belongs to whoever ran it, so the
    # page quotes an abridged table and says so - but the numbers in it are checked
    # here against `report --json`, which no rendering can reshape.
    report = runner.invoke(app, ["report", "report.json"])
    assert report.exit_code == 0, report.output
    head, _, table = _fence(page, "\u2022 Source: imported").partition(" case_id")
    for line in head.strip().splitlines():
        assert _flat(line) in _flat(report.output), line

    machine = runner.invoke(app, ["report", "report.json", "--json"])
    assert machine.exit_code == 0, machine.output
    cases = {case["case_id"]: case for case in json.loads(machine.output)["cases"]}
    quoted = [row.strip() for row in table.splitlines()[1:] if row.strip()]
    assert [row.rsplit(maxsplit=6)[0] for row in quoted] == list(cases), \
        "the page's rows are not the report's rows in the report's order"
    for row in quoted:
        case_id, runs, passes, fails, flips, rate, majority = row.rsplit(maxsplit=6)
        case = cases[case_id]
        assert case["runs"] == int(runs), row
        assert case["verdict_distribution"]["pass"] == int(passes), row
        assert case["verdict_distribution"]["fail"] == int(fails), row
        assert case["flip_count"] == int(flips), row
        assert f"{case['flip_rate']:.0%}" == rate, row
        assert {None: "-", 0: "FAIL", 1: "PASS"}[case["majority_verdict"]] == majority, row

    # What the sentence under that table rests on: a case whose repeats all errored and
    # a case that was graded and failed must not render alike. promptfoo marks both
    # `success: false`.
    assert cases["a case the provider errors on"]["verdict_sequence"] == "---"
    assert cases["a question the provider answers wrongly"]["verdict_sequence"] == "FFF"

    # 3. Verify, clean and then tampered.
    ok = runner.invoke(app, ["verify", "--ledger", ".evalseal/promptfoo.jsonl",
                             "--artifacts"])
    assert ok.exit_code == 0, ok.output
    assert _flat(_fence(page, "matches the sealed digest")) in _flat(ok.output)

    export_file = tmp_path / "your-export.json"
    payload = json.loads(export_file.read_text(encoding="utf-8"))
    payload["results"]["results"][0]["score"] = 0.5
    export_file.write_text(json.dumps(payload), encoding="utf-8")
    changed = runner.invoke(app, ["verify", "--ledger", ".evalseal/promptfoo.jsonl",
                                  "--artifacts"])
    assert changed.exit_code == 1, changed.output
    assert _flat(_fence(page, "does not match the digest")) in _flat(changed.output)
    chain_only = runner.invoke(app, ["verify", "--ledger", ".evalseal/promptfoo.jsonl"])
    assert chain_only.exit_code == 0, "the page says the chain still verifies"

    # 4. Gate, with the policy the page quotes.
    (tmp_path / "policy.json").write_text(_fence(page, '"version": 1'),
                                          encoding="utf-8")
    gate = runner.invoke(app, ["gate", "--ledger", ".evalseal/promptfoo.jsonl",
                               "--policy", "policy.json"])
    assert gate.exit_code == 3, gate.output
    for line in _fence(page, "run.verify_ledger").strip().splitlines():
        assert _flat(line) in _flat(gate.output), line


def _console_steps(block: str) -> list[tuple[list[str], list[str]]]:
    """A `console` fence read back as the steps it shows: argv, and the lines under it.

    A line beginning `$ ` is a command; everything up to the next one is what the page
    says that command prints.
    """
    import shlex

    steps: list[tuple[list[str], list[str]]] = []
    for line in block.splitlines():
        if line.startswith("$ "):
            argv = shlex.split(line[2:])
            assert argv[0] == "evalseal", line
            steps.append((argv[1:], []))
        elif line.strip() and steps:
            steps[-1][1].append(line)
    return steps


def test_the_front_page_quickstart_prints_what_the_front_page_says(tmp_path,
                                                                   monkeypatch):
    """README.md's three commands, run from a clean directory as the page says to.

    This is the transcript most people meet first, and until now nothing ran it. The
    page is allowed to abridge - the full `run` output is a screenful - but then it has
    to say so, because a block that shows four lines of a forty-line output and does not
    mention it is a claim about what the command prints.
    """
    import shutil

    from typer.testing import CliRunner

    from evalseal.cli import app

    page = _text(FRONT_PAGE)
    root = DOCS.parent
    shutil.copytree(root / "examples" / "borderline_judge",
                    tmp_path / "examples" / "borderline_judge")
    (tmp_path / "tests" / "cassettes").mkdir(parents=True)
    shutil.copy(root / "tests" / "cassettes" / "run.json",
                tmp_path / "tests" / "cassettes" / "run.json")
    monkeypatch.chdir(tmp_path)
    runner = CliRunner()

    steps = _console_steps(_fence(page, "$ evalseal verify"))
    assert [argv[0] for argv, _ in steps] == ["run", "verify", "gate"], steps
    for argv, quoted in steps:
        result = runner.invoke(app, argv)
        assert result.exit_code in (0, 3), (argv, result.exit_code, result.output)
        for line in quoted:
            assert _flat(line) in _flat(result.output), (argv, line)
        printed = [line for line in result.output.splitlines() if line.strip()]
        if len(printed) > len(quoted):
            # Said once, under the block, for whichever commands print more than the
            # page shows. `gate` prints one line today and a rule per check after the
            # ledger rules land, so this cannot be hard-coded per command.
            assert "excerpted" in page, (
                f"`evalseal {' '.join(argv)}` prints {len(printed)} lines where the "
                f"page shows {len(quoted)}, and the page does not say it is excerpted")


# --- the fragments those links carry --------------------------------------------------
#
# `test_every_relative_link_resolves` throws the `#fragment` away before resolving, so
# no anchor in this repository had ever been checked. Two of them are where the reviewer
# checklist sends a reader: the fork trust boundary and the upgrade notes.

def _heading_slugs(text: str) -> set[str]:
    """github-slugger's rule: lowercase, keep word characters, hyphen and space.

    Repeated headings get `-1`, `-2`, as GitHub does, so a page with two "## Limits"
    sections resolves both.
    """
    import re

    slugs: set[str] = set()
    seen: dict[str, int] = {}
    for line in text.splitlines():
        match = re.match(r"^(#{1,6})\s+(.*)$", line)
        if not match:
            continue
        heading = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", match.group(2).strip().lower())
        base = re.sub(r"[^\w\- ]", "", heading, flags=re.UNICODE).replace(" ", "-")
        count = seen.get(base, 0)
        slugs.add(base if count == 0 else f"{base}-{count}")
        seen[base] = count + 1
    return slugs


def _prose(text: str) -> str:
    """Markdown with code removed. A link inside a code span is not a link.

    Documentation about links has to be able to quote link syntax; the CHANGELOG
    entry for this very test does.
    """
    import re

    without_fences = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    return re.sub(r"`[^`\n]*`", "", without_fences)


def test_every_anchor_in_every_markdown_file_names_a_real_heading():
    import re

    root = DOCS.parent
    files = [p for p in root.rglob("*.md")
             if not {".git", "node_modules", ".venv", "build", "dist"} & set(p.parts)]
    assert len(files) > 30, "the sweep stopped finding the documentation"

    slugs = {p.resolve(): _heading_slugs(p.read_text(encoding="utf-8")) for p in files}
    checked, broken = 0, []
    for path in files:
        text = _prose(path.read_text(encoding="utf-8"))
        for target, anchor in re.findall(r"\]\(([^)#:\s]*\.md)#([^)\s]+)\)", text):
            checked += 1
            destination = (path.parent / target).resolve()
            if not destination.is_file():
                broken.append(f"{path.relative_to(root)} -> {target}#{anchor} (no file)")
            elif anchor not in slugs[destination]:
                broken.append(f"{path.relative_to(root)} -> {target}#{anchor}")
        for anchor in re.findall(r"\]\(#([^)\s]+)\)", text):
            checked += 1
            if anchor not in slugs[path.resolve()]:
                broken.append(f"{path.relative_to(root)} -> #{anchor} (same file)")

    assert not broken, "anchors that go nowhere:\n  " + "\n  ".join(broken)
    assert checked >= 15, f"only {checked} anchored links found; the regex has drifted"


# --- the front page quotes intervals too ----------------------------------------------

def test_the_intervals_the_readme_quotes_are_the_ones_wilson_ci_returns():
    """README.md is where most readers meet these numbers; `alpha` decides them."""
    readme = (DOCS.parent / "README.md").read_text(encoding="utf-8")
    for k, n in [(5, 5), (4, 5), (3, 5), (18, 20)]:
        low, high = wilson_ci(k, n)
        assert f"[{low:.2f}, {high:.2f}]" in readme, f"{k}/{n}"
    assert f"{min_discordant_items(0.05)}" == "6"
    assert "six items must move in the same direction" in " ".join(readme.split())


# --- section numbers one page cites in another ----------------------------------------
#
# `§7` inside statistical-contract.md meant metrics.md's §7 ("change in majority
# verdicts") while this page's own §7 is "What none of this supports". Renumbering
# either page silently moved every such reference.

#: (page, section number) -> a phrase that must be in that section's heading.
_CITED_SECTIONS = {
    ("metrics.md", 6): "difference in mean score",
    ("metrics.md", 7): "change in majority verdicts",
    ("metrics.md", 8): "unscorable observations",
    ("metrics.md", 10): "comparability",
    ("metrics.md", 11): "the supported answer format",
    ("metrics.md", 12): "independence of observations",
    ("statistical-contract.md", 4): "the decision rules",
}


def test_every_section_number_another_page_cites_is_still_that_section():
    import re

    for (name, number), subject in _CITED_SECTIONS.items():
        text = _text(DOCS / name)
        headings = re.findall(rf"^#{{1,6}}\s+{number}\.\s+(.*)$", text, re.MULTILINE)
        assert len(headings) == 1, f"{name} has {len(headings)} sections numbered {number}"
        assert subject in headings[0].lower(), \
            f"{name} §{number} is now {headings[0]!r}, not {subject!r}"


def test_a_section_reference_says_which_document_it_is_in():
    """Only where the ambiguity bites: a page that has its own §6 and §7."""
    import re

    for page in (STATISTICAL, VERIFICATION, READINESS, REVIEWER):
        text = _text(page)
        links = [(m.start(), m.end(), m.group(2))
                 for m in re.finditer(r"\[([^\]]*)\]\(([^)]*)\)", text)]
        for match in re.finditer(r"§(\d+)", text):
            before = text[max(0, match.start() - 24):match.start()]
            inside_link_to_a_page = any(
                start <= match.start() < end and ".md" in target
                for start, end, target in links)
            assert ".md" in before or inside_link_to_a_page, (
                f"{page.name} cites §{match.group(1)} without saying which document: "
                f"...{text[max(0, match.start() - 40):match.end() + 20]}...")


# --- every flag the documentation tells someone to type -------------------------------

def test_every_documented_cli_flag_exists():
    """`evalseal diff --before X --after Y` was in fingerprint-schemes.md; `diff`
    takes two positional arguments, so that line exits with "Got unexpected extra
    argument(s)". `evalseal import --provenance` was in integrations.md, left over from
    a design that was not what shipped.

    Scope: anything written as a runnable `evalseal <command> … --flag` in any markdown
    file, workflow or shell script in the repository, inside a code fence or not. A flag
    that does not exist yet does not belong in a command line — prose can describe it.

    The first version of this scan read `*.md` only, which is how the two example
    workflows went unchecked while the page beside them was checked line by line.
    """
    import re

    import typer.main

    from evalseal.cli import app

    cli = typer.main.get_command(app)
    known = {}
    for name, command in cli.commands.items():
        options = set()
        for parameter in command.params:
            options.update(parameter.opts)
            options.update(parameter.secondary_opts)
        known[name] = {o for o in options if o.startswith("--")}
    assert len(known) >= 16, known.keys()

    root = DOCS.parent
    files = [p for pattern in ("*.md", "*.yml", "*.yaml", "*.sh")
             for p in root.rglob(pattern)
             if not {".git", "node_modules", ".venv", "build", "dist"} & set(p.parts)]
    unknown, checked = [], 0
    for path in files:
        # A trailing backslash continues a shell line; join before scanning.
        text = re.sub(r"\\\n\s*", " ", path.read_text(encoding="utf-8"))
        for line in text.splitlines():
            for match in re.finditer(r"evalseal\s+([a-z-]+)((?:\s+[^\s|`]+)*)", line):
                name, rest = match.group(1), match.group(2)
                if name not in known:
                    continue  # `evalseal run`-like prose, or a word that is not a command
                for flag in re.findall(r"(--[a-z0-9-]+)", rest):
                    checked += 1
                    if flag not in known[name]:
                        unknown.append(
                            f"{path.relative_to(root)}: evalseal {name} {flag}")

    assert not unknown, "flags no command has:\n  " + "\n  ".join(sorted(set(unknown)))
    assert checked > 150, f"only {checked} flag uses found; the scan has drifted"


# --- the configuration the documentation tells someone to write -----------------------
#
# A wrong key in a documented policy or suite file is not a cosmetic error: both loaders
# refuse unknown keys, so the reader who copies the example gets an exit, not a warning.

def _json_blocks(text: str):
    import json
    import re

    for block in re.findall(r"```(?:json|jsonc)?\n(\{.*?\})\n```", text, re.DOTALL):
        try:
            payload = json.loads(block)
        except ValueError:
            continue          # prose, a fragment, or jsonc with comments
        if isinstance(payload, dict):
            yield payload


def _markdown_files():
    root = DOCS.parent
    return [p for p in root.rglob("*.md")
            if not {".git", "node_modules", ".venv", "build", "dist"} & set(p.parts)]


def _policy_blocks(text: str):
    """Every YAML or JSON block that is a policy, or a fragment of one."""
    import re

    import yaml

    from evalseal.policy import Policy

    candidates = [b for b in re.findall(r"```ya?ml\n(.*?)\n```", text, re.DOTALL)
                  if "```" not in b]
    candidates += re.findall(r"```(?:json|jsonc)?\n(\{.*?\})\n```", text, re.DOTALL)
    for block in candidates:
        try:
            payload = yaml.safe_load(block)          # a superset of JSON
        except yaml.YAMLError:
            continue
        if not isinstance(payload, dict):
            continue
        if not set(payload) & set(Policy.model_fields):
            continue
        if {"dataset", "evaluator", "scorer", "n_repeats"} & set(payload):
            continue      # a suite file, which also has a `run` section
        yield payload


def _section_model(section: str):
    from typing import get_args

    from pydantic import BaseModel

    from evalseal.policy import Policy

    annotation = Policy.model_fields[section].annotation
    args = [a for a in get_args(annotation) if a is not type(None)]
    candidate = args[0] if args else annotation
    if isinstance(candidate, type) and issubclass(candidate, BaseModel):
        return candidate
    return None


def test_every_documented_policy_validates_or_names_real_fields():
    """A complete example must load; a fragment must at least use real field names.

    The difference matters: statistical-contract.md shows two keys of `drift` to explain
    the budget states, and demanding `drift.baseline` of that would be pedantry. Demanding
    that `regression_budget_policy` still exists is not.
    """
    from evalseal.policy import Policy

    complete = fragments = 0
    for path in _markdown_files():
        for payload in _policy_blocks(path.read_text(encoding="utf-8")):
            if "version" in payload:
                complete += 1
                Policy.model_validate(payload)      # raises, naming the bad key
                continue
            fragments += 1
            for section, body in payload.items():
                assert section in Policy.model_fields, \
                    f"{path.name}: a policy has no section {section!r}"
                model = _section_model(section)
                if model is None or not isinstance(body, dict):
                    continue
                for key in body:
                    assert key in model.model_fields, \
                        f"{path.name}: {section}.{key} is not a field of {model.__name__}"
    assert complete >= 2, f"only {complete} complete policy examples found"
    assert fragments >= 5, f"only {fragments} policy fragments found"


def test_every_documented_suite_file_loads():
    from pathlib import Path

    import typer

    from evalseal.cli import _FLAT_SUITE_KEYS, _flatten_v2

    checked = 0
    for path in _markdown_files():
        for payload in _json_blocks(path.read_text(encoding="utf-8")):
            if not {"dataset", "evaluator", "scorer", "n_repeats"} & set(payload):
                continue
            checked += 1
            where = f"{path.name}: {sorted(payload)}"
            if payload.get("version") == 2:
                try:
                    _flatten_v2(payload, Path("suite.json"))
                except typer.BadParameter as exc:      # pragma: no cover - the failure
                    raise AssertionError(f"{where}\n{exc}") from exc
            else:
                assert "version" not in payload, f"{where}: unknown suite version"
                unknown = set(payload) - _FLAT_SUITE_KEYS
                assert not unknown, f"{where}: keys no suite file has: {sorted(unknown)}"
    assert checked >= 3, f"only {checked} suite examples found"


def test_every_documented_import_from_evalseal_resolves():
    """`from evalseal import …` in a code block, with the names it imports."""
    import importlib
    import re

    checked = 0
    for path in _markdown_files():
        text = path.read_text(encoding="utf-8")
        for module, names in re.findall(
                r"^from (evalseal[\w.]*) import ([^\n(]+)$", text, re.MULTILINE):
            imported = importlib.import_module(module)
            for name in (n.strip() for n in names.split(",")):
                if not name:
                    continue
                checked += 1
                assert hasattr(imported, name), \
                    f"{path.name}: {module} has no {name!r}"
    assert checked >= 15, f"only {checked} documented symbols found"
