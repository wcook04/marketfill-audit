"""Command-line entry points for local, reproducible research audits."""

import argparse
import csv
import json
import sys
from importlib import resources
from pathlib import Path

from .audit import audit_case
from .csv_books import load_book_csv
from .links import audit_links, write_link_rows


_BOOK_EXAMPLES = ("paired-quote", "rule-risk")
_FORMATS = ("text", "json", "csv")


def example_resource(name):
    resource = resources.files("marketfill_audit").joinpath("examples", *name.split("/"))
    if resource.is_file():
        return resource
    # In a source checkout the documented examples live at the repository root.
    source = Path(__file__).resolve().parents[2] / "examples" / name
    if source.is_file():
        return source
    raise ValueError(f"installed example is missing: {name}")


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def read_case(resource):
    case = json.loads(resource.read_text(encoding="utf-8"), object_pairs_hook=_json_object)
    if not isinstance(case, dict):
        raise ValueError("a claim must be a JSON object")
    return case


def _demo(name):
    if name in _BOOK_EXAMPLES:
        return audit_case(read_case(example_resource(f"{name}.json")))
    folder = "payroll-vintages/"
    with (
        resources.as_file(example_resource(folder + "decisions.csv")) as decisions,
        resources.as_file(example_resource(folder + "features.csv")) as features,
    ):
        report = audit_links(decisions, features, max_age_ms=3_456_000_000)
    report["title"] = "Which January payroll estimate was public?"
    report["assumptions"] = [
        "Values are jobs added. The two BLS release times stand in for availability. "
        "Decision times are hypothetical. Actual delivery to a collector was unmeasured."
    ]
    return report


def _worst_value(side, size):
    for result in side["results"]:
        if result["size"] == size:
            net = result["worst_net"]
            if net is None:
                return result["status"].replace("_", " ")
            return "+" + net if net != "0" and not net.startswith("-") else net
    return "unavailable"


def _table(headers, rows):
    strings = [[str(cell) for cell in row] for row in [headers, *rows]]
    widths = [max(len(row[i]) for row in strings) for i in range(len(headers))]
    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
                     for row in strings)


def render_text(report):
    lines = [report.get("title", "Point-in-time feature audit"), ""]
    if "rows" in report:
        lines.append(_table(["Decision", "Linked value", "Eligibility", "Latest eligible value(s)"], [
            [row["decision_id"], row["original_value"] or "—",
             ", ".join(row["original_issues"]) or row["original_status"],
             ", ".join(dict.fromkeys(candidate["value"] for candidate in row["replacement_candidates"])) or "—"]
            for row in report["rows"]
        ]))
    else:
        lines.append(f"Worst net across the declared settlement states ({report['currency']}):")
        rows = []
        for decision in report["decisions"]:
            for comparison in decision["comparisons"]:
                size = comparison["size"]
                rows.append((decision["id"], size, _worst_value(decision["event"], size),
                             _worst_value(decision["receipt"], size)))
        lines.append(_table(["Decision", "Shares/leg", "Event time", "Received by cutoff"], rows))
        for decision in report["decisions"]:
            for view in ("receipt", "event"):
                for issue in decision[view]["issues"]:
                    lines.append(f"{decision['id']} ({view}): {issue['code']} {issue.get('leg', '')}".rstrip())
            witnesses = [c["clock_witness"] for c in decision["comparisons"] if c["clock_witness"]]
            if witnesses:
                w = witnesses[0]
                if w.get("late_by_ms"):
                    lines.append(f"{decision['id']}: the {w['leg']} update arrived {w['late_by_ms']} ms after the cutoff.")
        for state, note in report["notes"].items():
            lines.append(f"{state}: {note}")
    if report.get("assumptions"):
        lines.extend(["", *report["assumptions"]])
    return "\n".join(lines)


def _write_comparisons(report, stream):
    fields = ["decision_id", "at_ms", "size", "receipt_status", "event_status",
              "receipt_modeled_cost", "event_modeled_cost", "receipt_worst_net", "event_worst_net",
              "first_differing_leg", "receipt_issues", "event_issues"]
    writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for decision in report["decisions"]:
        for comparison in decision["comparisons"]:
            row = {key: comparison.get(key) for key in fields}
            row.update(decision_id=decision["id"], at_ms=decision["at_ms"])
            for side in ("receipt", "event"):
                row[f"{side}_issues"] = json.dumps(decision[side]["issues"], separators=(",", ":"))
            writer.writerow(row)


def _emit(report, fmt):
    if fmt == "json":
        print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    elif fmt == "csv":
        if "rows" in report:
            write_link_rows(report["rows"], sys.stdout)
        else:
            _write_comparisons(report, sys.stdout)
    else:
        print(render_text(report))


def _parser():
    parser = argparse.ArgumentParser(prog="marketfill-audit",
                                     description="Check which prices and features supported a decision.")
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="run a bundled offline case")
    demo.add_argument("name", nargs="?", default="paired-quote", choices=[*_BOOK_EXAMPLES, "payroll"])
    audit = commands.add_parser("audit", help="check the displayed cost and settlement of a buy basket")
    audit.add_argument("claim", type=Path)
    audit.add_argument("--books", type=Path, help="full book snapshots in local CSV, for a claim without snapshots")
    links = commands.add_parser("links", help="test existing decision–feature links and find eligible replacements")
    links.add_argument("--decisions", type=Path, required=True)
    links.add_argument("--features", type=Path, required=True)
    links.add_argument("--max-age-ms", type=int, required=True)
    links.add_argument("--processing-ms", type=int, default=0)
    for subparser in (demo, audit, links):
        subparser.add_argument("--format", choices=_FORMATS, default="text", help="output format (default: text)")
    example = commands.add_parser("example", help="print an editable claim as JSON")
    example.add_argument("name", choices=_BOOK_EXAMPLES)
    example.add_argument("--without-books", action="store_true", help="prepare a claim to use with --books")
    return parser


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "example":
            case = read_case(example_resource(f"{args.name}.json"))
            if args.without_books:
                case.pop("snapshots")
            _emit(case, "json")
        elif args.command == "demo":
            _emit(_demo(args.name), args.format)
        elif args.command == "links":
            report = audit_links(args.decisions, args.features, max_age_ms=args.max_age_ms,
                                 processing_ms=args.processing_ms)
            _emit(report, args.format)
        else:
            case = read_case(args.claim)
            if args.books is not None:
                if "snapshots" in case:
                    raise ValueError("choose one book source: remove snapshots from the claim to use --books")
                case["snapshots"] = load_book_csv(args.books)
            _emit(audit_case(case), args.format)
    except BrokenPipeError:
        return 0
    except (ValueError, OSError, csv.Error) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")
    return 0
