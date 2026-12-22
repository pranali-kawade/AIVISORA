import Image from "next/image";
import Link from "next/link";
import styles from "./home.module.css";

export default function Home() {
  return (
    <div className={styles.home}>
      <header className={styles.header}>
        <Link className={styles.wordmark} href="/">AiVis<span>Ora</span></Link>
        <nav aria-label="Main navigation">
          <a href="#method">How it works</a>
          <a href="#architecture">Architecture</a>
          <Link href="/workspace" className={styles.headerLink}>Open workspace <span aria-hidden="true">↗</span></Link>
        </nav>
      </header>

      <main>
        <section className={styles.heroBand} aria-labelledby="home-title">
          <div className={styles.hero}>
            <div>
              <h1 id="home-title">What does AI tell buyers about <em>your brand?</em></h1>
              <div className={styles.heroDetails}>
                <p className={styles.lede}>AiVisOra tracks buyer questions, shows where your brand and competitors appear, and helps you find the page worth updating.</p>
                <div className={styles.heroActions}>
                  <Link href="/workspace" className={styles.primary}>Open workspace <span aria-hidden="true">↗</span></Link>
                  <a href="#method">See how it works <span aria-hidden="true">↓</span></a>
                </div>
              </div>
            </div>
            <figure className={styles.heroFigure}>
              <Image
                className={styles.heroImage}
                src="/aeo-answer-loop-petrol.webp"
                width={1100}
                height={825}
                sizes="(max-width: 800px) 92vw, (max-width: 1400px) 46vw, 600px"
                alt="A search leads to an AI answer and its cited pages. A pencil marks an edit, and a return arrow shows the search being run again."
                preload
              />
              <figcaption><strong>AEO</strong> Answer engine optimization</figcaption>
            </figure>
          </div>
        </section>

        <section id="method" className={styles.workflow} aria-labelledby="method-title">
          <div className={styles.workflowHeading}>
            <p className={styles.label}>How it works</p>
            <h2 id="method-title">Audit your brand’s AI visibility.</h2>
            <p>Start with your brand and website. AiVisOra uses a set of buyer questions to see when your brand appears, which competitors are mentioned, and what sources support the answers.</p>
          </div>
          <ol className={styles.story} aria-label="Illustrative earbuds audit">
            <li>
              <h3>Ask</h3>
              <div className={styles.questionSpecimen}>
                <p className={styles.label}>Buyer question</p>
                <blockquote>“Can I take calls on a noisy train?”</blockquote>
              </div>
              <p>Track a question buyers actually ask.</p>
            </li>
            <li>
              <h3>Check</h3>
              <dl className={styles.traceSpecimen}>
                <div><dt>Source says</dt><dd>Built-in mics support calls.</dd></div>
                <div><dt>Still missing</dt><dd>How calls sound in noisy places.</dd></div>
              </dl>
              <p>Check what the cited page supports.</p>
            </li>
            <li>
              <h3>Edit &amp; rerun</h3>
              <div className={styles.editSpecimen}>
                <p className={styles.label}>Suggested page edit</p>
                <p>Add a call-quality FAQ with tested conditions.</p>
              </div>
              <p>Publish the edit, then compare matched answers.</p>
            </li>
          </ol>
        </section>

        <section id="architecture" className={styles.architecture} aria-labelledby="architecture-title">
          <div className={styles.architectureIntro}>
            <h2 id="architecture-title">System architecture</h2>
            <p>An audit is one run that measures how a brand appears across a set of buyer questions.</p>
          </div>
          <div className={styles.diagram} aria-label="AiVisOra audit data flow">
            <div className={styles.node}><strong>Next.js workspace</strong><small>Brand, category, site URL, and collection mode</small></div>
            <div className={styles.exchange}>
              <span className={styles.flow}>Start a run or rerun</span>
              <span className={`${styles.flow} ${styles.returnFlow}`}>Stream stage updates</span>
            </div>
            <div className={styles.node}><strong>FastAPI audit routes</strong><small>Select configured collectors for the chosen mode</small></div>
            <span className={styles.flow}>Start pipeline</span>
            <div className={styles.node}><strong>Python pipeline</strong><small>Reuse saved questions or generate a set from the brand and category</small></div>
            <span className={styles.flow}>Collect by audit mode</span>
            <div className={styles.branches} role="group" aria-label="Alternative collection modes">
              <div className={styles.branch}><div className={styles.node}><strong>Site evidence</strong><small>Firecrawl passages → Configured model → Verified citations</small></div></div>
              <div className={styles.branch}><div className={styles.node}><strong>Model recall</strong><small>Enabled OpenAI, Claude, and/or Gemini</small></div></div>
              <div className={styles.branch}><div className={styles.node}><strong>Web search</strong><small>OpenAI web search · Direct OpenAI key</small></div></div>
            </div>
            <span className={styles.flow}>Return answers and available citations</span>
            <div className={styles.node}><strong>Analyze &amp; recommend</strong><small>Identify competitors → Analyze answers → Measure visibility → Check site evidence → Diagnose gaps → Plan edits</small></div>
            <span className={styles.flow}>Emit stage results to FastAPI</span>
            <div className={styles.node}><strong>FastAPI result handling</strong><small>Streams stage results to the workspace during the run</small></div>
            <span className={styles.flow}>Save the run when it belongs to a project</span>
            <div className={styles.node}><strong>SQLite</strong><small>Projects · Run results and statuses · Change notes</small></div>
          </div>
          <p className={styles.architectureNote}><strong>Opening a saved report:</strong> The workspace requests project details separately. FastAPI reads the stored runs, matches comparable answers, and returns the report.</p>
        </section>

        <section id="noise" className={styles.casePreview} aria-labelledby="noise-title">
          <div>
            <p className={styles.label}>Case study / Noise</p>
            <h2 id="noise-title">How visible is Noise in AI answers?</h2>
          </div>
          <div>
            <p>See where Noise appeared across category, feature comparison, and support questions, and how the findings led to a specific edit on its website.</p>
            <Link href="/case-studies/noise" className={styles.textLink}>Explore the Noise case study <span aria-hidden="true">↗</span></Link>
          </div>
        </section>
      </main>
      <footer className={styles.footer}>AiVisOra</footer>
    </div>
  );
}
