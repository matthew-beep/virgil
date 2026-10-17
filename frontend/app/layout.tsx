import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import Providers from "./providers";
import ThemeSwitcher from "./ThemeSwitcher";

// Fallback for non-Apple machines; next/font self-hosts it, so no runtime CDN request.
const inter = Inter({ subsets: ["latin"], variable: "--font-inter" });

export const metadata: Metadata = {
  title: "Virgil",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className={inter.variable}>
      <body>
        <Providers>{children}</Providers>
        {process.env.NODE_ENV === "development" && <ThemeSwitcher />}
      </body>
    </html>
  );
}
