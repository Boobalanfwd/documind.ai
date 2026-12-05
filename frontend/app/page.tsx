import Link from "next/link";
import { ArrowRight, Check, FileSearch, LockKeyhole, Sparkles } from "lucide-react";

export default function LandingPage() {
  return (
    <div className="landing">
      <header className="landing-header">
        <Link className="brand" href="/">
          <span className="brand-mark">D</span>
          <span>
            DocuMind<span className="brand-light"> AI</span>
          </span>
        </Link>
        <nav>
          <Link href="/login">Sign in</Link>
          <Link className="button button-primary button-sm" href="/register">
            Get started <ArrowRight size={15} />
          </Link>
        </nav>
      </header>
      <main>
        <section className="hero">
          <div className="hero-copy">
            <div className="eyebrow">
              <span className="eyebrow-dot" /> TRUSTED ANSWERS, FROM YOUR FILES
            </div>
            <h1>
              Your documents.
              <br />
              <span>Understood.</span>
            </h1>
            <p>
              Find the signal in your documents. Ask questions in plain language and get
              clear answers with sources you can verify.
            </p>
            <div className="hero-actions">
              <Link className="button button-primary button-lg" href="/register">
                Create your workspace <ArrowRight size={17} />
              </Link>
              <Link className="hero-secondary" href="/login">
                I already have an account
              </Link>
            </div>
            <div className="hero-proof">
              <span>
                <Check size={15} /> Source-backed answers
              </span>
              <span>
                <Check size={15} /> Private by design
              </span>
            </div>
          </div>
          <div
            aria-label="Preview of document intelligence workspace"
            className="hero-visual"
          >
            <div className="visual-top">
              <span className="visual-dot" />
              <span>Policy handbook.pdf</span>
              <span className="visual-status">Indexed</span>
            </div>
            <div className="visual-document">
              <small>SECTION 04 · EXPENSE POLICY</small>
              <h3>Expense reimbursement</h3>
              <p>
                Employees should submit expense reports within{" "}
                <mark>30 days of the purchase date</mark>. Reports submitted after this
                period may require manager approval.
              </p>
              <div className="visual-page">
                Page 12 <span>•</span> Verified source
              </div>
            </div>
            <div className="visual-query">
              <span className="query-avatar">
                <Sparkles size={14} />
              </span>
              <div>
                <small>DOCUMIND AI</small>
                <p>Expense reports should be submitted within 30 days of purchase.</p>
                <a href="/register">
                  <FileSearch size={14} /> Policy handbook · p. 12
                </a>
              </div>
            </div>
            <div className="visual-lock">
              <LockKeyhole size={14} /> Workspace-isolated
            </div>
          </div>
        </section>
        <section className="landing-features">
          <div>
            <span className="feature-icon">
              <FileSearch size={19} />
            </span>
            <h2>Answers with receipts</h2>
            <p>Every response links back to the page and passage it came from.</p>
          </div>
          <div>
            <span className="feature-icon">
              <Sparkles size={19} />
            </span>
            <h2>Ask naturally</h2>
            <p>Search across your workspace without knowing the right keywords.</p>
          </div>
          <div>
            <span className="feature-icon">
              <LockKeyhole size={19} />
            </span>
            <h2>Your workspace stays yours</h2>
            <p>Documents and conversations stay inside your authorized workspace.</p>
          </div>
        </section>
      </main>
      <footer className="landing-footer">
        <span>© 2026 DocuMind AI</span>
        <span>Built for clarity and confidence.</span>
      </footer>
    </div>
  );
}
