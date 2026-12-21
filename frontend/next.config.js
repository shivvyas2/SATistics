/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  images: {
    // Photos on the developer page come from shivvyas.com
    remotePatterns: [{ protocol: 'https', hostname: 'www.shivvyas.com', pathname: '/images/**' }],
  },
  // Output configuration for Vercel
  output: 'standalone',
  
  // Environment variables. With BACKEND_URL set and NEXT_PUBLIC_API_URL unset, the browser calls
  // /api on this site, so there is no cross-origin preflight before each request
  env: {
    NEXT_PUBLIC_API_URL:
      process.env.NEXT_PUBLIC_API_URL ?? (process.env.BACKEND_URL ? '' : 'http://localhost:8000'),
  },

  // FastAPI tells /x and /x/ apart, so forwarded API paths keep their trailing slash
  skipTrailingSlashRedirect: true,

  async rewrites() {
    const backend = process.env.BACKEND_URL
    if (!backend) return []
    const base = backend.replace(/\/$/, '')
    return [
      // First, so a path like /api/questions/ keeps its slash instead of drawing a redirect
      { source: '/api/:path*/', destination: `${base}/api/:path*/` },
      { source: '/api/:path*', destination: `${base}/api/:path*` },
    ]
  },
}

module.exports = nextConfig

