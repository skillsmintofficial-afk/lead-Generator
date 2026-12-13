const backend = process.env.SIGNALWORK_BACKEND_ORIGIN?.trim()
const rewrites = []

if (backend) {
  const url = new URL(backend)
  if (url.origin === 'null' || url.protocol !== 'https:' || url.username || url.password ||
      url.pathname !== '/' || url.search || url.hash) {
    throw new Error('SIGNALWORK_BACKEND_ORIGIN must be an HTTPS origin with no path, credentials, query, or fragment.')
  }

  rewrites.push({ source: '/api/:path*', destination: url.origin + '/api/:path*' })
}

for (const source of ['/login', '/register', '/forgot-password', '/reset-password', '/workspace/:path*']) {
  rewrites.push({ source, destination: '/index.html' })
}

export const config = { rewrites }
