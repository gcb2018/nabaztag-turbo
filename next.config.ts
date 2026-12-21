import type { NextConfig } from "next";

// The pages are exported as plain files (to out/) and served by the Python brain on :8765,
// on the same address as its API and the rabbit's connection. There is no Next.js server.
const nextConfig: NextConfig = {
  output: "export",
  images: { unoptimized: true },
};

export default nextConfig;
