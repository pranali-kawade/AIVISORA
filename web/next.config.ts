import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  async redirects() {
    return [{
      source: "/",
      has: [{ type: "query", key: "project" }],
      destination: "/workspace",
      permanent: false,
    }];
  },
};

export default nextConfig;
