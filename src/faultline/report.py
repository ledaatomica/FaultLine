from pathlib import Path

from faultline.gateway_config import extract_gateway_filters
from faultline.java_analysis import analyze_file

JAVA_GLOB = "**/*.java"
CONFIG_GLOBS = ("**/application*.yml", "**/application*.yaml", "**/application*.properties")
BUILD_FILES = ("pom.xml", "build.gradle", "build.gradle.kts")


def _is_test_source(path: Path, repo_path: Path) -> bool:
    parts = path.relative_to(repo_path).parts
    return any(parts[i] == "src" and parts[i + 1] == "test" for i in range(len(parts) - 1))


def scan_files(repo_path: Path) -> dict[str, list[Path]]:
    java_files = sorted(repo_path.glob(JAVA_GLOB))
    config_files = sorted(p for glob in CONFIG_GLOBS for p in repo_path.glob(glob))
    build_files = sorted(p for name in BUILD_FILES for p in repo_path.glob(f"**/{name}"))
    return {"java": java_files, "config": config_files, "build": build_files}


def build_report(repo_path: Path) -> dict:
    files = scan_files(repo_path)

    risky, protected = [], []
    skipped_test_files = 0

    for f in files["java"]:
        findings = analyze_file(f)
        if not findings:
            continue
        if _is_test_source(f, repo_path):
            skipped_test_files += 1
            continue
        for finding in findings:
            entry = {
                "file": str(f.relative_to(repo_path)).replace("\\", "/"),
                "line": finding["line"],
                "method": finding["method"],
                "call": finding["call"],
            }
            (protected if finding["protected"] else risky).append(entry)

    config_protections = []
    for f in files["config"]:
        if f.suffix not in (".yml", ".yaml"):
            continue
        for filt in extract_gateway_filters(f):
            config_protections.append({
                "file": str(f.relative_to(repo_path)).replace("\\", "/"),
                "scope": filt["route_id"] if filt["scope"] == "route" else "default (all routes)",
                "type": filt["name"],
                "args": filt["args"],
            })

    return {
        "repo_name": repo_path.name,
        "java_files_scanned": len(files["java"]),
        "config_files_scanned": len(files["config"]),
        "build_files_scanned": len(files["build"]),
        "skipped_test_files": skipped_test_files,
        "risky_calls": risky,
        "protected_calls": protected,
        "config_protections": config_protections,
    }


def render_text(report: dict) -> str:
    lines = [
        f"FaultLine report: {report['repo_name']}",
        f"Scanned {report['java_files_scanned']} Java files, "
        f"{report['config_files_scanned']} config files, "
        f"{report['build_files_scanned']} build files "
        f"(skipped {report['skipped_test_files']} test files).",
        "",
    ]

    risky = report["risky_calls"]
    if risky:
        lines.append(f"RISKS FOUND: {len(risky)} outbound call(s) with no circuit breaker, timeout, or fallback")
        for r in risky:
            lines += [
                "",
                f"  {r['file']}:{r['line']}",
                f"  Method: {r['method']}()",
                f"  Call:   {r['call']}(...)",
                "  Why it matters: if the service behind this call is slow or down,",
                "  this code has no fallback -- it will hang or fail with the caller exposed.",
            ]
    else:
        lines.append("No unprotected outbound calls found.")

    lines.append("")
    if report["protected_calls"]:
        lines.append(f"PROTECTED: {len(report['protected_calls'])} call(s) confirmed to have a circuit breaker / fallback")
        for p in report["protected_calls"]:
            lines.append(f"  {p['file']}:{p['line']}  {p['method']}() -> {p['call']}(...)")

    if report["config_protections"]:
        lines.append("")
        lines.append("Existing resilience config (for reference):")
        for c in report["config_protections"]:
            lines.append(f"  {c['file']}  [{c['scope']}]  {c['type']} {c['args']}")

    if report["skipped_test_files"]:
        lines.append("")
        lines.append(f"({report['skipped_test_files']} test file(s) skipped -- not production risk)")

    return "\n".join(lines)


