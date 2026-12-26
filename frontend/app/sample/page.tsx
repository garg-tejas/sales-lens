import type { Metadata } from "next";
import { SampleReview } from "../../components/sample-review";

export const metadata: Metadata = { title: "Sample review (made-up data) · SalesLens" };

export default function SamplePage() {
  return <SampleReview />;
}
