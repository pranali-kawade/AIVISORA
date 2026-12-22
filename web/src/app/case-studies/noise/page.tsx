import type { Metadata } from "next";
import Link from "next/link";
import styles from "../../home.module.css";

export const metadata: Metadata = { title: "Noise brand visibility case study | AiVisOra" };

const callingGuide = "https://support.gonoise.com/support/solutions/articles/47001233842-calling-function-noisefit-buzz-smartwatch";

const findings = [
  {
    title: "Category discovery",
    question: "Which budget Bluetooth-calling smartwatches in India are worth comparing for Android users?",
    finding: "The answer surfaced Noise Icon Buzz 1 without being prompted by name. The retrieved evidence left its price and Android compatibility unconfirmed.",
    source: "Flipkart smartwatch listings",
    url: "https://www.flipkart.com/wearable-smart-devices/smart-watches/pr?sid=ajy,buh",
  },
  {
    title: "Feature comparison",
    question: "What should an Indian buyer check before choosing a Bluetooth-calling watch rather than a watch with standalone 4G calling?",
    finding: "The answer explained phone proximity and standalone calling using an OPPO article. Noise did not appear in the answer.",
    source: "OPPO standalone-calling guide",
    url: "https://www.oppo.com/en/articles/watch-5/standalone-calling-smartwatches-pros-cons/",
  },
  {
    title: "Brand-specific support",
    question: "Can a NoiseFit Buzz make or receive calls when the paired phone is out of Bluetooth range?",
    finding: "Noise’s own guide supported the incoming-call answer. Whether the watch can make calls out of range remained uncertain in the retrieved evidence.",
    source: "NoiseFit Buzz calling guide",
    url: callingGuide,
  },
];

export default function NoiseCaseStudy() {
  return (
    <div className={styles.home}>
      <header className={styles.header}>
        <Link href="/" className={styles.wordmark}>AiVis<span>Ora</span></Link>
        <Link href="/workspace" className={styles.headerLink}>Open workspace <span aria-hidden="true">↗</span></Link>
      </header>
      <main className={styles.casePage}>
        <p className={styles.label}>Brand visibility case study</p>
        <h1>How visible is Noise in AI answers?</h1>
        <p className={styles.lede}>Noise surfaced in a category answer and had an official source for a product-specific answer. A broader feature comparison cited another brand’s guide.</p>

        <section className={styles.caseDetail} aria-labelledby="scope-title">
          <h2 id="scope-title">What we measured</h2>
          <p>One saved Site Evidence run on December 11, 2026, covering budget Bluetooth-calling smartwatches in India. AiVisOra retrieved passages with Firecrawl and synthesized answers with the configured model. These observations describe this question set and run.</p>
          <dl className={styles.caseMetrics}>
            <div><dt>Tracked answers</dt><dd>3 / 3</dd></div>
            <div><dt>Answers with citations</dt><dd>3 / 3</dd></div>
            <div><dt>Distinct cited domains</dt><dd>3</dd></div>
          </dl>
        </section>

        <section className={styles.caseDetail} aria-labelledby="findings-title">
          <h2 id="findings-title">Where Noise showed up</h2>
          <ol className={styles.caseFindings}>
            {findings.map(({ title, question, finding, source, url }) => (
              <li key={title}>
                <div>
                  <h3>{title}</h3>
                  <p>{question}</p>
                </div>
                <div>
                  <p>{finding}</p>
                  <a href={url} className={styles.textLink}>{source} <span aria-hidden="true">↗</span></a>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section className={styles.caseDetail} aria-labelledby="edit-title">
          <h2 id="edit-title">The clearest first-party edit</h2>
          <p>Add the FAQ immediately below the Calling Function heading in the <a href={callingGuide} className={styles.inlineSource}>NoiseFit Buzz calling guide</a>, before the pairing steps. The current guide already contains the Bluetooth requirement. This edit makes it easier to find and quote.</p>
          <blockquote className={styles.editSpecimen}>
            <p><strong>Why are incoming calls not showing on my NoiseFit Buzz?</strong></p>
            <p>Incoming calls appear on the watch only while it is connected to your phone via Bluetooth.</p>
          </blockquote>
        </section>

        <section className={styles.caseDetail} aria-labelledby="compare-title">
          <h2 id="compare-title">What to check in the next run</h2>
          <p>The saved comparison pairs all three questions across two runs of the existing site. After the FAQ goes live, rerun the full question set with the same mode, model, and location. Check whether the support answer states the requirement clearly and cites the updated guide. The two broader questions show whether Noise continues to appear in discovery and comparison answers.</p>
          <Link href="/workspace" className={styles.textLink}>Open the saved Noise report <span aria-hidden="true">↗</span></Link>
        </section>
      </main>
    </div>
  );
}
