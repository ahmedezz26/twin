import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { CHAT_HISTORY } from "@/lib/conversations";
import { APPLY_SAVED_FOLD } from "@/lib/sidebar-folded";
import { APPLY_SIGN_IN } from "@/lib/sign-in";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Ahmed Ezz's Digital Twin",
  description: "AI Professional Career Twin represting Ahmed Ezz",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
      suppressHydrationWarning // the script below changes this element before React sees it
    >
      {CHAT_HISTORY && (
        <head>
          <script dangerouslySetInnerHTML={{ __html: `${APPLY_SAVED_FOLD};${APPLY_SIGN_IN}` }} />
        </head>
      )}
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
