import Link from "next/link";
import Brand from "@/components/Brand";

export default function Home() {
  return (
    <div className="container" style={{ maxWidth: 860 }}>
      <header className="row" style={{ justifyContent: "space-between", margin: "1rem 0 3rem" }}>
        <Brand />
        <span className="row"><Link href="/login">Sign in</Link><Link className="button primary" href="/register">Create account</Link></span>
      </header>
      <h1 style={{ fontSize: "2.1rem" }}>Know which rows are wrong, why, and whether it is getting better</h1>
      <p className="muted" style={{ fontSize: "1.1rem" }}>
        Upload a data file, describe what good data looks like in readable rules, and get a score, a pass or fail, and a list of every
        problem traced to the row it came from. Each check is compared with the last one, so a drop in quality is flagged straight away.
      </p>
      <div className="grid cols-2" style={{ marginTop: "2rem" }}>
        <div className="card"><h3>Every problem has a row number</h3><p className="muted">Each issue names the row as you see it in Excel, the column, the value, the rule it broke and what to do about it.</p></div>
        <div className="card"><h3>Rules you can read</h3><p className="muted">Rules are short YAML that an analyst can review. Start from a draft inferred from your file, then edit and save versions.</p></div>
        <div className="card"><h3>Your original is never changed</h3><p className="muted">Uploads are stored read-only. Optional safe fixes go to a separate cleaned copy with a change log, which is checked again.</p></div>
        <div className="card"><h3>A history of every check</h3><p className="muted">Scores, rule failures and regressions are kept per dataset. Download the Excel report, the exceptions as CSV, or call the API from a pipeline.</p></div>
      </div>
      <p className="muted small" style={{ marginTop: "2rem" }}>This is a pre-release product under development. There are no paid plans yet.</p>
      <footer className="footer">Verenta Data Quality · built and maintained by Dinesh Bolla ·{" "}
        <a href="https://github.com/dineshbolla9/automated-data-quality-platform">Source on GitHub</a></footer>
    </div>
  );
}
