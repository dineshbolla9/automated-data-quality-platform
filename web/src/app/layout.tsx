import type { Metadata } from "next";
import { connection } from "next/server";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Verenta Data Quality", template: "%s · Verenta Data Quality" },
  description: "Check data files against readable rules and trace every problem to the row it came from, with a history of every check.",
};

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  // Render every page per request: the Content-Security-Policy nonce (src/proxy.ts) cannot be applied to
  // pages that were generated at build time.
  await connection();
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
