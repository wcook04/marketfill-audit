"""Check the two CSVs against the original U.S. Bureau of Labor Statistics releases."""

import argparse
import csv
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path
import re
from urllib.request import Request, urlopen


DIRECTORY = Path(__file__).resolve().parent
ARCHIVE = "https://www.bls.gov/news.release/archives/"
SERIES = "us-nonfarm-payroll-change-2024-01"
ORIGINAL = "empsit_02022024.htm"
REVISION = "empsit_03082024.htm"
# Both releases occurred before the 2024 spring time change in New York.
EASTERN_STANDARD_TIME = timezone(timedelta(hours=-5))


def archive_text(filename, source_dir):
    if source_dir is None:
        request = Request(
            ARCHIVE + filename,
            headers={"Accept": "text/html,application/xhtml+xml,*/*", "User-Agent": "marketfill-audit/0.1"},
        )
        with urlopen(request, timeout=20) as response:
            html = response.read().decode(response.headers.get_content_charset() or "utf-8")
    else:
        html = (source_dir / filename).read_text(encoding="utf-8")

    release = re.search(r"<pre\b[^>]*>(.*?)</pre>", html, flags=re.DOTALL | re.IGNORECASE)
    if release is None:
        raise ValueError(f"could not find release text in {filename}")
    return " ".join(unescape(release[1]).split())


def publication_ms(text, release_id):
    embargo = re.search(
        rf"embargoed until {release_id} (\d{{1,2}}:\d{{2}} [ap]\.m\.) \(ET\) \w+, "
        r"([A-Za-z]+ \d{1,2}, \d{4})",
        text,
    )
    if embargo is None:
        raise ValueError(f"could not find the embargo time for {release_id}")
    eastern = datetime.strptime(f"{embargo[2]} {embargo[1].replace('.', '')}", "%B %d, %Y %I:%M %p")
    return int(eastern.replace(tzinfo=EASTERN_STANDARD_TIME).timestamp()) * 1000


def read_vintages(source_dir):
    original = archive_text(ORIGINAL, source_dir)
    revision = archive_text(REVISION, source_dir)
    first = re.search(r"Total nonfarm payroll employment rose by ([\d,]+) in January,", original)
    second = re.search(
        r"the change for January was revised down by ([\d,]+), from \+([\d,]+) to \+([\d,]+)\.",
        revision,
    )
    if first is None or second is None:
        raise ValueError("could not find both January payroll estimates in the releases")
    initial_jobs = int(first[1].replace(",", ""))
    decrease, previous_jobs, revised_jobs = (int(value.replace(",", "")) for value in second.groups())
    if previous_jobs != initial_jobs or decrease != initial_jobs - revised_jobs:
        raise ValueError("the January revision does not reconcile to the original estimate")
    return (
        ("bls-2024-02-02", publication_ms(original, "USDL-24-0148"), initial_jobs),
        ("bls-2024-03-08", publication_ms(revision, "USDL-24-0451"), revised_jobs),
    )


def check_csv(filename, header, rows):
    with (DIRECTORY / filename).open(encoding="utf-8", newline="") as file:
        actual = list(csv.reader(file))
    expected = [header, *[[str(field) for field in row] for row in rows]]
    if actual != expected:
        raise ValueError(f"{filename} does not match the expected rows {expected!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="directory containing the two saved BLS .htm archives")
    args = parser.parse_args()
    try:
        vintages = read_vintages(args.source_dir)
        check_csv(
            "features.csv",
            ["id", "series", "event_ms", "received_ms", "value"],
            [(release, SERIES, stamp, stamp, jobs) for release, stamp, jobs in vintages],
        )
        (original_id, _, original_jobs), (revision_id, revision_ms, revised_jobs) = vintages
        early, late = revision_ms - 1000, revision_ms + 1000
        check_csv(
            "decisions.csv",
            ["id", "series", "event_ms", "decision_ms", "feature_id"],
            [
                ("early-revised", SERIES, early, early, revision_id),
                ("early-original", SERIES, early, early, original_id),
                ("late-revised", SERIES, late, late, revision_id),
            ],
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\nSee the example README for the two archive links and local-file verification.\n")
    print(f"Verified both CSVs against BLS archives. January 2024: {original_jobs:+,} revised to {revised_jobs:+,} jobs.")


if __name__ == "__main__":
    main()
