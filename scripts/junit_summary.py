"""Print a short summary of a pytest JUnit report: totals and the files run.

Used by the Dockerfile's test stage so the build log shows what was tested.
The report must be written with `-o junit_family=xunit1`, which is the
format that records each test's source file.

    python scripts/junit_summary.py /test-report/junit.xml
"""

import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path


def main(path: str) -> int:
    report = Path(path)
    if not report.exists():
        print(f"Test summary: no report at {report} (pytest did not finish)")
        return 0

    root = ET.parse(report).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")

    totals: Counter[str] = Counter()
    for suite in suites:
        for key in ("tests", "failures", "errors", "skipped"):
            totals[key] += int(suite.get(key, 0))

    per_file = Counter(
        case.get("file") or case.get("classname") or "?"
        for case in root.iter("testcase")
    )

    passed = totals["tests"] - totals["failures"] - totals["errors"] - totals["skipped"]
    print("=" * 60)
    print(
        f"Test summary: {totals['tests']} tests run from {len(per_file)} files "
        f"({passed} passed, {totals['failures']} failed, "
        f"{totals['errors']} errors, {totals['skipped']} skipped)"
    )
    for name, count in sorted(per_file.items()):
        print(f"  {count:4d}  {name}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "/test-report/junit.xml"))
