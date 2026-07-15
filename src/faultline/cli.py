import argparse
from pathlib import Path

from faultline.report import build_report, render_html, render_text


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="faultline",
        description="Scan a Java/Spring codebase for resilience risks.",
    )
    parser.add_argument("path", type=Path, help="Path to the repository to analyze")
    parser.add_argument("--html", type=Path, help="Also write an HTML report to this path")
    args = parser.parse_args()

    if not args.path.is_dir():
        raise SystemExit(f"Not a directory: {args.path}")

    report = build_report(args.path)
    print(render_text(report))

    if args.html:
        args.html.write_text(render_html(report), encoding="utf-8")
        print(f"\nHTML report written to {args.html}")


if __name__ == "__main__":
    main()
