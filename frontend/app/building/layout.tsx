import type { Metadata } from "next";

export const metadata: Metadata = { title: "Checking your skills" };

export default function Layout({ children }: { children: React.ReactNode }) {
  return children;
}
