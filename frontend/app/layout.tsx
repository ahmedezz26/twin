import type { Metadata, Viewport } from "next";
import { Geist } from "next/font/google";
import { MARK_REOPENING } from "@/lib/open-chat";
import { APPLY_SAVED_FOLD } from "@/lib/sidebar-folded";
import { APPLY_SIGN_IN } from "@/lib/sign-in";
import "./globals.css";

// Not preloaded: Apple devices use their own font instead (globals.css)
const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
  preload: false,
});

export const metadata: Metadata = {
  title: "Ahmed Ezz's Digital Twin",
  description: "AI Professional Career Twin representing Ahmed Ezz",
};

export const viewport: Viewport = {
  // The browser's own bars take the page's color
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#ffffff" },
    { media: "(prefers-color-scheme: dark)", color: "#000000" },
  ],
  viewportFit: "cover",
  interactiveWidget: "resizes-content", // a phone's keyboard must not cover the question field
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} antialiased`}
      suppressHydrationWarning // the script below changes this element before React sees it
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: `${APPLY_SAVED_FOLD};${APPLY_SIGN_IN};${MARK_REOPENING}` }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
