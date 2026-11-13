import { notFound } from "next/navigation";

export default async function DesignPreviewPage() {
  if (process.env.NODE_ENV !== "development") notFound();
  const { ReviewPreview } = await import("../../components/dev/review-preview");
  return <ReviewPreview />;
}
