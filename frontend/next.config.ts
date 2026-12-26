import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: 'export',
  // The repo root has a package-lock.json too (for neon.ts); without this, Next.js takes that folder as its root
  turbopack: { root: __dirname },
  images: {
    unoptimized: true
  }
};

export default nextConfig;
