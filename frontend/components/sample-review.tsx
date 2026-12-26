"use client";

import Link from "next/link";
import { RecordingReview } from "./recording-review";
import { sampleAnswer, sampleInsights, sampleSegments } from "../lib/sample";

export function SampleReview() {
  return (
    <>
      <aside className="sample-banner" role="note">
        <strong>Sample with made-up data.</strong> This is not a real call or a project result. There is no
        audio, and asking new questions is turned off. <Link href="/" style={{ textDecoration: "underline" }}>Upload your own recording</Link>.
      </aside>
      <RecordingReview
        callId="sample"
        segments={sampleSegments}
        progress={100}
        connection="completed"
        insights={sampleInsights}
        insightsLoading={false}
        replayed
        readOnly
        initialEvidence={sampleAnswer}
      />
    </>
  );
}
