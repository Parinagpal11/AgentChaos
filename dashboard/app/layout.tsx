import type { Metadata } from "next";
import "@fontsource-variable/schibsted-grotesk";
import "@fontsource-variable/jetbrains-mono";
import { Suspense } from "react";
import "./globals.css";
import { BRAND, TAGLINE } from "@/lib/brand";
import { SiteHeader } from "@/components/SiteHeader";

export const metadata: Metadata = {
  title: `${BRAND}: ${TAGLINE}`,
  description:
    "We break an AI assistant's tools on purpose, then check what it did against what it told you it did.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en">
      <body>
        <div className="page">
          <Suspense>
            <SiteHeader />
          </Suspense>
          {children}
        </div>
      </body>
    </html>
  );
}
