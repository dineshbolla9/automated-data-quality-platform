import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Verenta Data Quality", template: "%s · Verenta Data Quality" },
  description: "Check data files against readable rules and trace every problem to the row it came from, with a history of every check.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
