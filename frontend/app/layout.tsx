import type { Metadata, Viewport } from "next";
import { Hanken_Grotesk, JetBrains_Mono } from "next/font/google";
import { JourneyProvider } from "@/lib/journey";
import "./globals.css";

const sans = Hanken_Grotesk({ variable: "--sans", subsets: ["latin"] });
const mono = JetBrains_Mono({ variable: "--mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "ProofPath", template: "%s | ProofPath" },
  description:
    "Checks which skills your public GitHub code can prove, and plans only what is missing for the job you want.",
};

export const viewport: Viewport = { themeColor: "#F4F6F9" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${sans.variable} ${mono.variable}`}>
      <body>
        <JourneyProvider>{children}</JourneyProvider>
      </body>
    </html>
  );
}
