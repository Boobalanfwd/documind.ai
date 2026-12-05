import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = { title: "System health · DocuMind AI" };
export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
