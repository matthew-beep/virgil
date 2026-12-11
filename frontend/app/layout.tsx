import type { Metadata } from "next";
import { Geist, JetBrains_Mono, Newsreader } from "next/font/google";
import "./globals.css";
import Background from "@/components/shell/Background";
import Sidebar from "@/components/shell/Sidebar";
import { AwayCard, Shell } from "@/components/shell/StepAway";
import { themeScript } from "@/components/shell/themes";
import Providers from "./providers";

// next/font self-hosts these, so no runtime CDN request. tokens.css reads the variables.
const newsreader = Newsreader({ subsets: ["latin"], axes: ["opsz"], variable: "--font-newsreader" });
const geist = Geist({ subsets: ["latin"], variable: "--font-geist" });
const jetbrains = JetBrains_Mono({ subsets: ["latin"], variable: "--font-jetbrains" });

export const metadata: Metadata = {
  title: "Virgil",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    // suppressHydrationWarning: themeScript sets data-theme and inline variables on
    // <html> before React hydrates; keep them rather than treating it as a mismatch.
    <html lang="en" className={`${newsreader.variable} ${geist.variable} ${jetbrains.variable}`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body>
        <Providers>
          <Background />
          {/* Here, not in each route, so the sidebar stays mounted and its key can slide
              from Home to a conversation. */}
          <Shell>
            <Sidebar />
            {children}
          </Shell>
          {/* Outside the shell, which is inert while away. */}
          <AwayCard />
        </Providers>
      </body>
    </html>
  );
}