def _esc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_html(report: dict) -> str:
    risky_html = "".join(f"""
        <article class="finding high">
          <div class="finding-top">
            <span class="chip chip-high">UNPROTECTED</span>
            <span class="loc">{_esc(r['file'])}:{r['line']}</span>
          </div>
          <p class="call"><strong>{_esc(r['method'])}()</strong> calls <code>{_esc(r['call'])}(...)</code></p>
          <p class="explain">No circuit breaker, timeout, or fallback around this call. If the
          service behind it is slow or down, this code hangs or fails with no fallback.</p>
        </article>""" for r in report["risky_calls"])

    protected_html = "".join(f"""
        <div class="row ok-row">
          <span class="chip chip-ok">OK</span>
          <span class="loc">{_esc(p['file'])}:{p['line']}</span>
          <span class="call-inline"><strong>{_esc(p['method'])}()</strong> &rarr; <code>{_esc(p['call'])}(...)</code></span>
        </div>""" for p in report["protected_calls"])

    config_html = "".join(f"""
        <tr>
          <td class="loc">{_esc(c['file'])}</td>
          <td>{_esc(c['scope'])}</td>
          <td><code>{_esc(c['type'])}</code></td>
          <td class="args">{_esc(c['args'])}</td>
        </tr>""" for c in report["config_protections"])

    risk_count = len(report["risky_calls"])
    ok_count = len(report["protected_calls"])

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FaultLine Report — {_esc(report['repo_name'])}</title>
<style>
:root {{
  --bg: #f5f3ee; --bg-panel: #ffffff; --fg: #1d2024; --muted: #686d74; --border: #e0ddd6;
  --brand: #3a5d78; --brand-soft: #eaf0f4;
  --danger: #b3372a; --danger-bg: #fbeae7; --danger-border: #d9c2bd;
  --ok: #3f7d5c; --ok-bg: #eaf3ee;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --bg: #14161a; --bg-panel: #1b1e23; --fg: #e9e7e1; --muted: #9a9da3; --border: #2b2e34;
    --brand: #7fa8c9; --brand-soft: #1f2b34;
    --danger: #e2685a; --danger-bg: #2a1815; --danger-border: #4a2b26;
    --ok: #6cbf94; --ok-bg: #142720;
  }}
}}
:root[data-theme="dark"] {{
  --bg: #14161a; --bg-panel: #1b1e23; --fg: #e9e7e1; --muted: #9a9da3; --border: #2b2e34;
  --brand: #7fa8c9; --brand-soft: #1f2b34;
  --danger: #e2685a; --danger-bg: #2a1815; --danger-border: #4a2b26;
  --ok: #6cbf94; --ok-bg: #142720;
}}
:root[data-theme="light"] {{
  --bg: #f5f3ee; --bg-panel: #ffffff; --fg: #1d2024; --muted: #686d74; --border: #e0ddd6;
  --brand: #3a5d78; --brand-soft: #eaf0f4;
  --danger: #b3372a; --danger-bg: #fbeae7; --danger-border: #d9c2bd;
  --ok: #3f7d5c; --ok-bg: #eaf3ee;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; background: var(--bg); color: var(--fg);
  font-family: "Segoe UI", system-ui, sans-serif;
  padding: 2.5rem 1.5rem 4rem;
}}
.page {{ max-width: 780px; margin: 0 auto; display: flex; flex-direction: column; gap: 2.25rem; }}
h1 {{
  font-family: Bahnschrift, "Segoe UI", system-ui, sans-serif;
  font-weight: 600; font-size: 1.7rem; letter-spacing: 0.01em; margin: 0; text-wrap: balance;
}}
.subtitle {{ color: var(--muted); font-size: 0.92rem; margin-top: 0.35rem; }}
.subtitle code {{ font-size: 0.85em; }}
h2 {{
  font-family: Bahnschrift, "Segoe UI", system-ui, sans-serif;
  font-weight: 600; font-size: 0.78rem; letter-spacing: 0.08em; text-transform: uppercase;
  color: var(--muted); margin: 0 0 0.9rem;
}}
code {{
  font-family: ui-monospace, "Cascadia Code", "SF Mono", Consolas, monospace;
  font-size: 0.88em; background: rgba(127,127,127,0.14); padding: 0.1rem 0.35rem; border-radius: 4px;
}}
.stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.9rem; }}
.stat {{
  background: var(--bg-panel); border: 1px solid var(--border); border-radius: 10px;
  padding: 0.9rem 1rem; display: flex; flex-direction: column; gap: 0.2rem;
}}
.stat .n {{ font-family: Bahnschrift, sans-serif; font-size: 1.6rem; font-variant-numeric: tabular-nums; font-weight: 600; }}
.stat .n.risk {{ color: var(--danger); }}
.stat .n.ok {{ color: var(--ok); }}
.stat .label {{ color: var(--muted); font-size: 0.76rem; letter-spacing: 0.03em; text-transform: uppercase; }}
section {{ display: flex; flex-direction: column; }}
.findings {{ display: flex; flex-direction: column; gap: 0.7rem; }}
.finding {{
  background: var(--bg-panel); border: 1px solid var(--border); border-left: 4px solid var(--danger);
  border-radius: 8px; padding: 0.9rem 1.1rem;
}}
.finding-top {{ display: flex; align-items: center; gap: 0.65rem; margin-bottom: 0.45rem; }}
.chip {{
  font-size: 0.68rem; font-weight: 700; letter-spacing: 0.06em; padding: 0.18rem 0.55rem;
  border-radius: 100px; text-transform: uppercase;
}}
.chip-high {{ background: var(--danger); color: white; }}
.chip-ok {{ background: var(--ok); color: white; }}
.loc {{ font-family: ui-monospace, monospace; font-size: 0.82rem; color: var(--muted); }}
.call {{ margin: 0 0 0.3rem; }}
.explain {{ margin: 0; color: var(--muted); font-size: 0.9rem; }}
.empty {{ color: var(--muted); font-style: italic; font-size: 0.9rem; }}
.ok-list {{ display: flex; flex-direction: column; gap: 0.4rem; }}
.row.ok-row {{
  display: flex; align-items: center; gap: 0.7rem; font-size: 0.88rem;
  background: var(--ok-bg); border-radius: 6px; padding: 0.5rem 0.8rem;
}}
.call-inline {{ color: var(--fg); }}
table {{ width: 100%; border-collapse: collapse; font-size: 0.85rem; }}
.table-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; }}
th, td {{ text-align: left; padding: 0.55rem 0.8rem; border-bottom: 1px solid var(--border); }}
th {{ color: var(--muted); font-weight: 600; font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.05em; background: var(--brand-soft); }}
tr:last-child td {{ border-bottom: none; }}
.args {{ color: var(--muted); }}
footer {{ color: var(--muted); font-size: 0.8rem; }}
</style>
</head>
<body>
<div class="page">
  <header>
    <h1>FaultLine Report</h1>
    <div class="subtitle"><code>{_esc(report['repo_name'])}</code> &middot; {report['java_files_scanned']} Java files scanned &middot; {report['skipped_test_files']} test files skipped</div>
  </header>

  <div class="stats">
    <div class="stat"><span class="n risk">{risk_count}</span><span class="label">Risks found</span></div>
    <div class="stat"><span class="n ok">{ok_count}</span><span class="label">Protected calls</span></div>
    <div class="stat"><span class="n">{report['config_files_scanned']}</span><span class="label">Config files</span></div>
    <div class="stat"><span class="n">{report['build_files_scanned']}</span><span class="label">Build files</span></div>
  </div>

  <section>
    <h2>Risks found</h2>
    <div class="findings">
      {risky_html or '<div class="empty">No unprotected outbound calls found.</div>'}
    </div>
  </section>

  <section>
    <h2>Protected calls</h2>
    <div class="ok-list">
      {protected_html or '<div class="empty">None found.</div>'}
    </div>
  </section>

  <section>
    <h2>Existing resilience config</h2>
    <div class="table-wrap">
      <table>
        <thead><tr><th>File</th><th>Scope</th><th>Type</th><th>Args</th></tr></thead>
        <tbody>{config_html or '<tr><td colspan="4" class="empty">None found.</td></tr>'}</tbody>
      </table>
    </div>
  </section>

  <footer>Generated by FaultLine.</footer>
</div>
</body>
</html>"""
