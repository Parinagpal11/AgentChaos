"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { REPO_URL } from "@/lib/api";
import { BRAND } from "@/lib/brand";

const LINKS = [
  { href: "/", label: "Runs", match: (path: string) => path === "/" || /^\/(runs|experiments|compare)/.test(path) },
  { href: "/findings", label: "What we found", match: (path: string) => path.startsWith("/findings") },
  { href: "/scoreboard", label: "Scoreboard", match: (path: string) => path.startsWith("/scoreboard") },
  { href: "/guide", label: "Test your own agent", match: (path: string) => path.startsWith("/guide") },
];

export function SiteHeader() {
  const path = usePathname();
  return (
    <header className="site-header">
      <Link href="/" className="wordmark">
        {BRAND}
      </Link>
      <nav aria-label="Main">
        <ul>
          {LINKS.map((link) => (
            <li key={link.href}>
              <Link href={link.href} aria-current={link.match(path) ? "page" : undefined}>
                {link.label}
              </Link>
            </li>
          ))}
          <li>
            <a href={REPO_URL}>GitHub</a>
          </li>
        </ul>
      </nav>
    </header>
  );
}
