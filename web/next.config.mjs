const api = process.env.API_URL || 'http://127.0.0.1:8000';

export default {
  poweredByHeader: false,
  async rewrites() {
    return [{ source: '/v1/:path*', destination: `${api}/v1/:path*` }];
  },
};
