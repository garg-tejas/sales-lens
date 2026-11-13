import "./globals.css";
import type { ReactNode } from "react";
import { ClientLayout } from "./client-layout";

export const metadata = {
  title: {
    default: "SalesLens | Recorded conversation review",
    template: "%s | SalesLens",
  },
  description: "Review uploaded sales recordings with speaker transcripts, source-matched answer passages, and inspectable call analysis.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="preconnect" href="https://fonts.googleapis.com" />
        <link rel="preconnect" href="https://fonts.gstatic.com" crossOrigin="anonymous" />
        <link href="https://fonts.googleapis.com/css2?family=DM+Sans:opsz,wght@9..40,400;9..40,500;9..40,600;9..40,700&display=swap" rel="stylesheet" />
      </head>
      <body>
        <ClientLayout>{children}</ClientLayout>
      </body>
    </html>
  );
}
